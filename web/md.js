"use strict";
// ---- Small built-in Markdown + maths renderer (no downloads, works offline) ----
// Covers what chat answers use: headings, lists, bold, italics, code, tables, quotes, and simple LaTeX maths.
const esc = (s) => s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
const SUP = { "0":"⁰","1":"¹","2":"²","3":"³","4":"⁴","5":"⁵","6":"⁶","7":"⁷","8":"⁸","9":"⁹","+":"⁺","-":"⁻","n":"ⁿ","i":"ⁱ" };
const TEX = { Rightarrow:"⇒", rightarrow:"→", to:"→", Leftarrow:"⇐", leftarrow:"←", iff:"⇔", implies:"⇒",
  times:"×", cdot:"·", div:"÷", pm:"±", approx:"≈", neq:"≠", ne:"≠", leq:"≤", le:"≤", geq:"≥", ge:"≥",
  infty:"∞", pi:"π", theta:"θ", alpha:"α", beta:"β", lambda:"λ", mu:"μ", sigma:"σ", Delta:"Δ", sum:"∑",
  checkmark:"✓", circ:"°", degree:"°", ldots:"…", dots:"…", cdots:"⋯", quad:"  ", qquad:"    " };
function tex(t) {
  let s = esc(t);
  for (let i = 0; i < 3; i++) {
    s = s.replace(/\\(?:d|t)?frac\{([^{}]*)\}\{([^{}]*)\}/g, "<span class=fr><sup>$1</sup>⁄<sub>$2</sub></span>")
         .replace(/\\sqrt\{([^{}]*)\}/g, "√($1)")
         .replace(/\\(?:text|mathrm|mathbf|textbf|operatorname|boxed)\{([^{}]*)\}/g, "$1");
  }
  s = s.replace(/\\(left|right|displaystyle)\b/g, "")
       .replace(/\\([A-Za-z]+)/g, (m, w) => TEX[w] !== undefined ? TEX[w] : w)
       .replace(/\\[,;:! ]/g, " ").replace(/\\%/g, "%").replace(/\\\$/g, "$").replace(/\\\\/g, "<br>")
       .replace(/\^\{([^{}]*)\}/g, (m, x) => [...x].every((c) => SUP[c]) ? [...x].map((c) => SUP[c]).join("") : `<sup>${x}</sup>`)
       .replace(/\^([0-9n+\-])/g, (m, c) => SUP[c] || m)
       .replace(/_\{([^{}]*)\}/g, "<sub>$1</sub>").replace(/_([A-Za-z0-9])/g, "<sub>$1</sub>")
       .replace(/[{}]/g, "");
  return `<span class=math>${s}</span>`;
}
function inline(t) {
  const keep = [];
  const stash = (html) => `\u0000${keep.push(html) - 1}\u0000`;
  t = t.replace(/`([^`]+)`/g, (m, c) => stash(`<code>${esc(c)}</code>`))
       .replace(/\\\((.+?)\\\)/g, (m, x) => stash(tex(x)))
       .replace(/\$\$(.+?)\$\$/g, (m, x) => stash(tex(x)))
       // $maths$: the opening $ isn't followed by a space or digit (so "$1.05" stays money), the closing one
       // isn't preceded by a space or followed by a digit.
       .replace(/(^|[^\\$\w])\$(?![\s\d$])([^$\n]*?[^\s\\$])\$(?!\d)/g, (m, pre, x) => pre + stash(tex(x)));
  t = esc(t)
    .replace(/\*\*(.+?)\*\*/g, "<b>$1</b>").replace(/__(.+?)__/g, "<b>$1</b>")
    .replace(/(^|[^*A-Za-z_])\*(?![\s*])(.+?)\*(?![A-Za-z_*])/g, "$1<i>$2</i>")
    .replace(/~~(.+?)~~/g, "<s>$1</s>");
  return t.replace(/\u0000(\d+)\u0000/g, (m, i) => keep[+i]);
}
function renderMd(md) {
  const lines = md.replace(/\r/g, "").split("\n"), out = [];
  let i = 0;
  while (i < lines.length) {
    let ln = lines[i];
    if (/^\s*```/.test(ln)) {                                   // code block
      const buf = []; i++;
      while (i < lines.length && !/^\s*```/.test(lines[i])) buf.push(lines[i++]);
      i++; out.push(`<pre><code>${esc(buf.join("\n"))}</code></pre>`); continue;
    }
    if (/^\s*(\$\$|\\\[)\s*$/.test(ln)) {                       // display maths on its own lines
      const close = /\$\$/.test(ln) ? /^\s*\$\$\s*$/ : /^\s*\\\]\s*$/, buf = []; i++;
      while (i < lines.length && !close.test(lines[i])) buf.push(lines[i++]);
      i++; out.push(`<div class=dmath>${tex(buf.join(" "))}</div>`); continue;
    }
    let m;
    if ((m = ln.match(/^\s*(\$\$|\\\[)(.+)(\$\$|\\\])\s*$/))) { out.push(`<div class=dmath>${tex(m[2])}</div>`); i++; continue; }
    if ((m = ln.match(/^(#{1,6})\s+(.*)$/))) { const h = Math.min(m[1].length + 2, 6); out.push(`<h${h}>${inline(m[2])}</h${h}>`); i++; continue; }
    if (/^\s*([-*_])\s*\1\s*\1[\s\1]*$/.test(ln)) { out.push("<hr>"); i++; continue; }
    if (/^\s*\|.*\|\s*$/.test(ln) && i + 1 < lines.length && /^\s*\|?\s*:?-{2,}/.test(lines[i + 1])) {   // table
      const row = (l) => l.trim().replace(/^\||\|$/g, "").split("|").map((c) => inline(c.trim()));
      const head = row(ln); i += 2; const body = [];
      while (i < lines.length && /^\s*\|.*\|\s*$/.test(lines[i])) body.push(row(lines[i++]));
      out.push(`<table><tr>${head.map((c) => `<th>${c}</th>`).join("")}</tr>${body.map((r) => `<tr>${r.map((c) => `<td>${c}</td>`).join("")}</tr>`).join("")}</table>`);
      continue;
    }
    if (/^\s*([-*+]|\d+[.)])\s+/.test(ln)) {                    // list
      const ordered = /^\s*\d/.test(ln), items = [];
      while (i < lines.length && /^\s*([-*+]|\d+[.)])\s+/.test(lines[i])) {
        let it = lines[i++].replace(/^\s*([-*+]|\d+[.)])\s+/, "");
        while (i < lines.length && /^\s{2,}\S/.test(lines[i]) && !/^\s*([-*+]|\d+[.)])\s+/.test(lines[i])) it += " " + lines[i++].trim();
        items.push(`<li>${inline(it)}</li>`);
      }
      out.push(ordered ? `<ol>${items.join("")}</ol>` : `<ul>${items.join("")}</ul>`); continue;
    }
    if (/^\s*>/.test(ln)) {                                     // quote
      const buf = [];
      while (i < lines.length && /^\s*>/.test(lines[i])) buf.push(lines[i++].replace(/^\s*>\s?/, ""));
      out.push(`<blockquote>${inline(buf.join(" "))}</blockquote>`); continue;
    }
    if (!ln.trim()) { i++; continue; }
    const buf = [];                                             // paragraph
    while (i < lines.length && lines[i].trim() && !/^\s*(```|#{1,6}\s|([-*+]|\d+[.)])\s+|>|\$\$|\\\[)/.test(lines[i])) buf.push(lines[i++]);
    if (!buf.length) buf.push(lines[i++]);
    out.push(`<p>${buf.map(inline).join("<br>")}</p>`);
  }
  return out.join("");
}
