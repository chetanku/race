"use strict";
// The Settings page. Only shown on the computer that runs Race.
const COLORS = ["#ff5a1f", "#0071e3", "#248a3d", "#8944ab", "#8a8a8a", "#c93400", "#d4a017", "#0f8b8d"];
const THEMES = [["home-spotlight", "Home spotlight", "#f2f2f2", "#ff5a1f", "#ccc"], ["apple-light", "Apple light", "#f5f5f7", "#248a3d", "#0071e3"],
  ["graphite", "Graphite", "#1d1d1f", "#30d158", "#64d2ff"], ["paper", "Paper", "#ece6da", "#2f6b3a", "#2b4c7e"], ["studio-blue", "Studio blue", "#0f1b2d", "#4fd1a5", "#7cb7ff"]];
const NAMES = { server: "Your server", openai: "OpenAI", anthropic: "Anthropic", other: "Other" };
const DEFAULT_URL = { server: "http://127.0.0.1:8000/v1", other: "" };
let status = {}, found = [], sec = "", drawn = false;

const attempt = (fn) => async (...a) => { try { await fn(...a); } catch (e) { toast(e.message, true); } };
const cfg = () => S.settings;

function showSection(name) {
  if (sec === "prompts" && name !== "prompts" && !leavePrompt()) { history.replaceState(null, "", "#settings/prompts"); return; }
  const fresh = sec !== name; sec = name;
  document.querySelectorAll("#side a").forEach((a) => a.classList.toggle("on", a.dataset.sec === name));
  document.querySelectorAll("#page-settings section").forEach((s) => s.classList.toggle("on", s.id === name));
  if (name === "models" && fresh) checkModels();
  if (name === "judge" && fresh) drawJudge();
  if (name === "general" && fresh && drawn) refresh().catch(() => {});      // the number of saved races may have changed
}
function drawSettings() {
  $("n-models").textContent = cfg().models.length || ""; $("n-prompts").textContent = cfg().prompts.length;
  drawModels(); drawPromptList(); drawGeneral();
  if (!drawn) { drawn = true; openPrompt(cfg().prompts[0]); drawJudge(); }
}

const niceName = (m) => {
  const s = m.split("/").pop(), c = s.match(/^claude-([a-z]+)-(\d+)(?:-(\d{1,2}))?(?:-\d{8})?$/);   // claude-opus-5-6 → Claude Opus 5.6
  return c ? `Claude ${c[1][0].toUpperCase()}${c[1].slice(1)} ${c[2]}${c[3] ? "." + c[3] : ""}` : s.replace(/[-_]/g, " ").slice(0, 60);
};

// [[maker, items], …] by name, with "Other models" last.
function groups(items, f) {
  const g = new Map(); for (const x of items) { const k = f(x); g.set(k, [...(g.get(k) || []), x]); }
  return [...g].sort(([a], [b]) => (a === "Other models") - (b === "Other models") || a.localeCompare(b));
}

