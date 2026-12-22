"use strict";
document.getElementById("form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const err = document.getElementById("err");
  err.textContent = "";
  try {
    const r = await fetch("/api/login", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ code: document.getElementById("code").value }) });
    if (r.ok) return location.reload();
    err.textContent = (await r.json()).error;
  } catch { err.textContent = "Can't reach Race. Is it still running?"; }
});
