"use strict";
try { const t = localStorage.getItem("hm-theme"); if (t) document.documentElement.dataset.theme = t; } catch (_) {}
const U = document.getElementById("usuario"), W = document.getElementById("u-wrap");
fetch("/healthz").then((r) => r.json()).then((d) => {
  if (d.familia) { W.hidden = false; U.required = true; try { U.value = localStorage.getItem("hm-user") || ""; } catch (_) {} (U.value ? document.getElementById("senha") : U).focus(); }
  else document.getElementById("senha").focus();
}).catch(() => {});
document.getElementById("f").addEventListener("submit", async (e) => {
  e.preventDefault();
  const err = document.getElementById("err");
  err.textContent = "";
  const body = { senha: document.getElementById("senha").value };
  if (!W.hidden) body.usuario = U.value.trim().toLowerCase();
  const r = await fetch("/api/login", { method: "POST", credentials: "same-origin",
    headers: { "Content-Type": "application/json", "X-HM": "1" }, body: JSON.stringify(body) });
  if (r.ok) { try { if (body.usuario) localStorage.setItem("hm-user", body.usuario); } catch (_) {} location.href = "/"; return; }
  const d = await r.json().catch(() => ({}));
  err.textContent = d.detail || "Não foi possível entrar.";
});