// ---- connection form: provider, address, key, model. Used for models and for the judge.
function connForm(root) {
  const F = { provider: "server", known: () => cfg().connections.find((c) => c.provider === F.provider && c.base_url === F.url()), keyed: () => !!(F.known() || {}).has_key };
  const uid = root.id, field = (label, ...kids) => { const f = el("div", "f"), l = el("label", "", label); f.append(l, ...kids); if (kids[0].id) l.htmlFor = kids[0].id; return f; };
  const seg = el("div", "seg"), hint = el("div", "note"), url = el("input"), key = el("input"), keep = el("input"), keepL = el("label", "note tick"), forget = el("button", "link", "Remove saved key");
  const test = el("button", "btn small", "Test connection"), msg = el("span", "msg"), testRow = el("div", "test"), pick = el("select"), typed = el("input");
  for (const [k, n] of Object.entries(NAMES)) { const b = el("button", "", n); b.type = "button"; b.dataset.v = k; b.onclick = () => { if (F.provider !== k) { F.provider = k; url.value = (cfg().connections.find((c) => c.provider === k) || {}).base_url || DEFAULT_URL[k] || ""; key.value = ""; F.setModel(""); paint(); auto(); } }; seg.append(b); }
  url.type = "text"; url.id = uid + "-url"; url.spellcheck = false; url.placeholder = "http://127.0.0.1:8000/v1"; key.type = "password"; key.id = uid + "-key"; key.autocomplete = "off"; keep.type = "checkbox"; keep.checked = true; forget.type = test.type = "button";
  const keepT = el("span"); keepL.append(keep, keepT); testRow.append(test, msg); pick.id = uid + "-model"; typed.type = "text"; typed.placeholder = "Exact model name"; typed.className = "typed"; typed.setAttribute("aria-label", "Model name");
  const urlF = field("Server address", url), keyF = field("API key", key, keepL, forget, testRow), modelF = field("Model", pick, typed);
  // Adding models: tick as many as you like. Editing a model and the judge use the single menu above.
  const find = el("input", "search"), list = el("div", "ticks"), all = el("button", "link", "Select all"), other = el("input"), manyF = field("Models", find, list, all, other);
  find.type = other.type = "text"; find.placeholder = "Search these models"; find.setAttribute("aria-label", "Search these models"); all.type = "button";
  other.placeholder = "Or type an exact model name"; other.setAttribute("aria-label", "Or type an exact model name");
  let ticked = new Set();
  F.many = false;
  root.replaceChildren(field("Where does it run?", seg, hint), urlF, keyF, modelF, manyF);
  const have = () => new Set(cfg().models.filter((m) => m.provider === F.provider && m.base_url === F.url()).map((m) => m.model));
  const shown = () => F.found.filter((m) => m.toLowerCase().includes(find.value.trim().toLowerCase()));
  F.models = () => [...new Set([...ticked, other.value.trim()].filter(Boolean))];
  function drawList() {
    modelF.hidden = F.many; manyF.hidden = !F.many; if (!F.many) return;
    const old = have(), free = shown().filter((m) => !old.has(m)), full = free.length > 0 && free.every((m) => ticked.has(m));
    find.hidden = F.found.length < 9; all.hidden = free.length < 2; all.textContent = full ? "Clear all" : `Select all ${free.length}`;
    all.onclick = () => { free.forEach((m) => (full ? ticked.delete(m) : ticked.add(m))); drawList(); };
    list.replaceChildren(...(shown().length ? byMaker(shown()).flatMap(([n, xs], i, g) => [...(g.length > 1 ? [el("div", "vsub", n)] : []), ...xs.map((m) => {
      const l = el("label", old.has(m) ? "had" : ""), c = el("input"); c.type = "checkbox"; c.checked = ticked.has(m) || old.has(m); c.disabled = old.has(m);
      c.onchange = () => { c.checked ? ticked.add(m) : ticked.delete(m); const y = list.scrollTop; drawList(); list.scrollTop = y; };
      l.append(c, el("span", "", m)); if (old.has(m)) l.append(el("span", "note", "Added")); return l;
    })]) : [el("div", "note", F.found.length ? "Nothing matches." : "Test the connection to see its models.")]));
    F.onmodels(F.models());
  }
  const byMaker = (ms) => groups(ms, (m) => maker(m, F.provider));
  F.onmodels = () => {}; find.oninput = drawList; other.oninput = () => F.onmodels(F.models());
  F.url = () => (F.provider === "openai" ? "https://api.openai.com/v1" : F.provider === "anthropic" ? "https://api.anthropic.com" : url.value.trim().replace(/\/+$/, ""));
  F.model = () => (pick.value === "__type" ? typed.value.trim() : pick.value);
  F.conn = () => ({ provider: F.provider, base_url: F.url() });
  F.secret = () => ({ key: key.value, remember: !!cfg().key_store && keep.checked });
  F.found = [];
  F.setModel = (m, list = []) => {
    F.found = list;
    const all = [...new Set([...(m ? [m] : []), ...list])];
    pick.replaceChildren(new Option(all.length ? "Choose a model…" : "Test the connection to see its models", ""), ...byMaker(all).flatMap(([n, xs], i, g) => { const os = xs.map((x) => new Option(x, x)); if (g.length < 2) return os; const o = el("optgroup"); o.label = n; o.append(...os); return [o]; }), new Option("Type a name…", "__type"));
    pick.value = m || ""; typed.hidden = true;
    if (!m && !list.length) { ticked = new Set(); find.value = other.value = ""; }
    ticked = new Set([...ticked].filter((x) => list.includes(x)));
    const left = list.filter((x) => !have().has(x)); if (left.length === 1 && list.length === 1) ticked.add(left[0]);
    drawList();
  };
  F.onmodel = () => {}; F.engine = ""; F.onengine = () => {};
  pick.onchange = () => { typed.hidden = pick.value !== "__type"; if (!typed.hidden) typed.focus(); F.onmodel(F.model()); };
  typed.onchange = () => F.onmodel(F.model());
  function say(t, cls) { msg.textContent = t; msg.className = "msg " + (cls || ""); }
  function paint() {
    [...seg.children].forEach((b) => b.classList.toggle("on", b.dataset.v === F.provider));
    const own = F.provider === "server" || F.provider === "other", has = F.keyed();
    urlF.hidden = !own; hint.textContent = F.provider === "server" ? "oMLX, Ollama, vLLM, LM Studio, or anything OpenAI-compatible." : F.provider === "other" ? "Any cloud service with an OpenAI-compatible address." : "";
    key.placeholder = has ? "Using your saved key. Type a new one to replace it." : F.provider === "server" ? "Leave empty if your server has none" : "Paste your key";
    keep.hidden = !cfg().key_store; keepT.textContent = cfg().key_store ? `Remember in ${cfg().key_store === "system keyring" ? "the system keyring" : cfg().key_store}` : "Race forgets this key when you stop it."; forget.hidden = !has; say(""); F.engine = ""; F.onengine();
  }
  let turn = 0;
  F.test = async () => {
    const mine = ++turn; say("Checking…"); test.disabled = true;
    try {
      const d = await api("/api/connect", { ...F.conn(), key: key.value });
      if (mine !== turn) return;
      const n = d.models.length; F.engine = d.engine; F.onengine(); say(n ? `Connected${ENGINES[d.engine] ? " to " + ENGINES[d.engine] : ""} · ${n} model${n === 1 ? "" : "s"} found` : "Connected, but it lists no models. Type the name yourself.", "ok");
      const now = F.model(); F.setModel(now, d.models);
      if (!now && n === 1) { pick.value = d.models[0]; F.onmodel(d.models[0]); }
    } catch (e) { if (mine === turn) say(e.message, "bad"); }
    finally { if (mine === turn) test.disabled = false; }
  };
  const auto = () => { if (F.known()) F.test(); };           // already connected somewhere: fetch the list without being asked
  test.onclick = F.test; url.onchange = paint;
  forget.onclick = attempt(async () => { if (!confirm("Remove this key? Models and the judge that use it stop working until you add it again.")) return; await api("/api/keys/forget", F.conn()); await refresh(); paint(); toast("Key removed"); checkModels(); });
  F.load = (c) => { turn++; test.disabled = false; F.provider = c.provider; url.value = c.provider === "server" || c.provider === "other" ? c.base_url : ""; key.value = ""; keep.checked = true; F.many = !!c.many; F.setModel(c.model); paint(); auto(); };
  return F;
}

