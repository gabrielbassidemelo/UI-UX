"use strict";
(() => {
  const $ = (s, r = document) => r.querySelector(s);
  const $$ = (s, r = document) => Array.from(r.querySelectorAll(s));
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const view = $("#view");
  let META = null, charts = [], state = { tab: "hoje", sub: null, area: "recuperacao", days: 30, metric: null, cmp: 7, kind: "" };

  // ---------------------------------------------------------------- infra
  // Respostas de leitura ficam 5 min só na memória desta aba (nada em disco): trocar de tela não refaz as contas no servidor.
  // Qualquer gravação e o botão de atualizar limpam tudo.
  const memo = new Map(), MEMO_MS = 5 * 60 * 1000;
  async function api(path, opts = {}) {
    const isGet = !opts.method || opts.method === "GET";
    if (isGet && !opts.raw) { const m = memo.get(path); if (m && Date.now() - m.t < MEMO_MS) return structuredClone(m.v); }
    if (!isGet) memo.clear();
    const headers = { "X-HM": "1", ...(opts.raw ? {} : { "Content-Type": "application/json" }), ...(opts.headers || {}) };
    const r = await fetch(path, { credentials: "same-origin", ...opts, headers });
    if (r.status === 401) { location.href = "/login"; throw new Error("sessão expirada"); }
    if (!r.ok) { const d = await r.json().catch(() => ({})); throw new Error(d.detail || d.erro || r.statusText); }
    const j = await r.json();
    if (!isGet) memo.clear(); else if (!opts.raw) memo.set(path, { t: Date.now(), v: structuredClone(j) });
    return j;
  }
  const post = (path, body) => api(path, { method: "POST", body: JSON.stringify(body || {}) });
  let toastT;
  function toast(msg) { const t = $("#toast"); t.textContent = msg; t.hidden = false; clearTimeout(toastT); toastT = setTimeout(() => (t.hidden = true), 3500); }
  const css = (v) => getComputedStyle(document.documentElement).getPropertyValue(v).trim();
  const nf = (v, c = 0) => v == null ? "—" : Number(v).toLocaleString("pt-BR", { minimumFractionDigits: c, maximumFractionDigits: c });
  function fmtVal(key, v) {
    if (v == null) return "—";
    const m = META.metricas[key];
    if (m.unidade === "h") { const h = Math.floor(v), mi = Math.round((v - h) * 60); return mi === 60 ? `${h + 1}h00` : `${h}h${String(mi).padStart(2, "0")}`; }
    return `${nf(v, m.casas)}${m.unidade ? " " + m.unidade : ""}`;
  }
  const dateBR = (iso) => iso ? new Date(iso + (iso.length === 10 ? "T12:00:00" : "")).toLocaleDateString("pt-BR", { weekday: "short", day: "2-digit", month: "2-digit" }) : "—";
  const dtBR = (iso) => iso ? new Date(iso).toLocaleString("pt-BR", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" }) : "nunca";
  const todayISO = () => new Date(Date.now() - new Date().getTimezoneOffset() * 60000).toISOString().slice(0, 10);
  const CONF = { alta: "Confiança alta", "média": "Confiança média", media: "Confiança média", baixa: "Confiança baixa" };
  const chip = (cls, txt) => `<span class="chip ${esc(String(cls).replace(/\s/g, "_"))}">${esc(txt)}</span>`;
  const CLASSE = { verificada: ["ok", "Verificada"], parcialmente_verificada: ["media", "Parcialmente verificada"], nao_verificada: ["baixa", "Não verificada"], inadequada: ["erro", "Inadequada para a regra"] };
  const VERIF_AVISO = "Verificação feita por modelos de IA em bases públicas; não é auditoria humana independente";
  const seal = (r) => { const c = CLASSE[r.classe] || CLASSE.nao_verificada; return chip(c[0], c[1]); };
  const refs = (list) => (list || []).map((r) => `<p class="ref">${esc(r.referencia)} ${r.url ? `<a class="tap" href="${esc(r.url)}" target="_blank" rel="noopener noreferrer">DOI</a>` : ""}
    <br>${chip("", "Evidência " + r.grau)} ${seal(r)}<br>${esc(r.resumo)} <em>Limitações: ${esc(r.limitacoes)}</em>${r.observacao_verificacao ? `<br><span class="small muted">Verificação: ${esc(r.observacao_verificacao)}</span>` : ""}</p>`).join("")
    + ((list || []).length ? `<p class="small muted">${VERIF_AVISO}.</p>` : "");
  const evid = (list, label = "Evidências científicas") => list && list.length ? `<details><summary>${label} (${list.length})</summary><div class="inner">${refs(list)}</div></details>` : "";
  const URGENT_TXT = "Sintoma de alerta: procure atendimento de urgência agora (SAMU 192). Não treine e não use este painel para decidir o que fazer.";
  const SUSP = { alertas_de_tendencia: "Alertas de tendência", reduzir_treino_por_recuperacao: "Redução de treino por recuperação", progressao_de_carga: "Progressão de carga",
    calibracao_metabolica: "Calibração metabólica", analise_de_tendencias: "Análise de tendências", comparacoes_longitudinais: "Comparações de longo prazo",
    avaliacao_das_recomendacoes: "Avaliação das recomendações" };
  const calibCard = (c) => { const susp = (c.suspenso || []).map((k) => SUSP[k] || k);
    return `<div class="card calib"><h3 class="sec">Calibração: ${esc(c.rotulo)}</h3>
      <p class="small">${c.dias_validos} dia(s) com dados válidos${c.proximo ? ` · faltam ${c.proximo.faltam_dias} para o próximo estágio` : ""}.</p>
      ${c.observacao ? `<p class="notice">${esc(c.observacao)}</p>` : ""}
      ${susp.length ? `<p class="small"><strong>Ainda suspenso:</strong> ${esc(susp.join("; "))}.</p>` : `<p class="small">Nada suspenso por falta de dados.</p>`}
      <p class="small muted">${esc(c.nota)}</p></div>`; };
  const blockCard = (title, reason, faltam) => `<div class="card alert"><h3>${esc(title)}</h3><p>${esc(reason || "Indisponível no momento.")}</p>
    ${faltam && faltam.length ? `<p class="small"><strong>O que falta:</strong> ${esc(faltam.join(", "))}.</p>` : ""}<button class="link tap" data-go="config">Abrir perfil e triagem</button></div>`;
  function recCard(i) {
    return `<div class="card rec"><div class="q">${esc(i.pergunta)}</div><div class="what">${esc(i.o_que_fazer)}</div>
      ${chip(i.confianca, CONF[i.confianca] || i.confianca)}
      <details><summary>Por quê, dados usados e evidências</summary><div class="inner">
      <p><strong>Por quê:</strong> ${esc(i.por_que)}</p>
      ${i.dados.length ? `<p><strong>Dados usados:</strong></p><ul>${i.dados.map((d) => `<li>${esc(d)}</li>`).join("")}</ul>` : ""}
      ${i.limitacoes ? `<p><strong>Limitações:</strong> ${esc(i.limitacoes)}</p>` : ""}${refs(i.evidencias)}</div></details></div>`;
  }
  function formData(form) {
    const o = {};
    $$("input,select,textarea", form).forEach((el) => { if (!el.name) return;
      if (el.type === "radio") { if (el.checked) o[el.name] = el.value; } else o[el.name] = el.type === "checkbox" ? el.checked : el.value; });
    return o;
  }
  function onSubmit(sel, fn) {
    $$(sel).forEach((f) => f.addEventListener("submit", async (e) => {
      e.preventDefault();
      const b = $("button[type=submit]", f); if (b) b.disabled = true;
      try { await fn(formData(f), f); } catch (err) { toast("Não foi possível salvar: " + err.message); } finally { if (b) b.disabled = false; }
    }));
  }
  function killCharts() { charts.forEach((c) => c.destroy()); charts = []; }
  function baseOpts() {
    const text = css("--muted"), grid = css("--line");
    return { responsive: true, maintainAspectRatio: false, interaction: { mode: "index", intersect: false },
      plugins: { legend: { labels: { color: text, boxWidth: 12 } } },
      scales: { x: { ticks: { color: text, maxTicksLimit: 6 }, grid: { color: grid } }, y: { ticks: { color: text }, grid: { color: grid } } } };
  }
  const mkChart = (id, cfg) => { const c = new Chart($(id), cfg); charts.push(c); return c; };
  const shortDates = (ds) => ds.map((x) => x.slice(8, 10) + "/" + x.slice(5, 7));
  const periodBar = (cur) => `<div class="filters" role="group" aria-label="Período">${[7, 30, 90, 180, 365].map((d) => `<button data-days="${d}" class="${d === cur ? "on" : ""}">${d} dias</button>`).join("")}</div>`;

  // ---------------------------------------------------------------- tema
  function applyTheme(t) { if (t) document.documentElement.dataset.theme = t; else delete document.documentElement.dataset.theme; }
  try { applyTheme(localStorage.getItem("hm-theme")); } catch (_) {}
  $("#btn-theme").onclick = () => {
    const next = getComputedStyle(document.documentElement).colorScheme.includes("dark") ? "light" : "dark";
    try { localStorage.setItem("hm-theme", next); } catch (_) {}
    applyTheme(next); render();
  };

  // ---------------------------------------------------------------- navegação
  const TITLES = { hoje: "Hoje", saude: "Saúde", treino: "Treino", nutricao: "Comida", mais: "Mais", metabolismo: "Gasto de energia",
    composicao: "Peso e composição", suplementos: "Suplementos", exames: "Exames de sangue", evolucao: "Evolução e objetivos",
    coach: "Coach", recomendacoes: "Recomendações", relatorios: "Relatórios", config: "Configurações", garmin: "Conferência com o app", notas: "Anotações" };
  function go(tab, sub = null) { state.tab = tab; state.sub = sub; render(); window.scrollTo(0, 0); }
  $$("nav.tabs button").forEach((b) => (b.onclick = () => go(b.dataset.tab)));
  $("#btn-back").onclick = () => go("mais");
  async function render() {
    killCharts();
    const key = state.sub || state.tab;
    $$("nav.tabs button").forEach((x) => x.classList.toggle("on", x.dataset.tab === state.tab));
    $("#title").textContent = TITLES[key];
    $("#btn-back").hidden = !state.sub;
    view.innerHTML = `<p class="empty">Carregando…</p>`;
    try { await VIEWS[key](); } catch (e) { view.innerHTML = `<div class="card"><p>Não foi possível carregar esta área: ${esc(e.message)}</p><button class="secondary" id="retry">Tentar de novo</button></div>`; $("#retry").onclick = render; }
  }

  // ---------------------------------------------------------------- HOJE
  let SYMS = [];
  const TILES = [["sleep_seconds", "Sono", '<path d="M20 14.5A8 8 0 0 1 9.5 4a8 8 0 1 0 10.5 10.5z"/>'],
    ["hrv_last_night", "HRV da noite", '<path d="M3 12h4l2-6 4 12 2-6h6"/>'],
    ["resting_hr", "FC de repouso", '<path d="M12 20s-7-4.4-7-10a4 4 0 0 1 7-2.5A4 4 0 0 1 19 10c0 5.6-7 10-7 10z"/>'],
    ["recovery_score", "Recuperação", '<path d="M13 3L5 14h6l-1 7 8-11h-6l1-7z"/>'],
    ["bb_max", "Energia", '<path d="M13 3L5 14h6l-1 7 8-11h-6l1-7z"/>'], ["strain", "Esforço", '<path d="M4 18l5-6 4 3 7-9"/>']];
  async function vHoje() {
    if (!SYMS.length) SYMS = (await api("/api/seguranca/triagem")).sintomas;
    const [h, cal, ov] = await Promise.all([api("/api/home"), api("/api/calibracao"), api("/api/overview")]);
    $("#demo-banner").hidden = !h.demo;
    $("#subtitle").textContent = new Date(h.dia + "T12:00:00").toLocaleDateString("pt-BR", { weekday: "long", day: "numeric", month: "long" });
    const p = h.prontidao, s = h.sessao, n = h.nutricao, av = ov.avaliacoes || {};
    const sg = h.seguranca || { faltam: [], bloqueios: {} };
    const trBloq = sg.bloqueios.treino_plano, nuBloq = sg.bloqueios.metas_nutricionais || sg.bloqueios.metas_peso;
    const I = (d) => `<svg viewBox="0 0 24 24" aria-hidden="true">${d}</svg>`;
    // ---- veredito em linguagem simples
    const fora = TILES.filter(([k]) => av[k] && av[k].leitura === "desfavoravel").map(([, nome]) => /^(HRV|FC)/.test(nome) ? nome : nome.toLowerCase());
    const lista = fora.length ? fora.join(", ").replace(/, ([^,]*)$/, " e $1") : "";
    const V = {
      normal: ["ok", "✓", 100, "Corpo recuperado", "Bom dia para treinar", "Seus sinais estão dentro do seu normal. Pode seguir o treino planejado."],
      reduzido: ["mid", "–", 62, "Recuperação incompleta", "Pegue mais leve hoje", `${lista ? "Fora do seu normal: " + lista + ". " : ""}Mantenha o treino, com menos volume e sem forçar.`],
      recuperacao: ["low", "↓", 34, "Corpo pedindo descanso", "Dia de recuperação", `${lista ? "Fora do seu normal: " + lista + ". " : ""}Troque o treino por caminhada leve ou descanse.`],
      parar: ["stop", "!", 100, "Sintomas relatados", "Não treine hoje", p.urgente ? URGENT_TXT : "Você relatou sintomas. Descanse e procure avaliação se não melhorar."],
    }[p.nivel] || ["na", "?", 0, "Ainda sem dados suficientes", "Conhecendo o seu padrão", "Use a pulseira por alguns dias. Enquanto isso, o painel só descreve os seus dados."];
    const C = 2 * Math.PI * 36, wd = ["dom", "seg", "ter", "qua", "qui", "sex", "sáb"];
    const hero = `<section class="hero ${V[0]}" ${p.nivel === "parar" ? 'role="alert"' : ""}>
      <div class="hero-top"><div class="ring"><svg viewBox="0 0 84 84"><circle class="bg" cx="42" cy="42" r="36"/><circle class="fg" cx="42" cy="42" r="36" stroke-dasharray="${(C * V[2] / 100).toFixed(1)} ${C.toFixed(1)}"/></svg><b>${V[1]}</b></div>
        <div><p class="eyebrow">${esc(V[3])}</p><h3>${esc(V[4])}</h3></div></div>
      <p class="lead">${esc(V[5])}</p>
      <div class="week" aria-label="Recuperação nos últimos 7 dias">${h.tendencia_recuperacao.map((d) => `<span><i class="${esc(d.status)}"></i>${wd[new Date(d.dia + "T12:00:00").getDay()]}</span>`).join("")}</div>
      <div class="foot"><span>Últimos 7 dias</span><button class="link" data-go="recomendacoes">Por que essa recomendação?</button></div></section>`;
    // ---- quatro números
    const tile = ([k, nome, ico]) => { const a = av[k]; if (!a || a.valor == null) return "";
      const m = META.metricas[k], txt = fmtVal(k, a.valor), sp = txt.lastIndexOf(" ");
      const num = m.unidade && m.unidade !== "h" && sp > 0 ? `${esc(txt.slice(0, sp))}<small>${esc(txt.slice(sp + 1))}</small>` : esc(txt);
      const st = a.leitura === "desfavoravel" ? [a.padrao === "persistente" ? "warn" : "bad", a.padrao === "persistente" ? "Fora há dias" : "Fora do normal"]
        : a.leitura === "favoravel" ? ["good", "Acima do normal"] : a.base_confiavel ? ["", "No seu normal"] : ["", "Aprendendo seu padrão"];
      return `<button class="tile" data-tab="saude"><span class="lbl">${I(ico)}${esc(nome)}</span><div class="val">${num}</div><span class="pill ${st[0]}">${st[1]}</span>
        ${a.mediana != null && a.base_confiavel ? `<span class="usual">Seu normal: ${esc(fmtVal(k, a.mediana))}</span>` : ""}</button>`; };
    const tiles = TILES.map(tile).filter(Boolean).slice(0, 4).join("");
    // ---- plano de hoje
    const trTxt = trBloq && s.tipo !== "descanso" ? ["Treino suspenso", "Veja o motivo em Treino"]
      : s.tipo === "forca" ? [s.titulo, `Musculação · cerca de ${s.sessao.duracao_min} min · ${s.sessao.exercicios.length} exercícios`]
      : s.tipo === "cardio" ? [s.titulo, `${s.cardio.duracao_min} min · ${s.cardio.intensidade}`]
      : s.tipo === "sem_plano" ? ["Você ainda não tem um plano", "Toque para criar o seu"] : [s.titulo, (s.texto || "").split(".")[0] + "."];
    if (h.coach) { trTxt[0] = h.coach; trTxt[1] = "Plano de 12 semanas · toque para falar com o Coach"; }
    const pct = n.meta && n.meta.kcal ? Math.min(100, 100 * n.total.kcal / n.meta.kcal) : 0;
    const foodTxt = n.meta_bloqueada ? ["Metas de alimentação suspensas", "Veja o motivo em Comida"]
      : n.meta ? [`${nf(n.total.kcal)} de ${nf(n.meta.kcal)} kcal`, `Proteína ${nf(n.total.protein_g)} de ${nf(n.meta.proteina_g)} g`] : ["Sem meta definida", "Toque para revisar a proposta"];
    const plan = `<div class="plan">
      <button class="plan-row" ${h.coach ? 'data-go="coach"' : 'data-tab="treino"'}><span class="ico">${I('<path d="M6 8v8M3 10v4M18 8v8M21 10v4M6 12h12"/>')}</span><span class="txt"><b>${esc(trTxt[0])}</b><small>${esc(trTxt[1])}</small></span><span class="chev">›</span></button>
      <button class="plan-row" data-tab="nutricao"><span class="ico">${I('<path d="M12 7c-2-2.5-6-1.5-6 3 0 4 2.5 9 6 9s6-5 6-9c0-4.5-4-5.5-6-3z"/><path d="M12 7c0-2 1-3 2.5-3.5"/>')}</span><span class="txt"><b>${esc(foodTxt[0])}</b><small>${esc(foodTxt[1])}</small>${n.meta && !n.meta_bloqueada ? `<div class="mini"><i style="width:${pct}%"></i></div>` : ""}</span><span class="chev">›</span></button>
      <button class="plan-row" id="open-ck"><span class="ico">${I('<path d="M9 11l3 3 8-8"/><path d="M20 12v6a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2h9"/>')}</span><span class="txt"><b>Como você está hoje?</b><small>${p.triagem_respondida ? '<span class="done">Check-in feito</span> · toque para rever' : "Leva 30 segundos e ajusta o treino de hoje"}</small></span><span class="chev">›</span></button></div>`;
    const scale = (name, label, max, lo, hi) => `<fieldset class="scale"><legend>${label}</legend><div class="opts">${Array.from({ length: max }, (_, i) => `<label><input type="radio" name="${name}" value="${i + 1}"><span>${i + 1}</span></label>`).join("")}</div><div class="ends"><span>${lo}</span><span>${hi}</span></div></fieldset>`;
    const susp = (cal.suspenso || []).length;
    view.innerHTML = `
      ${p.urgente ? `<div class="card alert urgent" role="alert"><h3>Procure atendimento</h3><p>${esc(URGENT_TXT)}</p></div>` : ""}
      ${sg.faltam && sg.faltam.length ? blockCard("Complete seu perfil de saúde", "Sem essas respostas o painel só descreve seus dados: treino, metas e suplementos personalizados ficam suspensos.", []) : ""}
      ${hero}
      ${tiles ? `<div class="tiles">${tiles}</div>` : ""}
      <h2>Seu plano de hoje</h2>${plan}
      ${h.experimento ? `<div class="card"><h3 class="sec">Experimento: ${esc(h.experimento.nome)}</h3><p>Hoje: <strong>${esc(h.experimento.condicao)}</strong></p>
        ${h.experimento.registrado ? `<p class="small muted">Dia já registrado.</p>` : `<div class="hstack"><button class="secondary" data-exp="${h.experimento.id}" data-ok="1">Segui</button><button class="secondary" data-exp="${h.experimento.id}" data-ok="0">Não segui</button></div>`}</div>` : ""}
      ${h.alertas.length ? `<h2>${h.alertas.length === 1 ? "1 aviso" : h.alertas.length + " avisos"}</h2><div class="notes">${h.alertas.map((a) => `<details><summary>${esc(a.title)}</summary><div class="inner"><p>${esc(a.message)}</p><button class="secondary" data-ack="${a.id}">Entendi, pode ocultar</button></div></details>`).join("")}</div>` : ""}
      <details class="sheet" id="ck-sheet"><summary>Check-in de hoje</summary><div class="inner"><form class="f" id="checkin">
        ${scale("sleep_quality", "Como você dormiu?", 5, "muito mal", "muito bem")}
        ${scale("fatigue", "Cansaço", 5, "nenhum", "exausto")}
        ${scale("soreness", "Dor muscular", 5, "nenhuma", "muita")}
        ${scale("perceived_stress", "Estresse", 5, "tranquilo", "muito alto")}
        <fieldset class="tri"><legend>Algum destes sintomas hoje?</legend>
          ${SYMS.map((x) => `<label class="opt"><input type="checkbox" data-sym="${esc(x.chave)}" data-urg="${x.urgente ? 1 : 0}"><span>${esc(x.texto)}</span></label>`).join("")}
          <label class="opt"><input type="checkbox" id="sym-none"><span><strong>Nenhum destes</strong></span></label>
          <div id="urgent-warn" class="card alert urgent" role="alert" hidden><h3>Procure atendimento</h3><p>${esc(URGENT_TXT)}</p></div></fieldset>
        <details><summary>Mais detalhes (opcional)</summary><div class="inner"><div class="f two" style="display:grid;gap:10px;grid-template-columns:1fr 1fr">
          <label>Recuperação (1–10)<input name="perceived_recovery" type="number" min="1" max="10" step="1" inputmode="numeric"></label>
          <label>Seguiu a recomendação de ontem?<select name="adherence"><option value="">não informar</option><option value="sim">Sim</option><option value="parcial">Em parte</option><option value="nao">Não</option></select></label>
          <label>Cafeína (mg)<input name="caffeine_mg" type="number" min="0" max="1500" inputmode="numeric"></label>
          <label>Último café<input name="caffeine_last_time" type="time"></label>
          <label>Álcool (doses)<input name="alcohol_units" type="number" min="0" max="30" inputmode="numeric"></label>
          <label>Água (ml)<input name="water_ml" type="number" min="0" max="10000" step="50" inputmode="numeric"></label>
          <label class="full">Observações<input name="symptoms" maxlength="300" placeholder="opcional"></label></div></div></details>
        <button class="primary" type="submit">Salvar check-in</button></form></div></details>
      <details class="sheet"><summary>Registrar uma refeição</summary><div class="inner"><form class="f" id="quick-meal"><label>O que você comeu? Ex.: 150 g frango grelhado, 200 g arroz cozido
          <input name="texto" autocomplete="off" required></label><button class="primary" type="submit">Registrar</button></form></div></details>
      ${h.proximas_acoes.length ? `<h2>Para não esquecer</h2><div class="card"><ul>${h.proximas_acoes.map((a) => `<li>${esc(a)}</li>`).join("")}</ul></div>` : ""}
      ${h.objetivos.length ? `<h2>Objetivos</h2><div class="card">${h.objetivos.map(goalRow).join("")}</div>` : ""}
      ${susp ? calibCard(cal) : ""}
      <p class="subtle">${esc(cal.dias_validos)} dias de dados da pulseira · ${esc((cal.rotulo || "").split(" (")[0].toLowerCase())}. O painel compara você com você mesmo; não é diagnóstico.</p>`;
    $("#open-ck").onclick = () => { const d = $("#ck-sheet"); d.open = true; d.scrollIntoView({ behavior: "smooth", block: "start" }); };
    const ck = await api("/api/checkin");
    Object.entries(ck).forEach(([k, v]) => { if (v == null || k === "adherence") return;
      const r = $(`#checkin input[type=radio][name=${k}][value="${Math.round(v)}"]`); if (r) { r.checked = true; return; }
      const el = $(`#checkin [name=${k}]:not([type=radio])`); if (el) el.value = v; });
    if (ck.adherence != null) $("#checkin [name=adherence]").value = ck.adherence >= 1 ? "sim" : ck.adherence > 0 ? "parcial" : "nao";
    const syms = $$("#checkin [data-sym]"), none = $("#sym-none"), warn = $("#urgent-warn");
    const updWarn = () => { warn.hidden = !syms.some((c) => c.checked && c.dataset.urg === "1"); };   // local: não depende do servidor
    try { const tri = ck.triagem ? JSON.parse(ck.triagem) : null;
      if (tri) { syms.forEach((c) => { c.checked = tri[c.dataset.sym] === true; }); none.checked = !syms.some((c) => c.checked); } } catch (_) {}
    syms.forEach((c) => c.addEventListener("change", () => { if (c.checked) none.checked = false; updWarn(); }));
    none.addEventListener("change", () => { if (none.checked) syms.forEach((c) => { c.checked = false; }); updWarn(); });
    updWarn();
    onSubmit("#checkin", async (d) => {
      const marked = syms.some((c) => c.checked);
      if (marked || none.checked) d.triagem = Object.fromEntries(syms.map((c) => [c.dataset.sym, c.checked]));
      const r = await post("/api/checkin", d);
      if (r.urgente) { warn.hidden = false; toast("Sintoma de alerta: procure atendimento (SAMU 192)"); }
      else { toast("Check-in salvo"); render(); } });
    onSubmit("#quick-meal", async (d) => { const r = await post("/api/refeicoes", d); toast(`Registrado: ${nf(r.total.kcal)} kcal` + (r.nao_encontrados.length ? ` (não reconhecido: ${r.nao_encontrados.join(", ")})` : "")); render(); });
    $$("[data-ack]").forEach((b) => (b.onclick = async () => { await post(`/api/alerts/${b.dataset.ack}/ack`); render(); }));
    $$("[data-exp]").forEach((b) => (b.onclick = async () => { await post(`/api/experimentos/${b.dataset.exp}/dia`, { seguiu: b.dataset.ok === "1" }); render(); }));
    wireNav();
  }
  function wireNav() {
    $$("[data-go]", view).forEach((b) => (b.onclick = () => go("mais", b.dataset.go)));
    $$("[data-tab]", view).forEach((b) => (b.onclick = () => go(b.dataset.tab)));
  }
  const goalRow = (g) => `<div class="row"><span>${esc(g.rotulo)}<small>${g.atual ?? "—"} → ${nf(g.alvo, 1)} ${esc(g.unidade)} até ${dateBR(g.prazo)}</small>
    <div class="bar" style="min-width:160px"><i style="width:${Math.max(0, Math.min(100, g.progresso_pct || 0))}%"></i></div></span>
    <span class="r">${g.progresso_pct != null ? g.progresso_pct + "%" : ""}<small>${esc(g.situacao)}</small></span></div>`;

  // ---------------------------------------------------------------- SAÚDE
  const AREAS = {
    recuperacao: { nome: "Recuperação", keys: ["recovery_score", "hrv_last_night", "strain", "bb_max", "training_readiness", "stress_avg", "bb_min", "sleep_stress_avg", "recovery_time_h"] },
    sono: { nome: "Sono", keys: ["sleep_seconds", "sleep_score", "deep_seconds", "rem_seconds", "light_seconds", "awake_seconds", "awake_count", "sleep_efficiency", "sleep_consistency", "sleep_need_seconds", "sleep_disturbances", "sleep_resp_avg", "sleep_spo2_avg", "skin_temp_dev", "skin_temp_c"] },
    coracao: { nome: "Coração", keys: ["resting_hr", "hrv_last_night", "hrv_weekly_avg", "avg_hr", "vo2max", "min_hr", "max_hr", "spo2_avg"] },
  };
  async function vSaude() {
    const A = AREAS[state.area];
    if (!A.keys.includes(state.metric)) state.metric = A.keys[0];
    $("#subtitle").textContent = "Comparado ao seu próprio histórico";
    const [o, ins] = await Promise.all([api("/api/overview"), api(`/api/insights?days=${Math.max(state.days, 14)}`)]);
    const kpis = A.keys.filter((k) => o.avaliacoes[k]).map((k) => { const a = o.avaliacoes[k];
      const st = a.leitura === "desfavoravel" ? [a.padrao === "persistente" ? "warn" : "bad", a.padrao === "persistente" ? "Fora há dias" : "Fora do normal"]
        : a.leitura === "favoravel" ? ["good", "Acima do normal"] : a.sentido === "sem_base" ? ["", "Aprendendo"] : ["", "No seu normal"];
      return `<button class="tile ${k === state.metric ? "sel" : ""}" data-metric="${k}"><span class="lbl">${esc(a.rotulo)}</span><div class="val sm">${fmtVal(k, a.valor)}</div><span class="pill ${st[0]}">${st[1]}</span>
        ${a.mediana != null && a.sentido !== "sem_base" ? `<span class="usual">Seu normal: ${fmtVal(k, a.mediana)}</span>` : ""}</button>`; }).join("");
    const tr = ins.frases_tendencia.filter((s) => A.keys.some((k) => s.startsWith(META.metricas[k].rotulo)));
    view.innerHTML = `<div class="seg" role="tablist">${Object.entries(AREAS).map(([k, v]) => `<button data-area="${k}" class="${k === state.area ? "on" : ""}">${v.nome}</button>`).join("")}</div>
      <div class="tiles">${kpis || `<p class="muted">Sem dados para hoje.</p>`}</div>
      <h2>${esc(META.metricas[state.metric].rotulo)} ao longo do tempo</h2>
      ${periodBar(state.days)}
      <div class="card chart-card"><div class="chart-wrap"><canvas id="c-main"></canvas></div><p id="chart-note" class="muted small"></p></div>
      <p class="small muted" style="margin:0 4px">Toque em um dos números acima para ver o gráfico dele.</p>
      ${state.area === "sono" ? `<h2>Fases do sono</h2><div class="card chart-card"><div class="chart-wrap short"><canvas id="c-sleep"></canvas></div></div>` : ""}
      <h2>Tendências</h2><div class="card"><ul>${(tr.length ? tr : ["Nenhuma tendência estatisticamente consistente no período."]).map((s) => `<li>${esc(s)}</li>`).join("")}</ul>
        ${ins.regularidade_sono && state.area === "sono" ? `<p class="small">Horário mediano de dormir: <strong>${esc(ins.regularidade_sono.horario_mediano)}</strong> (±${ins.regularidade_sono.desvio_min} min).</p>` : ""}</div>
      <details class="sheet"><summary>Análise estatística deste indicador</summary><div class="inner" id="stat"><p class="muted">Calculando…</p></div></details>
      ${state.area === "recuperacao" ? `<h2>Associações observadas</h2><div class="card"><ul>${(ins.frases_associacao.length ? ins.frases_associacao : ["Nenhuma associação moderada ou forte (ou dados insuficientes)."]).map((s) => `<li>${esc(s)}</li>`).join("")}</ul><p class="small muted">Associação não implica causa.</p></div>` : ""}`;
    $$("[data-area]").forEach((b) => (b.onclick = () => { state.area = b.dataset.area; render(); }));
    $$("[data-days]").forEach((b) => (b.onclick = () => { state.days = +b.dataset.days; render(); }));
    $$("[data-metric]").forEach((b) => (b.onclick = () => { state.metric = b.dataset.metric; render(); }));
    const k = state.metric, m = META.metricas[k];
    const d = await api(`/api/series?keys=${k}&days=${state.days}`);
    const labels = shortDates(d.datas), b = d.base[k];
    const ds = [{ label: m.rotulo, data: d.series[k], borderColor: css("--accent"), backgroundColor: css("--accent"), pointRadius: state.days > 90 ? 0 : 2, tension: 0.2 },
      { label: "Média móvel 7 dias", data: d.series[k + "__mm7"], borderColor: css("--muted"), borderDash: [5, 4], pointRadius: 0, tension: 0.3 }];
    if (b) { ds.push({ label: "_inf", data: labels.map(() => b.faixa[0]), borderColor: "transparent", pointRadius: 0 });
      ds.push({ label: "Faixa usual", data: labels.map(() => b.faixa[1]), borderColor: "transparent", backgroundColor: "rgba(59,130,246,0.13)", pointRadius: 0, fill: "-1" }); }
    const cfg = { type: "line", data: { labels, datasets: ds }, options: baseOpts() };
    cfg.options.plugins.legend.labels.filter = (i) => !i.text.startsWith("_");
    mkChart("#c-main", cfg);
    const n = d.series[k].filter((v) => v != null).length;
    $("#chart-note").textContent = b ? `Faixa usual: ${fmtVal(k, b.faixa[0])} a ${fmtVal(k, b.faixa[1])} (mediana ${fmtVal(k, b.mediana)}, ${b.n} dias). ${n} dias com dado.` : `${n} dias com dado. Linha de base em construção.`;
    if (state.area === "sono") {
      const keys = "deep_seconds,light_seconds,rem_seconds,awake_seconds";
      const sd = await api(`/api/series?keys=${keys}&days=${Math.min(state.days, 90)}`);
      const col = { deep_seconds: "#1e3a8a", light_seconds: "#60a5fa", rem_seconds: "#a78bfa", awake_seconds: "#f59e0b" };
      const opts = baseOpts(); opts.scales.x.stacked = true; opts.scales.y.stacked = true;
      mkChart("#c-sleep", { type: "bar", options: opts, data: { labels: shortDates(sd.datas), datasets: keys.split(",").map((kk) => ({ label: META.metricas[kk].rotulo, backgroundColor: col[kk], stack: "s",
        data: sd.series[kk].map((v) => v == null ? null : (kk === "awake_seconds" ? v / 60 : v)) })) } });
    }
    const st = await api(`/api/estatistica?key=${k}`);
    const base = Object.entries(st.bases).map(([w, x]) => `<div class="row"><span>Base de ${w} dias<small>${x.n} dias com dado${x.confiavel ? "" : " · ainda insuficiente"}</small></span><span class="r">${x.mediana != null ? fmtVal(k, x.mediana) : "—"}</span></div>`).join("");
    const wd = st.dia_da_semana, f = st.previsao;
    $("#stat").innerHTML = base +
      `<p class="small">${wd ? (wd.relevante ? `Há efeito de dia da semana (amplitude ${nf(wd.amplitude_z, 1)} desvios): ${Object.entries(wd.desvios).map(([d2, v]) => `${d2} ${v > 0 ? "+" : ""}${nf(v, 1)}`).join(", ")}.` : "Sem efeito relevante de dia da semana.") : "Dados insuficientes para avaliar dia da semana (mínimo 35 dias)."}</p>
       <p class="small">${st.mudanca ? `Mudança de nível detectada (${st.mudanca.direcao}) com início estimado em ${dateBR(st.mudanca.inicio)}.` : "Nenhuma mudança de nível detectada nos últimos 60 dias."}</p>
       <p class="small">${f ? `Previsão de 1 dia (teste em ${f.n_teste} dias não usados na escolha): modelo escolhido “${esc(f.escolhido)}”, erro ${nf(f.ganho_pct_teste, 1)}% menor que repetir o último valor.` : "Dados insuficientes para avaliar modelos de previsão (mínimo 42 dias)."}</p>
       <p class="small muted">${esc(st.nota)}</p>`;
  }

  // ---------------------------------------------------------------- TREINO
  async function vTreino() {
    const [t, cal] = await Promise.all([api("/api/treino"), api("/api/calibracao")]);
    $("#subtitle").textContent = t.ativo ? `Plano ativo · ${t.ativo.dias_forca}×/semana` : "Sem plano ativo";
    const h = t.hoje, p = h.prontidao;
    const exHtml = (e, logging) => `<div class="ex"><h4>${esc(e.exercicio)}</h4>
      <div class="exmeta"><span><b>${e.series}</b> ${e.series === 1 ? "série" : "séries"}</span><span><b>${e.reps[0]}–${e.reps[1]}</b> repetições</span><span>descanso <b>${e.descanso_s}s</b></span><span>pare com <b>${e.rir}</b> de sobra</span></div>
      ${e.progressao ? `<p class="small load">${esc(e.progressao.texto)}</p>` : ""}
      <details><summary>${logging ? "Registrar série · técnica" : "Técnica e alternativas"}</summary><div class="inner">
      ${logging ? `<form class="f two logset" data-ex="${esc(e.chave)}"><label>Carga (kg)<input name="carga_kg" type="number" step="0.5" min="0" inputmode="decimal" required value="${e.progressao && e.progressao.carga_kg != null ? e.progressao.carga_kg : ""}"></label>
        <label>Repetições<input name="reps" type="number" min="1" max="100" inputmode="numeric" required></label>
        <label>Quantas sobraram? (opcional)<input name="rir" type="number" min="0" max="10" inputmode="numeric"></label>
        <button class="secondary" type="submit" style="align-self:end">Registrar série</button></form>` : ""}
      <p>${esc(e.tecnica)}</p>${e.alternativas.length ? `<p class="muted">Alternativas: ${esc(e.alternativas.join("; "))}</p>` : ""}</div></details></div>`;
    let today = "";
    if (h.tipo === "forca") today = `${(h.ajustes || []).map((a) => `<p class="notice">${esc(a)}</p>`).join("")}${h.sessao.exercicios.map((e) => exHtml(e, true)).join("")}`;
    else if (h.tipo === "cardio") today = `<p class="lead">${h.cardio.duracao_min} min · ${esc(h.cardio.intensidade)}</p><p class="small muted">${esc(h.cardio.objetivo)}</p>${h.cardio.ajuste ? `<p class="notice">${esc(h.cardio.ajuste)}</p>` : ""}`;
    else today = `<p class="lead">${esc(h.texto || "")}</p>`;
    const planHtml = (pl) => pl.sessoes.map((s) => `<details><summary>${esc(s.nome)} · cerca de ${s.duracao_min} min</summary><div class="inner">${s.exercicios.map((e) => exHtml(e, false)).join("")}</div></details>`).join("") +
      `<p class="small"><strong>Cardio:</strong> ${pl.cardio.map((c) => `${esc(c.tipo)} ${c.duracao_min} min`).join(" · ") || "—"}</p>
       <p class="small"><strong>Periodização:</strong> ${pl.mesociclo.map((m) => esc(m.nome)).join(" → ")}</p>
       <p class="small"><strong>Progressão:</strong> ${esc(pl.progressao)}</p><p class="small">${esc(pl.mobilidade)}</p>
       <p class="small"><strong>Séries semanais por grupo:</strong> ${Object.entries(pl.series_semanais_por_grupo).map(([g, n]) => `${esc(g)} ${n}`).join(", ")}</p>
       ${pl.observacoes.map((o) => `<p class="notice">${esc(o)}</p>`).join("")}`;
    const RD = { normal: ["good", "Corpo recuperado"], reduzido: ["bad", "Recuperação incompleta: treino mais leve"], recuperacao: ["warn", "Corpo pedindo descanso"], parar: ["warn", "Sintomas relatados"] }[p.nivel] || ["", "Sem dados suficientes"];
    const metaLine = h.tipo === "forca" ? `cerca de ${h.sessao.duracao_min} min · ${h.sessao.exercicios.length} exercícios${h.semana ? " · " + esc(h.semana) : ""}` : "";
    const susp = (cal.suspenso || []).length;
    view.innerHTML = `
      ${p.urgente ? `<div class="card alert urgent" role="alert"><h3>Procure atendimento</h3><p>${esc(URGENT_TXT)}</p></div>` : ""}
      ${t.bloqueio ? blockCard("Plano de treino suspenso", t.bloqueio, t.faltam) : ""}
      ${t.faltam.length && !t.bloqueio ? `<div class="notice">Para gerar um plano, complete o perfil: ${esc(t.faltam.join(", "))}. <button class="link" data-go="config">Abrir perfil</button></div>` : ""}
      ${t.proposto ? `<div class="card"><span class="pill bad">Aguardando sua confirmação</span><h3 class="sec" style="margin-top:10px">Novo plano proposto</h3><p class="small muted">Motivo: ${esc(t.proposto.motivo || "")}</p>${planHtml(t.proposto)}
        <button class="primary" id="confirm-plan" data-id="${t.proposto.id}" style="width:100%">Confirmar e ativar este plano</button></div>` : ""}
      <section class="card today"><span class="pill ${RD[0]}">${esc(RD[1])}</span>
        <h3 class="big-title">${esc(h.titulo)}</h3>${metaLine ? `<p class="muted small">${metaLine}</p>` : ""}
        ${h.tipo === "forca" && h.sessao.aquecimento ? `<p class="small"><strong>Aquecimento:</strong> ${esc(h.sessao.aquecimento)}</p>` : ""}${today}
        <details><summary>Por que essa recomendação?</summary><div class="inner"><ul>${(p.sinais.length ? p.sinais : ["Nenhum sinal desfavorável."]).map((x) => `<li>${esc(x)}</li>`).join("")}</ul><p>${esc(p.regra)}</p><p>${chip(p.confianca, CONF[p.confianca])}</p></div></details>
        <p class="small muted">${esc(h.seguranca)}</p></section>
      <details class="sheet"><summary>Registrar o treino que fiz</summary><div class="inner"><form class="f two" id="log-session">
        <label>Tipo<select name="tipo"><option value="forca">Musculação</option><option value="cardio">Cardio</option><option value="mobilidade">Mobilidade</option></select></label>
        <label>Duração (min)<input name="duracao_min" type="number" min="1" max="400" inputmode="numeric"></label>
        <label>Esforço (1 leve – 10 máximo)<input name="rpe" type="number" min="1" max="10" inputmode="numeric"></label>
        <label>Período<select name="periodo"><option value="manhã">Manhã</option><option value="tarde">Tarde</option><option value="noite">Noite</option></select></label>
        <label class="full">Seguiu a recomendação de hoje? <select name="seguiu"><option value="">não informar</option><option value="1">Sim</option><option value="0">Não</option></select></label>
        <button class="primary full" type="submit">Salvar treino</button></form></div></details>
      <h2>Últimos 7 dias</h2>
      <div class="tiles"><div class="tile"><span class="lbl">Treinos</span><div class="val">${t.semana.sessoes.length}</div></div>
        <div class="tile"><span class="lbl">Carga levantada</span><div class="val">${nf(t.semana.volume_total_kg / 1000, 1)}<small>t</small></div></div></div>
      ${Object.keys(t.semana.series_por_grupo).length ? `<div class="card"><p class="small muted" style="margin-top:0">Séries por grupo muscular</p><div class="tags">${Object.entries(t.semana.series_por_grupo).map(([g, n]) => `<span>${esc(g)} <b>${n}</b></span>`).join("")}</div></div>` : ""}
      <div class="card"><form class="f" id="hist"><label>Evolução de um exercício<select name="exercicio">${(t.ativo ? [...new Map(t.ativo.sessoes.flatMap((x) => x.exercicios).map((e) => [e.chave, e.exercicio])).entries()] : []).map(([k, n]) => `<option value="${esc(k)}">${esc(n)}</option>`).join("")}</select></label><button class="secondary" type="submit">Ver evolução</button></form>
        <div id="hist-out"></div></div>
      <h2>Mais sobre o seu treino</h2>
      ${t.ativo ? `<details class="sheet"><summary>Meu plano da semana</summary><div class="inner">${planHtml(t.ativo)}</div></details>` : ""}
      <details class="sheet"><summary>Zonas de frequência cardíaca</summary><div class="inner">${t.zonas.disponivel ? `<div class="tbl"><table><thead><tr><th>Zona</th><th>Faixa</th><th>Uso</th></tr></thead><tbody>${t.zonas.zonas.map((z) => `<tr><td>${z.zona}</td><td>${z.de}–${z.ate} bpm</td><td>${esc(z.uso)}</td></tr>`).join("")}</tbody></table></div>
        ${t.zonas.aviso ? `<p class="notice">${esc(t.zonas.aviso)}</p>` : ""}<p class="small muted">FC máx. ${t.zonas.fc_max} bpm (${esc(t.zonas.origem)}); repouso ${t.zonas.fc_repouso} bpm; ${esc(t.zonas.metodo)}.</p>` : `<p class="muted">Ainda não há dados suficientes: ${esc((t.zonas.faltam || []).join(", ") || "informe a data de nascimento no perfil")}.</p>`}</div></details>
      <details class="sheet"><summary>Limites de segurança e evidências</summary><div class="inner"><p class="small">Séries semanais por grupo: até ${Object.values(t.limites.max_series_grupo_semana).join("/")} (iniciante/intermediário/avançado) · treino intervalado intenso: até ${t.limites.max_hiit_semana}×/semana · aumento de carga: até ${t.limites.max_aumento_carga_pct}% por vez · no máximo ${t.limites.max_sessoes_semana} sessões por semana. Esses limites não mudam sozinhos.</p>${evid(t.evidencias)}</div></details>
      <div class="card"><button class="secondary" id="propose-plan" style="width:100%" ${t.faltam.length || t.bloqueio ? "disabled" : ""}>${t.ativo ? "Pedir um novo plano" : "Criar meu plano"}</button>
        <p class="small muted">Qualquer mudança de plano só vale depois que você confirmar.</p></div>
      ${susp ? calibCard(cal) : ""}`;
    wireNav();
    const conf = $("#confirm-plan"); if (conf) conf.onclick = async () => { await post(`/api/treino/confirmar/${conf.dataset.id}`); toast("Plano ativado"); render(); };
    $("#propose-plan").onclick = async () => { try { await post("/api/treino/propor", {}); toast("Proposta criada: revise e confirme"); render(); } catch (e) { toast(e.message); } };
    $$(".logset").forEach((f) => f.addEventListener("submit", async (e) => { e.preventDefault(); const d = formData(f);
      try { await post("/api/treino/serie", { ...d, exercicio: f.dataset.ex }); toast("Série registrada"); f.querySelector("[name=reps]").value = ""; } catch (err) { toast(err.message); } }));
    onSubmit("#log-session", async (d) => { await post("/api/treino/sessao", { ...d, sessao: h.titulo, seguiu_recomendacao: d.seguiu === "" ? null : d.seguiu === "1" }); toast("Sessão salva"); });
    onSubmit("#hist", async (d) => { const r = await api(`/api/treino/historico?exercicio=${encodeURIComponent(d.exercicio)}`);
      $("#hist-out").innerHTML = r.historico.length ? `<div class="chart-wrap short"><canvas id="c-hist"></canvas></div><p class="small muted">${esc(r.nota)}</p>` : `<p class="muted">Sem registros deste exercício.</p>`;
      if (r.historico.length) mkChart("#c-hist", { type: "line", options: baseOpts(), data: { labels: shortDates(r.historico.map((x) => x.date)), datasets: [
        { label: "1RM estimado (kg)", data: r.historico.map((x) => Math.round(x.e1rm * 10) / 10), borderColor: css("--accent"), tension: 0.2 },
        { label: "Carga máxima (kg)", data: r.historico.map((x) => x.carga), borderColor: css("--muted"), borderDash: [5, 4], tension: 0.2 }] } }); });
  }

  // ---------------------------------------------------------------- NUTRIÇÃO
  async function vNutricao() {
    const n = await api("/api/nutricao");
    const s = n.resumo, rev = n.revisao, c = rev.calculada || {};
    $("#subtitle").textContent = new Date(s.dia + "T12:00:00").toLocaleDateString("pt-BR", { weekday: "long", day: "numeric", month: "long" });
    const tgt = (t) => `<div class="row"><span>Calorias</span><span class="r">${nf(t.kcal)} kcal</span></div>
      <div class="row"><span>Proteína<small>${t.proteina_faixa_g_kg[0]}–${t.proteina_faixa_g_kg[1]} g/kg na literatura</small></span><span class="r">${t.proteina_g} g</span></div>
      <div class="row"><span>Carboidrato</span><span class="r">${t.carboidrato_g} g</span></div><div class="row"><span>Gordura</span><span class="r">${t.gordura_g} g</span></div>
      <div class="row wrap"><span>Fibra</span><span class="r">${t.fibra_g == null ? "sem meta (evidência não verificada)" : t.fibra_g + " g"}</span></div><div class="row wrap"><span>Água</span><span class="r">${t.agua_ml == null ? "sem meta (evidência não verificada)" : nf(t.agua_ml) + " ml"}</span></div>
      <p class="small">${esc(t.por_refeicao.texto)}. Balanço: ${t.balanco_kcal > 0 ? "+" : ""}${nf(t.balanco_kcal)} kcal sobre um gasto estimado de ${nf(t.tdee.kcal)} kcal (${nf(t.tdee.intervalo[0])}–${nf(t.tdee.intervalo[1])}).</p>
      ${t.observacoes.map((o) => `<p class="notice">${esc(o)}</p>`).join("")}<p class="small muted">${esc(t.limitacoes)}</p>`;
    const m = s.meta, tot = s.total, pct = m && m.kcal ? 100 * tot.kcal / m.kcal : 0, left = m ? Math.round(m.kcal - tot.kcal) : null;
    const mac = (lbl, cur, goal) => `<div><small>${lbl}</small><b>${nf(cur)}<span> / ${nf(goal)} g</span></b><div class="bar ${goal && cur / goal > 1.08 ? "over" : ""}"><i style="width:${goal ? Math.min(100, 100 * cur / goal) : 0}%"></i></div></div>`;
    view.innerHTML = `
      ${rev.estado === "indisponivel" ? blockCard("Meta de alimentação indisponível", c.bloqueio || (c.faltam && c.faltam.length ? "Faltam informações para calcular a meta." : "Metas não calculadas no momento."), [...(c.faltam || []), ...(c.evidencia_pendente || [])]) : ""}
      ${rev.estado === "proposta" ? `<div class="card"><span class="pill bad">Aguardando sua confirmação</span><h3 class="sec" style="margin-top:10px">Nova meta proposta</h3><p class="small">${esc(rev.motivo)}</p>${tgt(c)}
        <button class="primary" id="confirm-meta" style="width:100%">Confirmar esta meta</button></div>` : ""}
      ${m ? `<section class="card"><div class="kcal"><b>${nf(tot.kcal)}</b><span>de ${nf(m.kcal)} kcal hoje</span></div>
        <div class="bar big ${pct > 108 ? "over" : ""}"><i style="width:${Math.min(100, pct)}%"></i></div>
        <p class="small muted" style="margin:0">${left > 0 ? `Faltam ${nf(left)} kcal para a meta` : left < 0 ? `${nf(-left)} kcal acima da meta` : "Meta atingida"}</p>
        <div class="macro">${mac("Proteína", tot.protein_g, m.proteina_g)}${mac("Carboidrato", tot.carb_g, m.carboidrato_g)}${mac("Gordura", tot.fat_g, m.gordura_g)}</div></section>`
        : `<section class="card"><div class="kcal"><b>${nf(tot.kcal)}</b><span>kcal registradas hoje</span></div><p class="small muted">Sem meta em vigor.</p></section>`}
      <details class="sheet" open><summary>Registrar o que comi</summary><div class="inner">
        ${n.alimentos_na_base ? "" : `<p class="notice">A base de alimentos ainda está vazia no servidor. Por enquanto, use "Informar os valores".</p>`}
        <form class="f" id="meal-text"><label>Escreva o que comeu, com as quantidades<textarea name="texto" rows="2" placeholder="150 g frango grelhado, 200 g arroz cozido, 1 banana" required></textarea></label>
        <div class="hstack"><button class="primary" type="submit" style="flex:1">Registrar</button><button class="secondary" type="button" id="preview">Conferir antes</button></div></form><div id="preview-out"></div>
        <details><summary>Informar os valores eu mesmo</summary><div class="inner"><form class="f two" id="meal-manual">
          <label class="full">Descrição<input name="descricao" required maxlength="200"></label>
          <label>Calorias<input name="kcal" type="number" min="0" max="6000" inputmode="numeric" required></label><label>Proteína (g)<input name="proteina_g" type="number" min="0" step="0.1" inputmode="decimal"></label>
          <label>Carboidrato (g)<input name="carboidrato_g" type="number" min="0" step="0.1" inputmode="decimal"></label><label>Gordura (g)<input name="gordura_g" type="number" min="0" step="0.1" inputmode="decimal"></label>
          <button class="secondary full" type="submit">Salvar</button></form></div></details></div></details>
      <h2>Refeições de hoje</h2><div class="card">
        ${s.refeicoes.length ? s.refeicoes.map((r) => `<div class="meal"><div class="t"><b>${esc(r.description)}</b><small>${r.time ? esc(r.time) + " · " : ""}proteína ${nf(r.protein_g)} g · carbo ${nf(r.carb_g)} g · gordura ${nf(r.fat_g)} g${r.uncertainty_pct ? ` · ±${nf(r.uncertainty_pct)}%` : ""}</small></div>
          <div class="k">${nf(r.kcal)} kcal<button class="danger" data-del="${r.id}">remover</button></div></div>`).join("") : `<p class="empty">Nada registrado hoje ainda.</p>`}</div>
      ${n.consistencia.length ? `<div class="card"><h3 class="sec">Vale conferir</h3><ul>${n.consistencia.map((x) => `<li>${esc(x)}</li>`).join("")}</ul></div>` : ""}
      <h2>Mais sobre a sua alimentação</h2>
      ${m && rev.estado !== "proposta" ? `<details class="sheet"><summary>Minha meta e como foi calculada</summary><div class="inner">${tgt(m)}${chip(m.confianca, CONF[m.confianca])}</div></details>` : ""}
      <details class="sheet"><summary>Limites de segurança e evidências</summary><div class="inner"><p class="small">Redução máxima de ${n.limites.deficit_max_pct}% do gasto estimado · perda máxima de ${n.limites.perda_max_pct_semana}% do peso por semana · piso de ${n.limites.piso_kcal.masculino}/${n.limites.piso_kcal.feminino} kcal (homens/mulheres) · ajuste máximo de ${n.limites.ajuste_max_kcal} kcal por revisão. Finalidade informativa; não substitui nutricionista.</p>
        <p class="small muted">Registro por foto: ${esc(n.foto.motivo)}</p>${evid(n.evidencias)}</div></details>`;
    wireNav();
    const cm = $("#confirm-meta"); if (cm) cm.onclick = async () => { await post("/api/nutricao/confirmar"); toast("Meta confirmada"); render(); };
    $$("[data-del]").forEach((b) => (b.onclick = async () => { await api(`/api/refeicoes/${b.dataset.del}`, { method: "DELETE" }); render(); }));
    $("#preview").onclick = async () => { const r = await post("/api/refeicoes/previa", { texto: $("#meal-text [name=texto]").value });
      $("#preview-out").innerHTML = (r.itens.length ? `<div class="tbl"><table><thead><tr><th>Alimento reconhecido</th><th class="num">g</th><th class="num">kcal</th></tr></thead><tbody>${r.itens.map((i) => `<tr><td>${esc(i.alimento)}${i.porcao_assumida ? " <em>(porção assumida)</em>" : ""}</td><td class="num">${i.gramas}</td><td class="num">${i.kcal}</td></tr>`).join("")}</tbody></table></div>
        <p class="small">Total ${nf(r.total.kcal)} kcal · P ${nf(r.total.protein_g)} g · incerteza estimada ±${nf(r.incerteza_pct)}%</p>` : `<p class="muted">Nenhum alimento reconhecido.</p>`) +
        (r.nao_encontrados.length ? `<p class="notice">Não reconhecido: ${esc(r.nao_encontrados.join(", "))}</p>` : ""); };
    onSubmit("#meal-text", async (d) => { await post("/api/refeicoes", d); toast("Refeição registrada"); render(); });
    onSubmit("#meal-manual", async (d) => { await post("/api/refeicoes", d); toast("Refeição registrada"); render(); });
  }

  // ---------------------------------------------------------------- MAIS
  async function vMais() {
    $("#subtitle").textContent = META.pessoa ? `Conta de ${META.pessoa}` : "Todas as áreas";
    const ic = (d) => `<svg viewBox="0 0 24 24" aria-hidden="true">${d}</svg>`;
    const groups = [["Acompanhar", [
        ["coach", "Coach", "Plano de 12 semanas, treino do dia e conversa", '<path d="M4 5h16v11H9l-5 4z"/><path d="M8 9h8M8 12h5"/>'],
        ["recomendacoes", "Recomendações de hoje", "O porquê de cada orientação", '<path d="M9 18h6M10 21h4M12 3a6 6 0 0 0-4 10.5c.7.7 1 1.5 1 2.5h6c0-1 .3-1.8 1-2.5A6 6 0 0 0 12 3z"/>'],
        ["relatorios", "Relatórios", "Manhã, noite, semana e mês", '<path d="M6 3h9l4 4v14H6z"/><path d="M9 12h7M9 16h7M9 8h3"/>'],
        ["evolucao", "Evolução e objetivos", "Seu progresso ao longo do tempo", '<path d="M4 19V5M4 19h16M8 15l3-4 3 2 5-7"/>'],
        ["notas", "Anotações", "O que você escreveu ou mandou pelo Telegram", '<path d="M5 4h14v16H5z"/><path d="M8 9h8M8 13h8M8 17h4"/>']]],
      ["Corpo", [
        ["composicao", "Peso e composição", "Peso, gordura e tendência", '<circle cx="12" cy="7" r="3"/><path d="M6 21v-2a6 6 0 0 1 12 0v2"/>'],
        ["metabolismo", "Gasto de energia", "Quanto seu corpo gasta por dia", '<path d="M12 3c1 3 4 4.5 4 8a4 4 0 0 1-8 0c0-1.500.5-2.500 1.500-3.500C9.500 9 11 6 12 3z"/>'],
        ["exames", "Exames de sangue", "Registro e tendências", '<path d="M9 3h6M10 3v6l-5 9a2 2 0 0 0 1.800 3h10.400a2 2 0 0 0 1.800-3l-5-9V3"/>'],
        ["suplementos", "Suplementos", "O que a ciência diz para o seu caso", '<rect x="4" y="9" width="16" height="6" rx="3"/><path d="M12 9v6"/>']]],
      ["Sistema", [
        ["garmin", "Conferência com o app", `Compare com o ${META.app}`, '<path d="M4 12l5 5L20 6"/>'],
        ["config", "Configurações", "Perfil, pulseira, backup e senha", '<circle cx="12" cy="12" r="3"/><path d="M12 2v3M12 19v3M2 12h3M19 12h3M5 5l2 2M17 17l2 2M19 5l-2 2M7 17l-2 2"/>']]]];
    view.innerHTML = groups.map(([g, items]) => `<h2>${g}</h2><div class="plan">${items.map(([k, t, d, svg]) =>
      `<button class="plan-row" data-go="${k}"><span class="ico">${ic(svg.replace(/\.(\d)00/g, ".$1"))}</span><span class="txt"><b>${esc(t)}</b><small>${esc(d)}</small></span><span class="chev">›</span></button>`).join("")}</div>`).join("") +
      `<p class="subtle">${esc(META.aviso)}</p>`;
    wireNav();
  }
  const rangeBar = (lo, hi, v, min, max) => { const p = (x) => Math.max(0, Math.min(100, 100 * (x - min) / (max - min || 1)));
    return `<div class="range" aria-hidden="true"><i style="left:${p(lo)}%;width:${p(hi) - p(lo)}%"></i><b style="left:${p(v)}%"></b></div>`; };

  async function vMetabolismo() {
    const m = await api("/api/metabolismo");
    $("#subtitle").textContent = "Estimativas, não medições clínicas";
    const e = m.estimativa, b = m.tmb, vias = Object.entries(m.vias);
    const all = vias.flatMap(([, v]) => v.intervalo), mn = Math.min(...all, 1500) - 100, mx = Math.max(...all, 3000) + 100;
    const NOME = { formula: "Fórmula × atividade", garmin: "Calorias medidas pela pulseira", adaptativa: "Recalibrada pelos seus dados" };
    view.innerHTML = `<div class="notice">${esc(m.aviso)}</div>
      <div class="card"><h3 class="sec">Gasto diário total estimado</h3>${e ? `<div class="big">${nf(e.kcal)} kcal</div><p class="small">Intervalo plausível: ${nf(e.intervalo[0])}–${nf(e.intervalo[1])} kcal · origem: ${esc(e.origem)}</p>${chip(e.confianca, CONF[e.confianca])}` : `<p class="muted">Complete o perfil (sexo, nascimento, altura) para estimar.</p>`}
        ${m.adaptativa_indisponivel ? `<p class="notice">Recalibração ainda indisponível: ${esc(m.adaptativa_indisponivel)}</p>` : ""}
        ${m.adaptacao ? `<p class="notice"><strong>Hipótese:</strong> ${esc(m.adaptacao.texto)}</p>` : ""}</div>
      <h2>Três estimativas independentes</h2><div class="card">${vias.map(([k, v]) => `<div class="row" style="border:0"><span>${NOME[k]}<small>${esc(v.detalhe)}</small></span><span class="r">${nf(v.kcal)} kcal</span></div>${rangeBar(v.intervalo[0], v.intervalo[1], v.kcal, mn, mx)}${v.aviso ? `<p class="notice">${esc(v.aviso)}</p>` : ""}`).join("") || `<p class="muted">Sem dados suficientes.</p>`}</div>
      <h2>Taxa metabólica basal</h2><div class="card">${b.disponivel ? `<div class="row"><span>Mifflin-St Jeor<small>${b.peso_kg} kg (${esc(b.peso_origem)}), ${b.idade} anos</small></span><span class="r">${nf(b.mifflin)} kcal<small>${nf(b.intervalo[0])}–${nf(b.intervalo[1])}</small></span></div>
        ${b.cunningham ? `<div class="row"><span>Cunningham<small>massa magra ${b.massa_livre_gordura_kg} kg (${esc(b.gordura_origem)})</small></span><span class="r">${nf(b.cunningham)} kcal</span></div><p class="small muted">${esc(b.nota_cunningham)}</p>` : `<p class="small muted">Cunningham exige percentual de gordura registrado em Composição.</p>`}
        <p class="small muted">${esc(b.nota)}</p>` : `<p class="muted">Faltam: ${esc(b.faltam.join(", "))}.</p>`}</div>
      <h2>Balanço e peso</h2><div class="card"><div class="row"><span>Tendência de peso</span><span class="r">${m.peso.suficiente ? `${m.peso.kg_semana > 0 ? "+" : ""}${nf(m.peso.kg_semana, 2)} kg/sem<small>IC95% ${nf(m.peso.kg_semana_ic[0], 2)} a ${nf(m.peso.kg_semana_ic[1], 2)}</small>` : "insuficiente"}</span></div>
        <div class="row"><span>Registro alimentar completo</span><span class="r">${m.registro_alimentar.dias_completos} dias (${nf(m.registro_alimentar.cobertura * 100)}%)</span></div>
        ${m.vias.adaptativa ? `<div class="row"><span>Ingestão média registrada</span><span class="r">${nf(m.vias.adaptativa.ingestao_media)} kcal</span></div>
        <p class="small muted">Energia por kg de variação de peso usada: ${nf(m.vias.adaptativa.densidade.lo)}–${nf(m.vias.adaptativa.densidade.hi)} kcal/kg (${esc(m.vias.adaptativa.densidade.base)}).</p>` : ""}</div>
      <h2>Estratégias com respaldo científico</h2>${m.estrategias.map((s) => `<div class="card"><h3 class="sec">${esc(s.titulo)}</h3><p>${esc(s.texto)}</p>${evid(s.evidencias)}</div>`).join("")}
      <div class="card">${evid(m.evidencias, "Referências dos cálculos")}</div>`;
  }

  async function vComposicao() {
    const c = await api(`/api/composicao?days=${state.days < 30 ? 30 : state.days}`);
    const t = c.tendencia, last = c.medidas[c.medidas.length - 1];
    $("#subtitle").textContent = last ? `Última pesagem: ${nf(last.weight_kg, 1)} kg em ${dateBR(last.date)}` : "Sem pesagens";
    view.innerHTML = `${periodBar(state.days < 30 ? 30 : state.days).replace('data-days="7"', 'data-days="7" hidden')}
      <div class="card chart-card"><div class="chart-wrap"><canvas id="c-w"></canvas></div><p class="small muted">${esc(c.nota)}</p></div>
      <div class="card"><div class="row"><span>Peso suavizado</span><span class="r">${t.suavizado_kg != null ? nf(t.suavizado_kg, 1) + " kg" : "—"}</span></div>
        <div class="row"><span>Tendência (até 6 semanas)</span><span class="r">${t.suficiente ? `${t.kg_semana > 0 ? "+" : ""}${nf(t.kg_semana, 2)} kg/sem (${nf(t.pct_semana, 2)}%)<small>IC95% ${nf(t.kg_semana_ic[0], 2)} a ${nf(t.kg_semana_ic[1], 2)}</small>` : "insuficiente"}</span></div>
        ${t.suficiente ? `<div class="row"><span>Oscilação diária típica</span><span class="r">±${nf(t.ruido_diario_kg, 1)} kg</span></div>` : `<p class="small muted">${esc(t.motivo || "")}</p>`}</div>
      <h2>Registrar medida</h2><div class="card"><form class="f two" id="weight"><label>Peso (kg)<input name="peso_kg" type="number" step="0.1" min="30" max="300" inputmode="decimal" required></label>
        <label>Data<input name="dia" type="date" value="${todayISO()}"></label><label>Gordura (%) opcional<input name="gordura_pct" type="number" step="0.1" min="3" max="60" inputmode="decimal"></label>
        <label>Cintura (cm) opcional<input name="cintura_cm" type="number" step="0.5" min="40" max="200" inputmode="decimal"></label><button class="primary full" type="submit">Salvar</button></form>
        <p class="small muted">Pese-se de manhã, em jejum, nas mesmas condições, 3 ou mais vezes por semana.</p></div>
      <h2>Medidas recentes</h2><div class="card">${c.medidas.slice(-10).reverse().map((m) => `<div class="row"><span>${dateBR(m.date)}<small>${esc(m.source)}</small></span><span class="r">${nf(m.weight_kg, 1)} kg${m.body_fat_pct ? ` · ${nf(m.body_fat_pct, 1)}%` : ""}</span></div>`).join("") || `<p class="empty">Nenhuma medida.</p>`}</div>`;
    $$("[data-days]").forEach((b) => (b.onclick = () => { state.days = +b.dataset.days; render(); }));
    mkChart("#c-w", { type: "line", options: baseOpts(), data: { labels: shortDates(c.datas), datasets: [
      { label: "Pesagens (kg)", data: c.peso, borderColor: "transparent", backgroundColor: css("--muted"), pointRadius: 3, showLine: false },
      { label: "Tendência suavizada", data: c.peso_suavizado, borderColor: css("--accent"), pointRadius: 0, tension: 0.3, spanGaps: true }] } });
    onSubmit("#weight", async (d) => { await post("/api/peso", d); toast("Medida salva"); render(); });
  }

  const SUP = { potencialmente_relevante: "Potencialmente relevante", desnecessario: "Desnecessário", inadequado: "Inadequado para você", requer_avaliacao: "Requer avaliação profissional", dados_insuficientes: "Dados insuficientes", evidencia_nao_verificada: "Evidência não verificada" };
  async function vSuplementos() {
    const s = await api("/api/suplementos");
    $("#subtitle").textContent = "Avaliação informativa por evidência";
    if (!s.disponivel) { view.innerHTML = blockCard("Avaliação de suplementos indisponível", s.texto, s.faltam); wireNav(); return; }
    view.innerHTML = `<div class="notice">${esc(s.aviso)}</div>` + s.itens.map((i) => `<div class="card"><h3 class="sec">${esc(i.nome)}</h3>
      <p>${chip(i.status, SUP[i.status] || i.status)} ${chip("", "Evidência " + i.evidencia)}</p><p>${esc(i.justificativa)}</p>
      ${i.contraindicacoes_aplicaveis.map((c) => `<p class="notice"><strong>Contraindicação:</strong> ${esc(c)}</p>`).join("")}${i.interacoes_aplicaveis.map((c) => `<p class="notice"><strong>Interação:</strong> ${esc(c)}</p>`).join("")}
      <details><summary>Ficha completa</summary><div class="inner"><p><strong>Finalidade:</strong> ${esc(i.finalidade)}</p><p><strong>População estudada:</strong> ${esc(i.populacao)}</p>
        <p><strong>Benefícios esperados:</strong> ${esc(i.beneficios)}</p><p><strong>Doses estudadas na literatura:</strong> ${esc(i.dose)}</p><p><strong>Horário:</strong> ${esc(i.horario)}</p>
        <p><strong>Efeitos adversos:</strong> ${esc(i.adversos)}</p><p><strong>Contraindicações:</strong> ${esc(i.contraindicacoes_gerais.join(" ") || "Nenhuma específica conhecida em adultos saudáveis.")}</p>
        <p><strong>Interações com medicamentos:</strong> ${esc(i.interacoes_gerais.join(" ") || "Nenhuma relevante conhecida.")}</p><p><strong>Sono e recuperação:</strong> ${esc(i.sono)}</p>
        <p><strong>Custo-benefício:</strong> ${esc(i.custo)}</p><p><strong>Avaliação profissional:</strong> ${esc(i.profissional)}</p>${refs(i.evidencias)}</div></details></div>`).join("") +
      `<div class="card"><form class="f" id="sub-q"><label>Consultar outra substância<input name="nome" required maxlength="60"></label><button class="secondary" type="submit">Consultar</button></form><div id="sub-out"></div>${evid(s.evidencias_gerais, "Referências gerais")}</div>`;
    onSubmit("#sub-q", async (d) => { const r = await api(`/api/suplementos/consulta?nome=${encodeURIComponent(d.nome)}`);
      $("#sub-out").innerHTML = r.recusado ? `<p class="notice">${esc(r.motivo)}</p>` : (r.resultados.length ? refs(r.resultados) : `<p class="muted">Nada na base de evidências sobre isso. Ausência de evidência cadastrada não é recomendação.</p>`); });
  }

  const FLAG = { abaixo: "abaixo da referência", acima: "acima da referência", dentro: "dentro da referência", sem_referencia: "sem referência informada" };
  async function vExames() {
    const x = await api("/api/exames");
    $("#subtitle").textContent = "Registro pessoal; não é diagnóstico";
    view.innerHTML = `<div class="notice">${esc(x.aviso)}</div>
      ${x.atencao.length ? `<div class="card alert"><h3>Para levar ao médico</h3><ul>${x.atencao.map((a) => `<li>${esc(a)}</li>`).join("")}</ul></div>` : ""}
      <div class="card">${x.itens.map((i) => `<div class="row"><span>${esc(i.analito)}<small>${dateBR(i.data)}${i.laboratorio ? " · " + esc(i.laboratorio) : ""} · ref. ${i.ref_min ?? "—"}–${i.ref_max ?? "—"} ${esc(i.unidade)}${i.tendencia ? ` · ${i.tendencia.variacao_pct > 0 ? "+" : ""}${nf(i.tendencia.variacao_pct, 1)}% desde ${dateBR(i.tendencia.desde)}` : ""}</small>${i.contexto ? `<small>${esc(i.contexto)}</small>` : ""}</span>
        <span class="r">${i.valor != null ? nf(i.valor, 1) : esc(i.valor_texto)} ${esc(i.unidade)}<br>${chip(i.situacao, FLAG[i.situacao])}</span></div>`).join("") || `<p class="empty">Nenhum exame registrado.</p>`}</div>
      <h2>Adicionar resultado</h2><div class="card"><form class="f two" id="lab"><label class="full">Exame<input name="analito" required maxlength="80" placeholder="ex.: Vitamina D (25-OH)"></label>
        <label>Data da coleta<input name="data" type="date" required value="${todayISO()}"></label><label>Valor<input name="valor" required inputmode="decimal"></label>
        <label>Unidade<input name="unidade" maxlength="20" placeholder="ng/mL"></label><label>Laboratório<input name="laboratorio" maxlength="60"></label>
        <label>Referência mínima<input name="ref_min" inputmode="decimal"></label><label>Referência máxima<input name="ref_max" inputmode="decimal"></label>
        <button class="primary full" type="submit">Salvar</button></form><p class="small muted">Copie valor, unidade e faixa de referência exatamente como aparecem no laudo.</p></div>
      <h2>Guardar laudo original</h2><div class="card"><form class="f" id="lab-file"><label>PDF ou imagem (fica só no seu servidor)<input type="file" name="arquivo" accept=".pdf,.png,.jpg,.jpeg,.heic" required></label><button class="secondary" type="submit">Guardar arquivo</button></form>
        <p class="small muted">A leitura automática de laudos não está implementada; os valores entram pelo formulário.</p></div>`;
    onSubmit("#lab", async (d) => { await post("/api/exames", d); toast("Resultado salvo"); render(); });
    $("#lab-file").addEventListener("submit", async (e) => { e.preventDefault(); const f = $("#lab-file [type=file]").files[0]; if (!f) return;
      try { const r = await api("/api/exames/arquivo", { method: "POST", raw: true, body: f, headers: { "X-Arquivo": encodeURIComponent(f.name), "Content-Type": "application/octet-stream" } }); toast("Arquivo guardado: " + r.arquivo); } catch (err) { toast(err.message); } });
  }

  async function vEvolucao() {
    const [g, cmp, ap] = await Promise.all([api("/api/objetivos"), api(`/api/compare?days=${state.cmp}`), api("/api/aprendizado")]);
    $("#subtitle").textContent = "Objetivos, períodos e aprendizado";
    const expHtml = (e) => `<div class="row"><span>${esc(e.name)}<small>${esc(e.condition_a)} × ${esc(e.condition_b)} · desfecho: ${esc(ap.desfechos[e.outcome])} · ${e.dias_registrados}/${e.dias} dias registrados · ${e.status}</small>
      ${e.analise ? `<small><strong>${esc(e.analise.texto)}</strong> ${esc(e.analise.limitacoes)}</small>` : ""}</span>${e.status === "ativo" ? `<button class="danger" data-end="${e.id}">encerrar</button>` : ""}</div>`;
    view.innerHTML = `<h2>Objetivos</h2><div class="card">${g.objetivos.map((o) => goalRow(o) + `<button class="danger" data-delgoal="${o.id}">remover</button>`).join("") || `<p class="empty">Nenhum objetivo cadastrado.</p>`}
        <details><summary>Cadastrar objetivo</summary><div class="inner"><form class="f two" id="goal"><label class="full">Indicador<select name="metrica">${Object.entries(g.metricas).map(([k, v]) => `<option value="${k}">${esc(v[0])}</option>`).join("")}</select></label>
          <label>Valor-alvo<input name="alvo" type="number" step="0.1" required inputmode="decimal"></label><label>Prazo<input name="prazo" type="date" required></label><button class="primary full" type="submit">Salvar objetivo</button></form></div></details></div>
      <h2>Comparação de períodos</h2><div class="filters">${[[7, "Semana"], [30, "30 dias"], [90, "90 dias"], [180, "180 dias"], [365, "Ano"]].map(([d, l]) => `<button data-cmp="${d}" class="${d === state.cmp ? "on" : ""}">${l}</button>`).join("")}</div>
      <p class="small muted">${dateBR(cmp.atual[0])}–${dateBR(cmp.atual[1])} vs. ${dateBR(cmp.anterior[0])}–${dateBR(cmp.anterior[1])} (médias)</p>
      <div class="card"><div class="tbl"><table><thead><tr><th>Indicador</th><th class="num">Atual</th><th class="num">Anterior</th><th class="num">Var.</th></tr></thead><tbody>${cmp.linhas.map((l) => `<tr><td>${esc(l.rotulo)}</td><td class="num">${fmtVal(l.metrica, l.atual.media)}</td><td class="num">${fmtVal(l.metrica, l.anterior.media)}</td>
        <td class="num ${l.leitura === "favoravel" ? "fav-t" : l.leitura === "desfavoravel" ? "desf-t" : ""}">${l.variacao_pct == null ? "—" : (l.variacao_pct > 0 ? "+" : "") + nf(l.variacao_pct) + "%"}</td></tr>`).join("")}</tbody></table></div></div>
      <h2>Padrões observados em você</h2><div class="card">${ap.padroes.map((p) => `<div class="row"><span>${esc(p.titulo)}<small>${esc(p.texto)}</small></span></div>`).join("")}
        <p class="small muted">Comparações observacionais dos últimos 90 dias; exigem ao menos 6 dias em cada grupo, usam limiar corrigido para 4 comparações e não provam causa.</p></div>
      <h2>Experimentos individuais</h2><div class="card">${ap.experimentos.map(expHtml).join("") || `<p class="empty">Nenhum experimento ainda.</p>`}
        <details><summary>Iniciar experimento</summary><div class="inner"><form class="f" id="exp"><label>O que testar<select name="fator">${Object.entries(ap.fatores).map(([k, v]) => `<option value="${k}">${esc(v[0])}: ${esc(v[1])} × ${esc(v[2])}</option>`).join("")}</select></label>
          <label>O que observar<select name="desfecho">${Object.entries(ap.desfechos).map(([k, v]) => `<option value="${k}">${esc(v)}</option>`).join("")}</select></label>
          <label>Duração (dias)<input name="dias" type="number" min="20" max="56" value="28"></label><button class="primary" type="submit">Começar amanhã</button></form>
          <p class="small muted">Só mudanças de rotina de baixo risco. O sistema sorteia a ordem das condições em blocos de 2 dias; você marca diariamente se seguiu. Um experimento por vez.</p></div></details></div>`;
    $$("[data-cmp]").forEach((b) => (b.onclick = () => { state.cmp = +b.dataset.cmp; render(); }));
    $$("[data-delgoal]").forEach((b) => (b.onclick = async () => { await api(`/api/objetivos/${b.dataset.delgoal}`, { method: "DELETE" }); render(); }));
    $$("[data-end]").forEach((b) => (b.onclick = async () => { await post(`/api/experimentos/${b.dataset.end}/encerrar`); render(); }));
    onSubmit("#goal", async (d) => { await post("/api/objetivos", d); toast("Objetivo salvo"); render(); });
    onSubmit("#exp", async (d) => { await post("/api/experimentos", d); toast("Experimento criado"); render(); });
  }

  async function vRecomendacoes() {
    const [h, ap, fb] = await Promise.all([api("/api/home"), api("/api/aprendizado"), api("/api/feedback")]);
    $("#subtitle").textContent = `Plano de ${dateBR(h.dia)}`;
    const fbHtml = `<h2>Seu relato e a pulseira</h2><div class="card">
      ${fb.cruzamento.pares.map((x) => `<p class="small">${esc(x.texto)}</p>`).join("")}
      <p class="small muted">${esc(fb.cruzamento.nota)}</p></div>
      <h2>As recomendações ajudaram?</h2><div class="card">
      ${fb.recomendacoes.disponivel ? fb.recomendacoes.desfechos.map((x) => `<p class="small">${esc(x.texto)}</p>`).join("") + `<p class="small muted">${esc(fb.recomendacoes.nota)}</p>` : `<p class="small">${esc(fb.recomendacoes.texto)}</p>`}</div>`;
    const ro = ap.resultado_recomendacoes;
    view.innerHTML = h.itens.map(recCard).join("") + `<h2>Histórico de decisões e resultados</h2>
      <div class="card"><p class="small">${esc(ro.texto)}</p>${ap.decisoes.slice(0, 25).map((d) => `<div class="row"><span>${esc(d.title)}<small>${dateBR(d.date)} · ${esc(d.area)}${d.confidence ? " · confiança " + esc(d.confidence) : ""}</small></span>
        <span class="r">${d.area === "treino" ? (d.followed == null ? `<button class="link" data-dec="${d.id}" data-ok="1">segui</button> <button class="link" data-dec="${d.id}" data-ok="0">não segui</button>` : (d.followed ? "seguida" : "não seguida")) : esc(d.status)}</span></div>`).join("") || `<p class="empty">Sem decisões registradas.</p>`}
        <p class="small muted">Marcar se você seguiu cada recomendação permite ao sistema avaliar se as próprias sugestões estão ajudando.</p></div>` + fbHtml;
    $$("[data-dec]").forEach((b) => (b.onclick = async () => { await post(`/api/decisoes/${b.dataset.dec}`, { seguiu: b.dataset.ok === "1" }); render(); }));
  }

  const KIND = { diario: "Diário", noturno: "Noturno", semanal: "Semanal", mensal: "Mensal" };
  async function vRelatorios() {
    $("#subtitle").textContent = "Gerados automaticamente";
    const list = await api("/api/reports" + (state.kind ? `?kind=${state.kind}` : ""));
    view.innerHTML = `<div class="filters">${[["", "Todos"], ...Object.entries(KIND)].map(([k, l]) => `<button data-kind="${k}" class="${k === state.kind ? "on" : ""}">${l}</button>`).join("")}</div>
      <div id="rl">${list.map((r) => `<button class="report-item" data-rid="${r.id}"><strong>${esc(r.title)}</strong><small>${esc(KIND[r.kind])} · ${esc(r.summary || "")}</small></button>`).join("") || `<p class="empty">Nenhum relatório ainda.</p>`}</div>
      <article id="rv" class="card report" hidden></article>`;
    $$("[data-kind]").forEach((b) => (b.onclick = () => { state.kind = b.dataset.kind; render(); }));
    $$("[data-rid]").forEach((b) => (b.onclick = async () => { const r = await api(`/api/reports/${b.dataset.rid}`);
      $("#rv").innerHTML = `<button class="secondary" id="rb">← Voltar à lista</button>` + r.html; /* HTML gerado e escapado pelo servidor */
      $("#rv").hidden = false; $("#rl").hidden = true; window.scrollTo(0, 0); $("#rb").onclick = render; }));
  }

  async function vConfig() {
    const [p, s, st, kbi, tri, bk, evs] = await Promise.all([api("/api/perfil"), api("/api/sistema"), api("/api/status"), api("/api/kb"),
      api("/api/seguranca/triagem"), api("/api/backup/status"), api("/api/evidencias/resumo")]);
    $("#subtitle").textContent = "Perfil, notificações e sistema";
    const v = p.perfil, opt = (o, cur) => Object.entries(o).map(([k, l]) => `<option value="${k}" ${cur === k ? "selected" : ""}>${esc(l)}</option>`).join("");
    const lst = (k) => v[k] == null ? "" : v[k].length ? esc(v[k].join(", ")) : "nenhuma";
    const LIMLBL = { ombro: "Ombro", joelho: "Joelho", lombar: "Lombar", punho: "Punho ou mão", quadril: "Quadril ou virilha" };
    const lim = Array.isArray(v.limitacoes) ? v.limitacoes : null;
    const triRows = tri.perguntas.map((q) => `<div class="yn" role="radiogroup" aria-label="${esc(q.texto)}"><p>${esc(q.texto)}</p>
      <label class="opt"><input type="radio" name="${esc(q.chave)}" value="sim" required ${q.resposta === true ? "checked" : ""}><span>Sim</span></label>
      <label class="opt"><input type="radio" name="${esc(q.chave)}" value="nao" required ${q.resposta === false ? "checked" : ""}><span>Não</span></label></div>`).join("");
    const fmtH = (h) => h == null ? "—" : h < 48 ? `${nf(h, 1)} h` : `${nf(h / 24, 1)} dias`;
    const ext = bk.externo, loc = bk.local;
    const key = s.chave, missing = [...new Set(Object.values(p.faltam).flat())];
    view.innerHTML = `${missing.length ? `<div class="notice">Faltam para liberar todos os módulos: ${esc(missing.join(", "))}.</div>` : ""}
      <h2>Perfil</h2><div class="card"><form class="f two" id="profile">
        <label>Sexo biológico<select name="sexo"><option value=""></option>${opt({ masculino: "Masculino", feminino: "Feminino" }, v.sexo)}</select></label>
        <label>Nascimento<input name="nascimento" type="date" value="${esc(v.nascimento || "")}"></label>
        <label>Altura (cm)<input name="altura_cm" type="number" min="120" max="230" value="${v.altura_cm ?? ""}" inputmode="numeric"></label>
        <label>FC máxima medida (opcional)<input name="fc_max_medida" type="number" min="120" max="230" value="${v.fc_max_medida ?? ""}" inputmode="numeric"></label>
        <label class="full">Objetivo principal<select name="objetivo"><option value=""></option>${opt(p.objetivos, v.objetivo)}</select></label>
        <label class="full">Experiência de treino<select name="experiencia"><option value=""></option>${opt(p.experiencias, v.experiencia)}</select></label>
        <label>Dias de treino/semana<input name="dias_treino" type="number" min="1" max="7" value="${v.dias_treino ?? ""}" inputmode="numeric"></label>
        <label>Minutos por sessão<input name="minutos_sessao" type="number" min="20" max="150" value="${v.minutos_sessao ?? ""}" inputmode="numeric"></label>
        <label class="full">Equipamento<select name="equipamento"><option value=""></option>${opt(p.equipamentos, v.equipamento)}</select></label>
        <label>Refeições por dia<input name="refeicoes_dia" type="number" min="2" max="8" value="${v.refeicoes_dia ?? ""}" inputmode="numeric"></label>
        <label>Cafeína habitual (mg/dia)<input name="cafeina_habitual_mg" type="number" min="0" max="1500" value="${v.cafeina_habitual_mg ?? ""}" inputmode="numeric"></label>
        <fieldset class="full tri"><legend>Lesões ou limitações físicas</legend>
          ${tri.limitacoes_opcoes.map((k) => `<label class="opt"><input type="checkbox" data-lim="${esc(k)}" ${lim && lim.includes(k) ? "checked" : ""}><span>${esc(LIMLBL[k] || k)}</span></label>`).join("")}
          <label class="opt"><input type="checkbox" id="lim-none" ${lim && lim.length === 0 ? "checked" : ""}><span>Nenhuma limitação</span></label>
          <p class="small muted">Sem marcar nada, a informação fica como não respondida. Outras situações (ex.: pós-operatório) entram na triagem abaixo.</p></fieldset>
        <label class="full">Condições de saúde diagnosticadas (ou "nenhuma")<input name="condicoes_saude" value="${lst("condicoes_saude")}"></label>
        <label class="full">Medicamentos em uso (ou "nenhum")<input name="medicamentos" value="${lst("medicamentos")}"></label>
        <label class="full">Restrições alimentares (ou "nenhuma")<input name="restricoes_alimentares" value="${lst("restricoes_alimentares")}"></label>
        <label class="full">Liberação médica para exercício intenso<select name="liberacao_medica">${opt({ nao: "Não / não sei", sim: "Sim" }, v.liberacao_medica ? "sim" : "nao")}</select></label>
        <fieldset class="full tri"><legend>Triagem de saúde (obrigatória)</legend>
          ${tri.faltam.some((k) => tri.perguntas.some((q) => q.chave === k)) ? `<p class="notice">Responda Sim ou Não a todas as perguntas. Pergunta sem resposta não conta como "Não": o treino, as metas e os suplementos personalizados continuam suspensos.</p>` : ""}
          ${triRows}</fieldset>
        <button class="primary full" type="submit">Salvar perfil</button></form>
        <p class="small muted">Esses dados ficam só no seu servidor e alimentam as estimativas e os limites de segurança.</p></div>
      <h2>Notificações no iPhone</h2><div class="card"><p class="small">Requer o app adicionado à Tela de Início (iOS 16.4 ou mais recente) e acesso por HTTPS. As mensagens são genéricas, sem dados de saúde.</p>
        <div class="hstack"><button class="primary" id="push-on">Ativar neste aparelho</button><button class="secondary" id="push-test">Enviar teste</button></div>
        <p class="small muted">Aparelhos inscritos: ${s.push_inscritos}. Canais ativos no servidor: ${esc(st.notificacoes.join(", ") || "nenhum")}.</p></div>
      <h2>Backup externo</h2><div class="card">
        <div class="row"><span>Envio externo</span><span class="r">${ext.configurado ? (ext.alerta ? chip("erro", "atenção") : chip("ok", "ativo")) : chip("media", "não configurado")}</span></div>
        <div class="row"><span>Último envio bem-sucedido</span><span class="r">${ext.ultimo_envio_ok ? dtBR(ext.ultimo_envio_ok) : "nunca"}</span></div>
        <div class="row"><span>Tempo desde o último envio</span><span class="r">${fmtH(ext.idade_horas)}</span></div>
        <div class="row"><span>Falhas seguidas</span><span class="r">${ext.falhas_consecutivas}</span></div>
        ${ext.atrasado ? `<p class="notice">Envio atrasado: o último backup externo tem mais de 36 horas ou nunca foi enviado.</p>` : ""}
        ${ext.pendente ? `<p class="notice">O backup local mais recente ainda não foi enviado.</p>` : ""}
        ${ext.ultimo_erro ? `<p class="notice">Último erro${ext.ultimo_erro.quando ? " (" + dtBR(ext.ultimo_erro.quando) + ")" : ""}: ${esc(ext.ultimo_erro.mensagem)}</p>` : ""}
        <div class="row"><span>Último backup local</span><span class="r">${loc.existe ? esc(loc.criado_utc ? dtBR(loc.criado_utc) : loc.arquivo) : "nenhum"}</span></div>
        ${loc.existe ? `<p class="small muted">Formato ${esc(loc.formato)} · ${nf(loc.tamanho_bytes / 1024)} KB${loc.linhas_daily_metrics != null ? ` · ${loc.linhas_daily_metrics} dias de métricas` : ""}.</p>` : ""}
        ${loc.erro ? `<p class="notice">${esc(loc.erro)}</p>` : ""}
        ${loc.existe ? `<a class="secondary tap" id="bk-dl" href="/api/backup/baixar" download>Baixar backup cifrado</a>` : ""}
        <p class="small muted">Guarde uma cópia no app Arquivos/iCloud uma vez por semana. ${ext.chave === "da_casa" ? "Ela só abre com a chave de recuperação da casa, que fica com quem administra o servidor (essa pessoa consegue abrir os backups de todas as contas). Se preferir uma chave só sua, peça a quem administra para gerar uma para a sua conta." : "Ela só abre com a sua chave de recuperação."}</p></div>
      <h2>Senha</h2><div class="card"><form class="f" id="pw-form"><label>Senha atual<input name="atual" type="password" autocomplete="current-password" required></label>
        <label>Nova senha (mínimo de 10 caracteres)<input name="nova" type="password" autocomplete="new-password" minlength="10" required></label>
        <button class="secondary" type="submit">Trocar senha</button></form>
        <p class="small muted">Trocar a senha encerra as sessões abertas em outros aparelhos.</p></div>
      ${META.pessoa ? `<h2>Conta</h2><div class="card"><div class="row"><span>Você entrou como</span><span class="r"><strong>${esc(META.pessoa)}</strong></span></div>
        <p class="small muted">Cada pessoa da casa tem banco, senha, pulseira e backups separados. Quem administra o servidor tem acesso técnico aos arquivos de todos.</p></div>` : ""}
      <h2>Fonte de dados e sistema</h2><div class="card">
        <div class="row"><span>Pulseira</span><span class="r">${esc(s.dispositivo_nome)} · API oficial</span></div>
        ${s.whoop ? `<div class="row"><span>Conexão com o WHOOP</span><span class="r">${s.whoop.conectado && !s.whoop.reconectar ? chip("ok", "conectado") : chip("media", s.whoop.reconectar ? "reconectar" : "não conectado")}</span></div>
          ${!s.whoop.credenciais_do_app ? `<p class="notice">Falta gravar no servidor o Client ID e o Client Secret do seu app do WHOOP (veja o roteiro de implantação).</p>`
            : s.whoop.pendencia ? `<p class="notice">${esc(s.whoop.pendencia)}</p>`
            : `<div class="hstack"><button class="${s.whoop.conectado && !s.whoop.reconectar ? "secondary" : "primary"}" id="whoop-on">${s.whoop.conectado ? "Reconectar WHOOP" : "Conectar WHOOP"}</button>${s.whoop.conectado ? `<button class="secondary" id="whoop-off">Desconectar</button>` : ""}</div>
              <p class="small muted">Você será levado ao site do WHOOP para autorizar a leitura de recuperação, sono, esforço e treinos. Nome, e-mail e senha não são pedidos nem guardados aqui.</p>`}` : ""}
        <div class="row"><span>Validação com dados reais</span><span class="r">${s.dados_reais_validados ? "validada em " + dtBR(s.dados_reais_validados) : chip("media", "ainda não validada")}</span></div>
        ${s.dispositivo === "garmin" ? `<div class="row"><span>Chave pessoal</span><span class="r">${key.configurada ? `expira em ${key.dias} dia(s)` : "data de expiração não informada"}</span></div>` : ""}
        <div class="row"><span>Qualidade dos dados (14 dias)</span><span class="r">${s.qualidade.pontuacao}/100 · ${esc(s.qualidade.nivel)}</span></div>
        <div class="row"><span>Tarefas com falha (7 dias)</span><span class="r">${s.falhas_7d}</span></div>
        <div class="row"><span>IA generativa</span><span class="r">${esc({ regras: "desligada (regras e estatística)", local: "modelo local", nuvem: "nuvem" }[s.ia_modo] || s.ia_modo)}</span></div>
        <div class="row"><span>Base científica</span><span class="r">${evs.total} referências</span></div>
        <div class="row wrap"><span>Verificação das referências<small>${esc(evs.aviso)}</small></span><span class="r">${evs.por_classe.verificada} verificadas · ${evs.por_classe.parcialmente_verificada} parciais · ${evs.por_classe.nao_verificada} não verificadas · ${evs.por_classe.inadequada} inadequadas</span></div>
        <p class="small muted">A API do ${esc(s.dispositivo_nome)} não entrega: ${esc(s.nao_disponiveis_na_api_oficial.join("; "))}.${s.qualidade.nao_fornecidos.length ? " Não fornecidos nos últimos 90 dias: " + esc(s.qualidade.nao_fornecidos.join(", ")) + "." : ""}</p>
        <details><summary>Histórico de execuções</summary><div class="inner">${s.execucoes.map((e) => `<div class="row"><span>${esc(e.job)}<small>${dtBR(e.started_at)}${e.status !== "ok" ? " · " + esc(e.detail || "") : ""}</small></span><span class="r">${chip(e.status === "ok" ? "ok" : "erro", e.status)}</span></div>`).join("") || "Sem execuções registradas."}</div></details>
        <details><summary>Indicadores fornecidos pelo dispositivo (30 dias)</summary><div class="inner">${Object.values(st.disponibilidade).map((r) => `<div class="row"><span>${esc(r.rotulo)}</span><span class="r">${esc(r.status)} · ${r.dias_com_dado}/${r.dias}</span></div>`).join("")}</div></details></div>
      <button id="btn-logout" class="secondary">Sair</button><p class="small muted">${esc(META.aviso)}</p>`;
    const limBoxes = $$("#profile [data-lim]"), limNone = $("#lim-none");
    limBoxes.forEach((c) => c.addEventListener("change", () => { if (c.checked) limNone.checked = false; }));
    limNone.addEventListener("change", () => { if (limNone.checked) limBoxes.forEach((c) => { c.checked = false; }); });
    onSubmit("#profile", async (d) => { d.liberacao_medica = d.liberacao_medica === "sim";
      tri.perguntas.forEach((q) => { d[q.chave] = d[q.chave] === "sim" ? true : d[q.chave] === "nao" ? false : null; });
      const chosen = limBoxes.filter((c) => c.checked).map((c) => c.dataset.lim);
      d.limitacoes = chosen.length ? chosen : limNone.checked ? [] : null;   // vazio sem "nenhuma" = não informado
      // em branco = não informado (o módulo continua pedindo); "nenhum(a)" = lista vazia declarada
      ["condicoes_saude", "medicamentos", "restricoes_alimentares"].forEach((k) => { const t = d[k].trim();
        d[k] = t === "" ? null : /^nenhum/i.test(t) ? [] : t.split(",").map((x) => x.trim()).filter(Boolean); });
      Object.keys(d).forEach((k) => { if (d[k] === "") d[k] = null; });
      await post("/api/perfil", d); toast("Perfil salvo"); render(); });
    $("#btn-logout").onclick = async () => { await post("/api/logout"); location.href = "/login"; };
    onSubmit("#pw-form", async (d, f) => { await post("/api/conta/senha", d); f.reset(); toast("Senha trocada"); });
    const won = $("#whoop-on"), woff = $("#whoop-off");
    if (won) won.onclick = async () => { try { const r = await post("/api/whoop/conectar"); location.href = r.url; } catch (e) { toast(e.message); } };
    if (woff) woff.onclick = async () => { try { await post("/api/whoop/desconectar"); toast("WHOOP desconectado"); render(); } catch (e) { toast(e.message); } };
    $("#push-test").onclick = async () => { try { await post("/api/push/teste"); toast("Teste enviado"); } catch (e) { toast(e.message); } };
    $("#push-on").onclick = async () => {
      try {
        if (!("serviceWorker" in navigator) || !("PushManager" in window)) throw new Error("Este navegador não oferece push. No iPhone, adicione o app à Tela de Início e abra por lá.");
        if ((await Notification.requestPermission()) !== "granted") throw new Error("Permissão negada nas configurações do aparelho.");
        const reg = await navigator.serviceWorker.ready, k = (await api("/api/push/chave")).publica;
        const raw = atob(k.replace(/-/g, "+").replace(/_/g, "/") + "=".repeat((4 - k.length % 4) % 4));
        const sub = await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: Uint8Array.from(raw, (c) => c.charCodeAt(0)) });
        await post("/api/push/inscrever", sub.toJSON()); toast("Notificações ativadas"); render();
      } catch (e) { toast(e.message); }
    };
  }

  async function vCoach() {
    const c = await api("/api/coach"), h = c.hoje;
    const send = async (texto) => { try { await post("/api/coach/mensagem", { texto }); render(); } catch (e) { toast(e.message); } };
    if (!h.ativo) {
      $("#subtitle").textContent = "Plano de 12 semanas";
      view.innerHTML = `<div class="card"><h3 class="sec">Seu coach para o plano híbrido</h3>
        <p>Força, corrida, natação e bike em 12 semanas, começando pela semana de testes. Toda manhã você recebe o treino do dia; à noite, eu pergunto se treinou; a carga e o volume se ajustam pelo que você relatar e pelos sinais da pulseira.</p>
        <p class="small muted">Funciona por regras fixas, sem inteligência artificial: nenhum dado sai desta máquina. Não substitui avaliação médica. O início é sempre numa segunda-feira.</p>
        <button class="primary full" id="coach-on">Ativar o plano</button></div>`;
      $("#coach-on").onclick = async () => { try { await post("/api/coach/ativar", {}); toast("Plano ativado"); render(); } catch (e) { toast(e.message); } };
      return;
    }
    $("#subtitle").textContent = h.semana ? `Semana ${h.semana} de 12${h.rotulo ? " · " + h.rotulo : ""} · versão ${c.versoes[h.versao_semana || h.versao]}` : `Começa em ${dateBR(h.inicio)}`;
    const WORD = { forca_inferior: "inferior", forca_superior: "superior", forca_corpo: "corpo", natacao: "natação", sabado: "natação bike", corrida: "corrida", corrida_longa: "corrida" };
    const ses = (s) => `<div class="ex"><h4>${esc(s.titulo)} ${s.status === "feito" ? '<span class="pill good">feito</span>' : s.status === "perdido" ? '<span class="pill warn">não feito</span>' : ""}</h4>
      <p class="small">cerca de <b>${s.min} min</b> · ${esc(s.resumo)}</p>
      ${s.linhas.length ? `<ul class="small">${s.linhas.map((l) => `<li>${esc(l)}</li>`).join("")}</ul>` : ""}${s.nota ? `<p class="notice">${esc(s.nota)}</p>` : ""}
      ${s.status ? "" : `<div class="coach-act"><button class="primary" data-key="${esc(s.chave)}" data-st="feito">Feito</button><button class="secondary" data-key="${esc(s.chave)}" data-st="perdido">Não deu</button></div>`}</div>`;
    const sg = (h.sinais && h.sinais.sinais) || [];
    const wk = c.semana.map((o) => `<div class="row"><span>${o.status === "feito" ? "✓" : o.status === "perdido" ? "✗" : "·"} ${esc(o.dia_nome)}<small>${esc(o.titulo)} · ${o.min} min</small></span></div>`).join("");
    const quiet = h.estado === "parar" || h.estado === "bloqueado";
    view.innerHTML = `
      ${h.estado === "parar" ? `<div class="card alert urgent" role="alert"><h3>Não treine hoje</h3><p>${esc(h.texto)}</p></div>` : ""}
      ${h.estado === "bloqueado" ? blockCard("Plano suspenso", h.texto, []) : ""}
      ${quiet ? "" : `<section class="card today"><h3 class="big-title">${h.estado === "treino" ? "Treino de hoje" : h.estado === "descanso" ? "Descanso" : h.estado === "antes" ? "Falta pouco" : "Hoje"}</h3>
        ${h.estado === "treino" ? h.sessoes.map(ses).join("") : `<p class="lead">${esc(h.texto || "")}</p>`}
        ${sg.length ? `<p class="notice">${sg.map((x) => `<b>${esc(x.sinal)}</b>: ${esc(x.texto)}`).join(" · ")}. Hoje sem aumento de carga.</p>` : ""}</section>`}
      ${wk ? `<details class="sheet"><summary>Esta semana · ${c.semana.filter((o) => o.status === "feito").length} de ${c.semana.length} feitas</summary><div class="inner">${wk}</div></details>` : ""}
      <h2>Conversa</h2>
      <div class="card chat" id="chat">${c.mensagens.length ? c.mensagens.map((m) => `<div class="msg ${m.role === "voce" ? "me" : ""}"><p>${esc(m.text)}</p><small>${dateBR(m.date)}</small></div>`).join("") : `<p class="empty">Escreva "ajuda" para ver o que eu entendo.</p>`}</div>
      <div class="chips">${["treino", "amanhã", "semana", "sem dor", "ajuda"].map((q) => `<button data-q="${q}">${q}</button>`).join("")}</div>
      <form class="f coach-form" id="coach-form"><label>Mensagem<input name="texto" maxlength="600" required autocomplete="off" placeholder="feito · não deu · dor 3 joelho · corri 8 min"></label>
        <button class="primary" type="submit">Enviar</button></form>
      <details class="sheet"><summary>Versão do plano e pausa</summary><div class="inner"><p class="small muted">A troca vale a partir da próxima semana.</p>
        <div class="chips">${Object.entries(c.versoes).map(([k, v]) => `<button data-q="versão ${k}" class="${h.versao === k ? "on" : ""}">${esc(v)}</button>`).join("")}</div>
        <button class="link" id="coach-off">Pausar o plano</button></div></details>
      <p class="small muted">Dor no peito, desmaio, palpitação anormal ou falta de ar desproporcional: pare e procure urgência. O coach segue regras fixas e não substitui avaliação médica.</p>`;
    wireNav();
    const box = $("#chat"); box.scrollTop = box.scrollHeight;
    $$("[data-q]", view).forEach((b) => (b.onclick = () => send(b.dataset.q)));
    $$("[data-st]", view).forEach((b) => (b.onclick = () => send(`${b.dataset.st === "feito" ? "feito" : "não deu"} ${WORD[b.dataset.key]}`)));
    onSubmit("#coach-form", async (d) => { await post("/api/coach/mensagem", d); render(); });
    $("#coach-off").onclick = async () => { await post("/api/coach/pausar"); toast("Plano pausado"); render(); };
  }

  async function vNotas() {
    $("#subtitle").textContent = "Seu diário";
    const n = await api("/api/notas");
    view.innerHTML = `<div class="card"><form class="f" id="note-form"><label>Nova anotação<textarea name="texto" rows="2" maxlength="2000" required placeholder="Como foi o dia, o que sentiu, o que mudou…"></textarea></label>
        <button class="primary" type="submit">Guardar</button></form>
        <p class="small muted">${n.telegram ? "Você também pode mandar texto ou foto para o seu bot no Telegram. /comi registra refeição e /peso registra o peso." : "Para anotar pelo Telegram (texto ou foto), ligue o Telegram no servidor (configurar-telegram)."}</p></div>
      ${n.notas.length ? `<div class="card">${n.notas.map((x) => `<div class="meal"><div class="t"><small>${dateBR(x.date)}${x.time ? " · " + esc(x.time) : ""}${x.source === "telegram" ? " · Telegram" : ""}</small>
          ${x.text ? `<b style="font-weight:500;white-space:pre-wrap">${esc(x.text)}</b>` : ""}${x.tem_foto ? `<img class="note-img" loading="lazy" alt="Foto da anotação" src="/api/notas/${Number(x.id)}/foto">` : ""}</div>
          <div class="k"><button class="danger" data-delnote="${Number(x.id)}">apagar</button></div></div>`).join("")}</div>` : `<p class="empty">Nenhuma anotação ainda.</p>`}`;
    onSubmit("#note-form", async (d) => { await post("/api/notas", d); toast("Anotado"); render(); });
    $$("[data-delnote]").forEach((b) => (b.onclick = async () => { await api(`/api/notas/${b.dataset.delnote}`, { method: "DELETE" }); render(); }));
  }

  async function vGarmin() {
    $("#subtitle").textContent = `Compare com o ${META.app}`;
    const g = await api(`/api/garmin/conferencia${state.gday ? "?dia=" + encodeURIComponent(state.gday) : ""}`);
    state.gday = g.dia;
    const SIT = { confere: ["ok", "Igual"], diverge: ["erro", "Diferente"] };
    view.innerHTML = `<div class="notice">Abra o ${esc(META.app)}, na data abaixo, e compare cada valor. ${esc(g.onde_ver_no_app)}</div>
      <div class="card"><label class="select">Dia<input id="g-day" type="date" value="${esc(g.dia)}" max="${todayISO()}"></label>
      ${g.itens.map((i) => `<div class="row conf"><span>${esc(i.rotulo)}<small>${i.valor == null ? "sem valor no sistema" : "no sistema: " + esc(i.valor)}</small>
        ${SIT[i.situacao] ? chip(...SIT[i.situacao]) : ""}</span>
        <span class="r hstack"><button class="secondary tap" data-k="${esc(i.chave)}" data-ok="1" aria-label="${esc(i.rotulo)}: igual ao app">Igual</button>
        <button class="secondary tap" data-k="${esc(i.chave)}" data-ok="0" aria-label="${esc(i.rotulo)}: diferente do app">Diferente</button></span></div>`).join("")}
      <p class="small muted">${esc(g.nota)}</p></div>`;
    $("#g-day").onchange = (e) => { if (e.target.value) { state.gday = e.target.value; render(); } };
    $$("[data-k]", view).forEach((b) => (b.onclick = async () => { b.disabled = true;
      try { await post("/api/garmin/conferencia", { chave: b.dataset.k, ok: b.dataset.ok === "1", dia: g.dia }); toast("Conferência registrada"); render(); }
      catch (e) { toast("Não foi possível registrar: " + e.message); b.disabled = false; } }));
  }

  const VIEWS = { hoje: vHoje, saude: vSaude, treino: vTreino, nutricao: vNutricao, mais: vMais, metabolismo: vMetabolismo, composicao: vComposicao,
    suplementos: vSuplementos, garmin: vGarmin, notas: vNotas, exames: vExames, evolucao: vEvolucao, recomendacoes: vRecomendacoes, coach: vCoach, relatorios: vRelatorios, config: vConfig };

  $("#btn-sync").onclick = async () => {
    const b = $("#btn-sync"); b.classList.add("spin");
    try { const r = await post("/api/sync"); toast(r.mensagem); render(); setTimeout(() => { b.classList.remove("spin"); memo.clear(); render(); }, 25000); }
    catch (e) { b.classList.remove("spin"); toast("Falha: " + e.message); }
  };
  (async () => {
    META = await api("/api/meta");
    Object.values(AREAS).forEach((A) => { A.keys = A.keys.filter((k) => !(META.nao_fornece || []).includes(k)); });
    $("#demo-banner").hidden = !META.demo;
    await render();
    if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js").catch(() => {});
  })().catch((e) => { view.innerHTML = `<div class="card">Erro ao carregar: ${esc(e.message)}</div>`; });
})();
