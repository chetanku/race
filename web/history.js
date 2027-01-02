"use strict";
// The History page, and the report. Both are drawn by the same code, so they always say the same thing.
const RAN = { together: "In parallel", "one-by-one": "One by one" }, RUNS_ON = { server: "Own server", openai: "OpenAI", anthropic: "Anthropic", other: "Other service" };
const STATUS = { done: "Done", "cut off": "Cut off", "no answer": "No answer", stopped: "Stopped", error: "Error", "not run": "Not run", running: "Didn't finish" };
let runs = [], shownRun = "";

// "2026-12-22 08:23:53" or "2026-12-22_082353" → 22 Dec 2026, 08:23
function when(at) {
  const m = String(at || "").match(/^(\d{4})-(\d\d)-(\d\d)[ _](\d\d):?(\d\d)/);
  return m ? `${+m[3]} ${["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"][m[2] - 1]} ${m[1]}, ${m[4]}:${m[5]}` : String(at || "");
}
function showHistory(id) {
  $("h-list").hidden = !!id; $("h-one").hidden = !id; $("h-where").textContent = S.settings.results;
  (id ? openRun(id) : listRuns()).catch((e) => { (id ? $("h-body") : $("h-rows")).replaceChildren(el("div", "empty", e.message)); });
}
async function listRuns() { runs = (await api("/api/history")).runs; drawRuns(); }
function drawRuns() {
  const q = $("h-search").value.trim().toLowerCase(), list = runs.filter((r) => !q || [r.title, r.question, ...r.lanes.map((L) => L.name)].join(" ").toLowerCase().includes(q));
  $("h-search").hidden = runs.length < 2;
  $("h-rows").replaceChildren(...(list.length ? list.map((r) => {
    const a = el("a", "row"), g = el("div", "grow"), who = el("div", "d racers"), failed = r.lanes.filter((L) => L.status !== "done").length;
    a.href = "#history/" + r.run;
    r.lanes.forEach((L, i) => { const s = el("span", "", L.name); s.style.setProperty("--c", L.color || COLORS[i % COLORS.length]); who.append(s); });
    g.append(el("div", "t", r.title), who); a.append(g);
    if (r.winner) a.append(el("span", "pill ok", "Winner: " + r.winner)); else if (r.judged) a.append(el("span", "pill", "Tie"));
    if (failed) a.append(el("span", "pill warn", failed === r.lanes.length ? "No finished answer" : `${failed} not finished`));
    a.append(el("span", "note date", when(r.at))); return a;
  }) : [el("div", "empty", runs.length ? "Nothing matches." : "No runs yet. Start a race and it shows up here.")]));
}
async function openRun(id) {
  shownRun = id; $("h-report").disabled = true; $("h-body").replaceChildren(el("p", "note", "Loading…"));
  const d = await api("/api/history/" + encodeURIComponent(id));
  if (shownRun !== id) return;
  $("h-body").replaceChildren(...drawRun(d)); $("h-report").disabled = false;
  $("h-body").querySelectorAll("pre").forEach((pre) => {
    const code = pre.textContent, b = el("button", "btn small copy", "Copy"), w = el("div", "codebox"); pre.replaceWith(w); w.append(b, pre);
    b.onclick = async () => { try { await navigator.clipboard.writeText(code); toast("Copied"); } catch { toast("Your browser didn't allow copying.", true); } };
  });
}