// ---- Models
const opened = new Map(), hostOf = (c) => (c.provider === "server" || c.provider === "other" ? c.base_url.replace(/^https?:\/\//, "").replace(/\/v1$/, "") : "");
const serverName = (c) => (cfg().models.find((m) => m.provider === c.provider && m.base_url === c.base_url) || {}).server_name || "";
function drawModels() {
  const list = $("model-list"), ms = cfg().models;
  // Everything the saved connections offer that isn't in the race yet, whether the key came from here or from the judge.
  const free = found.flatMap((c) => c.models.filter((x) => !ms.some((m) => m.provider === c.provider && m.base_url === c.base_url && m.model === x)).map((x) => ({ provider: c.provider, base_url: c.base_url, engine: c.engine, model: x, free: true })));
  const failed = found.filter((c) => c.error && !ms.some((m) => m.provider === c.provider && m.base_url === c.base_url));
  if (!ms.length && !free.length && !failed.length) { list.replaceChildren(el("div", "empty", "No models yet. Add the first one to start racing.")); $("same-mac").hidden = true; return; }
  const PILL = { ok: ["Connected", "ok"], key: ["Needs key", "warn"], down: ["Can't reach", "bad"], missing: ["Model not found", "warn"] };
  const added = (m) => {
    const row = el("div", "row" + (m.enabled ? "" : " off")), sw = el("span", "sw"), g = el("div", "grow"), [t, c] = PILL[(status[m.id] || {}).status] || ["Checking…", ""], pill = el("span", "pill " + c, t);
    sw.style.background = m.color; pill.title = (status[m.id] || {}).detail || "";
    g.append(el("div", "t", m.name), el("div", "d", [ENGINES[m.engine || m.engine_found] || NAMES[m.provider], m.server_name, hostOf(m), m.model, m.copies > 1 ? `${m.copies} copies` : ""].filter(Boolean).join(" · ")));
    const edit = el("button", "btn small", "Edit"), tg = el("button", "tg"); tg.setAttribute("role", "switch"); tg.setAttribute("aria-label", `${m.name} on`); setSwitch(tg, m.enabled);
    edit.onclick = () => openDrawer(m); tg.onclick = attempt(async () => { await api("/api/models/toggle", { id: m.id, enabled: !m.enabled }); await refresh(); });
    row.append(sw, g, pill, edit, tg); return row;
  };
  const offer = (c) => {
    const row = el("div", "row"), g = el("div", "grow"), add = el("button", "btn small", "Add"); add.setAttribute("aria-label", `Add ${c.model}`);
    g.append(el("div", "", c.model), el("div", "d", [ENGINES[c.engine] || NAMES[c.provider], serverName(c), hostOf(c)].filter(Boolean).join(" · ")));
    add.onclick = attempt(async () => { add.disabled = true; try { await addSeveral([c.model], { provider: c.provider, base_url: c.base_url }, {}); } finally { add.disabled = false; } });
    row.append(g, add); return row;
  };
  const all = groups([...ms, ...free], (m) => maker(m.model, m.provider)).sort(([, a], [, b]) => b.some((m) => !m.free) - a.some((m) => !m.free));
  list.replaceChildren(...all.map(([name, xs]) => {
    const mine = xs.filter((m) => !m.free), more = xs.filter((m) => m.free), d = el("details", "maker"), s = el("summary");
    d.open = opened.get(name) ?? (mine.length > 0 || all.length <= 3); s.onclick = () => opened.set(name, !d.open);
    s.append(el("b", "", name), el("span", "note", [mine.length ? `${mine.length} added` : "", more.length ? `${more.length} available` : ""].filter(Boolean).join(" · ")));
    d.append(s, ...mine.map(added));
    if (more.length) { const box = el("div", "offers"); box.append(...more.map(offer)); if (mine.length) d.append(el("div", "vsub", "Available to add")); d.append(box); }
    return d;
  }), ...failed.map((c) => el("div", "note failed", `Can't list the models from ${hostOf(c) || NAMES[c.provider]}. ${c.error}`)));
  const on = ms.filter((m) => m.enabled), urls = on.map((m) => m.base_url);
  $("same-mac").hidden = S.mode === "one-by-one" || !on.some((m, i) => m.provider === "server" && urls.indexOf(m.base_url) !== i);
}
async function checkModels() {
  if (!cfg().connections.length) { found = []; return drawModels(); }
  try { const d = await api("/api/status"); status = d.models; found = d.found; drawModels(); } catch (e) { toast(e.message, true); }
}
let srvAt = null, srvTyped = false;                        // which address the server name belongs to, and if it was typed by hand
let D = null, editing = null, color = COLORS[0], named = false, before = null;
function openDrawer(m) {
  editing = m || null; before = document.activeElement; D = D || connForm($("d-conn"));
  $("d-title").textContent = m ? "Edit model" : "Add model"; $("d-del").hidden = !m;
  const last = cfg().models.at(-1), used = cfg().models.map((x) => x.color);
  D.onmodels = (ms) => { if (editing) return; const n = ms.length; $("d-one").hidden = n > 1; $("d-several").hidden = n < 2; $("d-save").textContent = n > 1 ? `Add ${n} models` : "Save model"; if (n === 1 && !named) $("d-name").value = niceName(ms[0]); };
  $("d-one").hidden = false; $("d-several").hidden = true; $("d-save").textContent = "Save model"; $("d-name").value = ""; named = !!m;
  $("d-engine").value = (m && m.engine) || ""; srvAt = null; srvTyped = false; D.onengine = () => { drawEngine(); drawServer(); };
  D.load(m || { ...(last || { provider: "server", base_url: DEFAULT_URL.server }), model: "", many: true });
  $("d-name").value = m ? m.name : $("d-name").value; color = m ? m.color : COLORS.find((c) => !used.includes(c)) || COLORS[0];
  $("d-max").value = (m && m.max_tokens) || ""; $("d-think").value = (m && m.thinking_budget) || ""; $("d-copies").value = m ? m.copies : 1;
  $("d-adv").open = !!(m && (m.max_tokens || m.thinking_budget || m.copies > 1));
  D.onmodel = (name) => { if (!named && name) $("d-name").value = niceName(name); };
  drawColors(); document.body.classList.add("open"); $("d-x").focus();
}
function drawEngine() {
  const e = $("d-engine"), now = e.value, seen = D.engine || (editing && editing.engine_found) || "", eng = now || seen;
  $("d-engine-f").hidden = D.provider !== "server";
  e.replaceChildren(new Option(seen ? `Detected: ${ENGINES[seen]}` : "Detect automatically", ""), ...Object.entries(ENGINES).map(([v, n]) => new Option(n, v)), new Option("Something else", "other")); e.value = now;
  $("d-engine-note").textContent = eng === "omlx" ? "" : eng ? `Races work as normal. Turning thinking off is in beta on ${ENGINES[eng] || "this server"}.` : "The program that runs your models. Each one turns thinking off its own way.";
}
$("d-engine").onchange = drawEngine;
function drawServer() {
  const c = D.conn(), at = `${c.provider} ${c.base_url}`; $("d-server-f").hidden = c.provider !== "server" && c.provider !== "other";
  if (at === srvAt) return;
  const known = serverName(c); if (known || !srvTyped) { $("d-server").value = known; srvTyped = false; }
  srvAt = at;
}
$("d-server").oninput = () => { srvTyped = true; };
function closeDrawer() { document.body.classList.remove("open"); if (before && before.isConnected) before.focus(); }
function drawColors() {
  $("d-colors").replaceChildren(...[...new Set([...COLORS, color])].map((c, i) => {
    const b = el("button", c === color ? "on" : ""); b.type = "button"; b.style.background = c; b.setAttribute("aria-label", `Colour ${i + 1}`); b.setAttribute("aria-pressed", c === color); b.onclick = () => { color = c; drawColors(); }; return b;
  }));
}
$("add-model").onclick = () => openDrawer(); $("d-x").onclick = $("d-cancel").onclick = $("scrim").onclick = closeDrawer;
$("d-name").oninput = () => { named = true; };
$("d-save").onclick = attempt(async () => {
  if (!editing && D.models().length > 1) return addSeveral(D.models(), { ...D.conn(), engine: $("d-engine").value, server_name: $("d-server").value }, D.secret());
  const model = { id: editing ? editing.id : "", ...D.conn(), engine: $("d-engine").value, server_name: $("d-server").value, model: editing ? D.model() : D.models()[0] || "", name: $("d-name").value, color, max_tokens: $("d-max").value, thinking_budget: $("d-think").value, copies: $("d-copies").value, enabled: editing ? editing.enabled : true };
  $("d-save").disabled = true;
  try { await api("/api/models/save", { model, ...D.secret() }); } finally { $("d-save").disabled = false; }
  closeDrawer(); await refresh(); toast("Model saved"); checkModels();
});
async function addSeveral(names, conn, secret) {
  const MAX = 8, used = cfg().models.map((m) => m.color);
  let lanes = cfg().models.reduce((n, m) => n + (m.enabled ? m.copies : 0), 0), done = 0, off = 0;
  $("d-save").disabled = true;
  try {
    for (const model of names) {
      const color = COLORS.find((c) => !used.includes(c)) || COLORS[used.length % COLORS.length], enabled = lanes < MAX;
      await api("/api/models/save", { model: { ...conn, model, name: niceName(model), color, copies: 1, enabled }, ...(done ? {} : secret) });
      used.push(color); done++; if (enabled) lanes++; else off++;
    }
    closeDrawer();
  } finally { $("d-save").disabled = false; await refresh(); if (done) checkModels(); }
  const n = `${done} model${done === 1 ? "" : "s"} added`;
  toast(off ? `${n}. ${off} switched off, because a race has up to ${MAX} lanes.` : n);
}
$("d-del").onclick = attempt(async () => { if (!confirm(`Delete ${editing.name}? Saved results stay.`)) return; await api("/api/models/delete", { id: editing.id }); closeDrawer(); await refresh(); toast("Model deleted"); });

// ---- Prompts
let P = null, clean = "";                                  // the prompt in the editor, and how it looked when saved
const snap = () => JSON.stringify([$("p-name").value, $("p-text").value, P && P.attachment, isOn($("p-check")), $("p-expect").value, $("p-order").checked]);
const leavePrompt = () => { if (snap() === clean || confirm("Leave without saving this prompt?")) { if (snap() !== clean) openPrompt(cfg().prompts.find((p) => p.id === P.id) || cfg().prompts[0]); return true; } return false; };
function drawPromptList() {
  const q = $("psearch").value.trim().toLowerCase(), ps = cfg().prompts.filter((p) => !q || (p.name + " " + p.text).toLowerCase().includes(q));
  $("plist").replaceChildren(...(ps.length ? ps.map((p) => {
    const b = el("button", "row" + (P && P.id === p.id ? " sel" : "")), g = el("div", "grow"); b.type = "button";
    g.append(el("div", "t", p.name), el("div", "d", p.text)); b.append(g);
    if (p.custom) b.append(el("span", "pill", "Custom")); if (p.check) b.append(el("span", "pill", "Auto-check"));
    b.onclick = () => { if (P && P.id === p.id) return; if (leavePrompt()) openPrompt(p); }; return b;
  }) : [el("div", "empty", q ? "Nothing matches." : "No prompts yet.")]));
}
function openPrompt(p) {
  P = p ? { ...p } : { id: "", attachment: null, check: null };
  $("p-name").value = p ? p.name : ""; $("p-text").value = p ? p.text : "";
  setSwitch($("p-check"), !!P.check);
  $("p-expect").value = (P.check || []).map((g) => `${g.title}:\n` + g.expect.map(([n, v]) => `${n} = ${v}`).join("\n")).join("\n\n");
  $("p-order").checked = !!(P.check && P.check.some((g) => g.ordered));
  drawAttach(); clean = snap(); drawPromptList(); $("p-del").hidden = $("p-dup").hidden = !P.id;
}
function drawAttach() {
  const a = P.attachment, csv = !!a && /\.csv$/i.test(a.name);
  $("p-file").textContent = a ? `${a.name} attached · ${a.text.trim().split("\n").length - (csv ? 1 : 0)} ${csv ? "rows" : "lines"}` : "No file attached";
  $("p-attach").textContent = a ? "Replace" : "Attach file"; $("p-detach").hidden = !a; $("p-checkbox").hidden = !csv; $("p-expect-box").hidden = !isOn($("p-check"));
}
function readExpect() {
  const groups = [], ordered = $("p-order").checked;
  for (const raw of $("p-expect").value.split("\n")) {
    const ln = raw.trim(); if (!ln) continue;
    const m = ln.match(/^(.*?)\s*=\s*(-?[\d,]*\.?\d+)$/);
    if (m) { if (!groups.length) groups.push({ title: "Numbers", ordered, expect: [] }); groups.at(-1).expect.push([m[1], Number(m[2].replaceAll(",", ""))]); }
    else if (ln.endsWith(":")) groups.push({ title: ln.slice(0, -1), ordered, expect: [] });
    else throw new Error(`Auto-check can't read "${ln}". Use lines like: Priya = 196.50`);
  }
  if (!groups.length) throw new Error("Auto-check needs at least one line like: Priya = 196.50");
  return groups;
}
$("psearch").oninput = drawPromptList;
$("new-prompt").onclick = () => { if (leavePrompt()) { openPrompt(null); $("p-name").focus(); } };
$("p-attach").onclick = () => $("p-input").click();
$("p-input").onchange = attempt(async () => {
  const f = $("p-input").files[0]; $("p-input").value = ""; if (!f) return;
  if (f.size > 1e6) throw new Error("That file is too big (limit 1 MB).");
  let text; try { text = new TextDecoder("utf-8", { fatal: true }).decode(await f.arrayBuffer()); } catch { throw new Error("That file isn't plain text."); }
  P.attachment = { name: f.name, text: text.replace(/\r\n?/g, "\n") }; drawAttach();
});
$("p-detach").onclick = () => { P.attachment = null; setSwitch($("p-check"), false); drawAttach(); };
$("p-check").onclick = () => { setSwitch($("p-check"), !isOn($("p-check"))); drawAttach(); };
$("pedit").onsubmit = (e) => { e.preventDefault(); savePrompt(); };
const savePrompt = attempt(async () => {
  const csv = P.attachment && /\.csv$/i.test(P.attachment.name);
  const d = await api("/api/prompts/save", { id: P.id, name: $("p-name").value, text: $("p-text").value, attachment: P.attachment, check: csv && isOn($("p-check")) ? readExpect() : null });
  await refresh(); openPrompt(cfg().prompts.find((p) => p.id === d.id)); toast("Prompt saved");
});
$("p-dup").onclick = attempt(async () => { if (!leavePrompt()) return; const d = await api("/api/prompts/save", { ...P, id: "", name: (P.name + " copy").slice(0, 60) }); await refresh(); openPrompt(cfg().prompts.find((p) => p.id === d.id)); toast("Copy added"); });
$("p-del").onclick = attempt(async () => { if (!confirm(`Delete the prompt "${P.name}"?`)) return; await api("/api/prompts/delete", { id: P.id }); await refresh(); openPrompt(cfg().prompts[0]); toast("Prompt deleted"); });
$("restore").onclick = attempt(async () => { if (!confirm("Put the original five prompts back? Your changes to them are lost. Your own prompts stay.")) return; await api("/api/prompts/restore", {}); await refresh(); openPrompt(cfg().prompts[0]); toast("Prompts restored"); });

// ---- Judge
let J = null;
function drawJudge() {
  const j = cfg().judge; J = J || connForm($("j-conn"));
  setSwitch($("j-on"), j.enabled); setSwitch($("j-blind"), j.blind); $("j-scores").value = j.scores.join(", "); J.load(j);
  $("j-rules").value = j.instructions || cfg().judge_rules; ruleLink(); judgeNote();
}
const judgeNote = () => judgeClash($("j-same"), J.model());
$("judge").addEventListener("change", judgeNote); $("judge").addEventListener("click", judgeNote);
const ruleLink = () => { $("j-reset").hidden = $("j-rules").value.trim() === cfg().judge_rules; };
$("j-rules").oninput = ruleLink;
$("j-reset").onclick = () => { $("j-rules").value = cfg().judge_rules; ruleLink(); toast("Press Save judge to keep it."); };
const saveJudge = attempt(async () => {
  const judge = { ...J.conn(), model: J.model(), enabled: isOn($("j-on")), blind: isOn($("j-blind")), scores: $("j-scores").value.split(",").map((s) => s.trim()).filter(Boolean), instructions: $("j-rules").value };
  await api("/api/judge/save", { judge, ...J.secret() }); await refresh(); drawJudge(); toast(judge.enabled ? "Judge saved" : "Judge is off");
});
$("j-on").onclick = () => { setSwitch($("j-on"), !isOn($("j-on"))); if (!isOn($("j-on")) || J.model()) saveJudge(); else toast("Pick a model, then save the judge."); };
$("j-blind").onclick = () => setSwitch($("j-blind"), !isOn($("j-blind"))); $("j-save").onclick = () => { if (!J.model()) return toast("Pick a model for the judge first.", true); setSwitch($("j-on"), true); saveJudge(); };

// ---- General (saves by itself)
function drawGeneral() {
  const g = cfg().general;
  if (document.activeElement !== $("g-title")) $("g-title").value = g.title;
  if (document.activeElement !== $("g-max")) $("g-max").value = g.max_tokens;
  for (const k of ["mode", "access"]) [...$("g-" + k).children].forEach((b) => { b.classList.toggle("on", b.dataset.v === g[k]); b.onclick = () => { if (b.dataset.v !== g[k]) saveGeneral({ [k]: b.dataset.v }); }; });
  setSwitch($("g-think"), g.thinking);
  $("g-theme").replaceChildren(...THEMES.map(([id, name, bg, a, b]) => {
    const t = el("button", "theme" + (g.theme === id ? " on" : "")), pv = el("div", "pv"), x = el("span"), y = el("span"); pv.style.background = bg; x.style.background = a; y.style.background = b; pv.append(x, y); t.append(pv, name); t.onclick = () => saveGeneral({ theme: id }); return t;
  }));
  $("g-code-row").hidden = g.access !== "devices"; $("g-code").textContent = g.access_code;
  $("g-results").textContent = cfg().results; $("g-count").textContent = `${cfg().races} race${cfg().races === 1 ? "" : "s"} saved`;
}
const saveGeneral = attempt(async (change) => {
  try { await api("/api/general/save", { ...cfg().general, ...change }); }
  catch (e) { $("g-title").value = cfg().general.title; $("g-max").value = cfg().general.max_tokens; throw e; }
  if (change.access) await new Promise((r) => setTimeout(r, 900));      // the listener restarts
  await refresh(); toast("Saved");
});
[...$("mode").children].forEach((b) => { b.onclick = () => { if (b.dataset.v !== cfg().general.mode) saveGeneral({ mode: b.dataset.v }); }; });
$("g-title").onchange = () => saveGeneral({ title: $("g-title").value }); $("g-max").onchange = () => saveGeneral({ max_tokens: $("g-max").value });
$("g-think").onclick = $("think").onclick = () => saveGeneral({ thinking: !cfg().general.thinking });
$("g-newcode").onclick = attempt(async () => { await api("/api/access/new-code", {}); await refresh(); toast("New code. Your devices have to enter it again."); });
$("g-open").onclick = attempt(() => api("/api/results/open", {}));

// ---- start
window.addEventListener("hashchange", () => { closeDrawer(); route(); if (!$("page-race").hidden) window.scrollTo(0, 0); });
refresh().then(() => { route(); requestAnimationFrame(tick); }).catch((e) => toast(e.message, true));