// ---- one run, as page elements
const num = (v, unit = "") => (v === undefined || v === null ? "–" : (typeof v === "number" ? v.toLocaleString("en-US") : v) + unit);
const secs = (v) => (v === undefined || v === null ? "–" : fmtS(v) + " s");
function part(title, ...kids) { const s = el("section", "rpart"); s.append(el("h3", "", title), ...kids); return s; }
function facts(rows) { return table(["", ""], rows.filter((r) => r[1] !== undefined && r[1] !== null && r[1] !== "").map(([k, v]) => [el("td", "fk", k), el("td", "", String(v))])); }
function nameTag(L, tag) { const e = el(tag, "who", L.info.name); e.style.setProperty("--c", L.info.color); return e; }
function drawRun(d) {
  const top = el("div", "rtop"); top.append(el("h2", "", d.kind === "load" ? "Load test" : d.prompt_name), el("p", "sub", when(d.at)));
  if (d.kind === "load") {
    return [top, part(d.lane, el("p", "note", [d.server_name, maker(d.model, d.provider), d.model].filter((x) => x && x !== "Other models").join(" · ")), loadTable(d.levels, d.color || COLORS[0])),
      part("How to read this", el("p", "", "Several people asked this model at the same moment. All together is every token written, divided by the time until the last person was done. Each person is the average speed one of them saw. Wait is the time to their first token."),
        ...(d.levels.some((r) => r.counted === false) ? [el("p", "", "This server sends no token counts, so these speeds are estimates.")] : [])), foot(d)];
  }
  // The same shape the race page uses.
  const all = d.lanes.map((L, i) => ({ info: { lane: L.lane, name: L.name, model: L.model, provider: L.provider, color: L.color || COLORS[i % COLORS.length], server_name: L.server_name || "" }, raw: L, result: L.result, checked: L.check }));
  const out = [top], R = (f) => all.map((L) => el("td", "", L.result ? f(L.result, L) : "–")), row = (label, f) => [el("td", "fk", label), ...R(f)];
  if (d.verdict) { const box = el("div"); drawVerdict(box, d.verdict, all); if (d.verdict.instructions) box.append(el("div", "vsub", "Your instructions to the judge"), el("p", "plain", d.verdict.instructions)); out.push(part("The judge", box)); }
  const lines = el("div"); if (all.length > 1 && scoreLines(lines, all)) out.push(part("Scoreboard", lines));
  const any = (f) => all.some((L) => L.result && f(L.result) !== undefined && f(L.result) !== null);
  out.push(part("Timings", table(["", ...all.map((L) => nameTag(L, "th"))], [
    [el("td", "fk", "Model"), ...all.map((L) => el("td", "", L.info.model))],
    [el("td", "fk", "Made by"), ...all.map((L) => el("td", "", maker(L.info.model, L.info.provider)))],
    ...(all.some((L) => L.info.server_name) ? [[el("td", "fk", "Server"), ...all.map((L) => el("td", "", L.info.server_name || "–"))]] : []),
    [el("td", "fk", "Ran on"), ...all.map((L) => el("td", "", ENGINES[L.raw.engine] ? `Own server, ${ENGINES[L.raw.engine]}` : RUNS_ON[L.info.provider] || L.info.provider))],
    [el("td", "fk", "Result"), ...all.map((L) => el("td", "", STATUS[L.raw.status] || L.raw.status))],
    ...(any((r) => r.server_ttft_s) ? [row("First token, from the server", (r) => secs(r.server_ttft_s))] : []),
    row("First token, our stopwatch", (r) => secs(r.first_token_s)),
    ...(any((r) => r.server_answer_s) ? [row("Answer started, from the server", (r) => (r.empty ? "–" : secs(r.server_answer_s)))] : []),
    row("Answer started, our stopwatch", (r) => (r.empty ? "–" : secs(r.first_word_s))),
    ...(any((r) => r.server_total_s) ? [row("Total, from the server", (r) => secs(r.server_total_s))] : []),
    row("Total, our stopwatch", (r) => secs(r.total_s)),
    ...(any((r) => r.server_gen_tps) ? [row("Tokens per second, from the server", (r) => num(r.server_gen_tps))] : []),
    row("Tokens per second, our stopwatch", (r) => num(r.tokens_per_s)), row("Words per second", (r) => num(r.words_per_s || null)),
    ...(any((r) => r.server_prefill_tps) ? [row("Reading speed, tokens per second", (r) => num(r.server_prefill_tps && Math.round(r.server_prefill_tps)))] : []),
    row("Tokens read", (r) => num(r.prompt_tokens) + (r.cached_tokens ? ` (${num(r.cached_tokens)} from cache)` : "")),
    row("Tokens written", (r) => num(r.out_tokens ?? r.tokens)), row("Of those, thinking", (r) => num(r.thinking_tokens)), row("Words in the answer", (r) => num(r.words)),
    ...(any((r) => r.note || null) ? [row("Note", (r) => r.note || "–")] : []),
  ])));
  if (!d.verdict) { const box = el("div"); if (drawChecks(box, all)) out.push(part("Code check", box)); }
  const q = el("div", "answer plain", d.prompt); out.push(part("Question", ...(d.attachment ? [el("p", "note", `${d.attachment} was attached and is included below.`)] : []), q));
  for (const L of all) {
    const a = el("div", "answer"), p = nameTag(L, "h3"), s = el("section", "rpart"), r = L.result;
    s.append(p, el("p", "note", [L.info.model, STATUS[L.raw.status] || L.raw.status, r && r.cut].filter(Boolean).join(" · ")));
    if (L.checked) { s.append(el("div", "check" + (L.checked.ran ? (L.checked.pass ? " ok" : " bad") : ""), "Code check: " + L.checked.summary)); }
    if (L.raw.answer) a.innerHTML = renderMd(L.raw.answer); else { a.className += L.raw.error ? " err" : ""; a.textContent = L.raw.error || "No answer came back."; }
    s.append(a);
    if (L.checked && L.checked.ran) s.append(el("div", "vsub", "What the script printed"), el("pre", "printed", (L.checked.stdout || "").trim() || L.checked.error || "(nothing)"));
    out.push(s);
  }
  out.push(part("Settings for this run", facts([["Models answered", RAN[d.mode] || d.mode], ["Thinking", !all.some((L) => isLocal(L.info.provider)) ? "" : (d.thinking ? "On" : "Off") + (all.every((L) => isLocal(L.info.provider)) ? "" : ", local models only")], ["Answer length limit", num(d.max_tokens) + " tokens"],
    ...all.filter((L) => L.raw.max_tokens).map((L) => [`${L.info.name}: answer length limit`, num(L.raw.max_tokens) + " tokens"]), ...all.filter((L) => L.raw.thinking_budget).map((L) => [`${L.info.name}: thinking budget`, num(L.raw.thinking_budget) + " tokens"]),
    ["Judge", d.verdict ? d.verdict.judge_model : "Not used"], ["Run ID", d.run]])));
  out.push(part("How this was measured", el("p", "", "Our stopwatch runs on the computer that ran Race. It starts when the question is sent and includes the network. Speed is counted from the first token to the last. Numbers marked \"from the server\" were measured by the model server itself and leave out the network and any time spent loading the model."),
    el("p", "", "One race is one sample. Run it a few times before you draw conclusions.")), foot(d));
  return out;
}
const foot = (d) => el("p", "note", `Made with Race ${d.version || S.version}`);

// ---- the report: one HTML file that opens anywhere and needs nothing else
async function downloadReport(id) {
  try {
    const d = await api("/api/history/" + encodeURIComponent(id)), css = await (await fetch("/app.css")).text(), main = el("main", "hist report");
    main.append(el("div", "note", "Race report"), ...drawRun(d));
    const title = esc(`Race report: ${d.kind === "load" ? "Load test" : d.prompt_name}, ${when(d.at)}`);
    const html = `<!doctype html>\n<html lang="en" data-theme="home-spotlight"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'"><title>${title}</title><style>${css}</style></head><body>${main.outerHTML}</body></html>\n`;
    const a = el("a"); a.href = URL.createObjectURL(new Blob([html], { type: "text/html" })); a.download = `race_${d.run}.html`;
    document.body.append(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(a.href), 10000); toast("Report downloaded");
  } catch (e) { toast(e.message, true); }
}
$("h-search").oninput = drawRuns; $("h-report").onclick = () => downloadReport(shownRun);
