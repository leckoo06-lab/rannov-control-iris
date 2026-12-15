/* RANNOV CONTROL — painel (frontend v5)
 * Usa somente dados reais do servidor (/api/status, /api/processos, /api/audio,
 * /api/atalhos, /api/energia, /api/logs, /api/config/*, e na v5 /api/abertos*,
 * /api/jogos*, /api/jogar*, /api/sistema, /api/sessoes, /api/senha).
 * Os gráficos usam apenas leituras recebidas nesta sessão do navegador.
 * Toda requisição que altera algo envia o cabeçalho X-Rannov: 1. */
"use strict";

let refreshMs = 2000;             // muda em Configurações > Tela
let refreshTimer = null;
const REQUEST_TIMEOUT = 5000;
const HISTORY_SIZE = 60;
const CPU_USAGE_LIMITS = { atencao: 80, critico: 95 }; // referência fixa (o servidor não define limite de uso de CPU)

let latestLimits = null;
let refreshing = false;
let formDirty = false;
const samples = {};

const $ = (sel) => document.querySelector(sel);
const $$ = (sel) => document.querySelectorAll(sel);

const STATE_LABEL = {
  normal: "● NORMAL",
  warning: "▲ ATENÇÃO",
  critical: "■ CRÍTICO",
  unavailable: "○ INDISPONÍVEL",
  info: "◆ SEM LIMITE",
};
const LEVEL_TO_STATE = { atencao: "warning", critico: "critical", indisponivel: "unavailable", normal: "normal" };

/* ---------- utilidades ---------- */
function state(v, w, c, inv = false) {
  if (v === null || v === undefined || Number.isNaN(v)) return "unavailable";
  if (inv) return v <= c ? "critical" : v <= w ? "warning" : "normal";
  return v >= c ? "critical" : v >= w ? "warning" : "normal";
}

function escapeHtml(text) {
  return String(text).replace(/[&<>"']/g, (ch) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[ch]));
}

function num(v, digits = 0) {
  return Number(v).toLocaleString("pt-BR", { minimumFractionDigits: digits, maximumFractionDigits: digits });
}

const isNum = (v) => typeof v === "number" && Number.isFinite(v);
/* Percentuais truncados (79,6 → 79) para o número exibido nunca "passar" do limite antes do estado. */
const pctText = (v) => num(Math.floor(v), 0) + "%";
/* Temperaturas: inteiro quando inteiro, senão 1 casa (como o servidor envia). */
const tempText = (v) => num(v, Number.isInteger(v) ? 0 : 1) + " °C";

function reason(s, w, c, unit, inv = false) {
  if (s !== "critical" && s !== "warning") return "";
  const limit = s === "critical" ? c : w;
  const kind = s === "critical" ? "limite crítico" : "limite de atenção";
  return `${inv ? "≤" : "≥"} ${limit}${unit} · ${kind}`;
}

/* Escreve o valor separando número e unidade (unidade menor). */
function setValue(el, v) {
  const text = String(v);
  const match = text.match(/^(-?[\d.,]+)\s*(.*)$/);
  el.textContent = "";
  if (!match) { el.textContent = text; el.classList.add("is-text"); return; }
  el.classList.remove("is-text");
  el.append(document.createTextNode(match[1]));
  if (match[2]) {
    const unit = document.createElement("span");
    unit.className = "unit";
    unit.textContent = match[2];
    el.append(unit);
  }
}

/* ---------- campos e cartões ---------- */
function field(n, v, note, s = "normal", extra = {}) {
  $$(`[data-field="${n}"]`).forEach((e) => setValue(e, v));
  $$(`[data-field="${n}-note"]`).forEach((e) => { e.textContent = note; });
  $$(`[data-card="${n}"]`).forEach((e) => { e.dataset.state = s; });
  $$(`[data-state-tag="${n}"]`).forEach((e) => {
    e.textContent = STATE_LABEL[s];
    if (extra.why) {
      const why = document.createElement("span");
      why.className = "why";
      why.textContent = " " + extra.why.split(" · ")[0];
      e.append(why);
    }
    e.title = extra.why || "";
  });
  $$(`[data-gauge="${n}"]`).forEach((g) => {
    const pct = isNum(extra.pct) ? Math.max(0, Math.min(100, extra.pct)) : 0;
    g.style.setProperty("--fill", pct + "%");
    g.style.setProperty("--warn", isNum(extra.warn) ? Math.min(100, extra.warn) + "%" : "-10%");
    g.style.setProperty("--crit", isNum(extra.crit) ? Math.min(100, extra.crit) + "%" : "-10%");
  });
  push(n, isNum(extra.pct) ? extra.pct : null);
}

/* ---------- histórico da sessão (buffer circular) ---------- */
function push(key, value) {
  const list = samples[key] || (samples[key] = []);
  list.push(value);
  if (list.length > HISTORY_SIZE) list.shift();
}

function segments(values, h, max) {
  // até o buffer encher, as leituras existentes ocupam a largura toda
  const span = Math.max(values.length, 2) - 1;
  const step = 100 / span;
  const segs = [];
  let cur = null;
  values.forEach((v, i) => {
    if (!isNum(v)) { cur = null; return; }
    if (!cur) { cur = []; segs.push(cur); }
    const x = i * step;
    const y = h - Math.max(0, Math.min(1, v / max)) * (h - 3) - 1.5;
    cur.push([x.toFixed(2), y.toFixed(2)]);
  });
  return segs;
}

let gradientSeq = 0;
/* Desenha linhas + área com degradê. color = variável CSS (ex.: "--spark"). */
function drawSpark(svg, series, max) {
  if (!svg.dataset.gid) svg.dataset.gid = "g" + (++gradientSeq);
  const h = svg.viewBox.baseVal.height || 30;
  let defs = "", body = "";
  series.forEach(({ values, color, cls }, idx) => {
    const id = `${svg.dataset.gid}-${idx}`;
    defs += `<linearGradient id="${id}" x1="0" y1="0" x2="0" y2="1"><stop offset="0" style="stop-color:var(${color});stop-opacity:.55"/><stop offset="1" style="stop-color:var(${color});stop-opacity:0"/></linearGradient>`;
    segments(values, h, max).forEach((pts) => {
      if (pts.length < 2) return;
      const line = "M" + pts.map((p) => p.join(" ")).join("L");
      body += `<path class="area" fill="url(#${id})" d="${line}L${pts[pts.length - 1][0]} ${h}L${pts[0][0]} ${h}Z"/>`;
      body += `<path class="line ${cls || ""}" style="stroke:var(${color})" d="${line}" vector-effect="non-scaling-stroke"/>`;
    });
  });
  svg.innerHTML = `<defs>${defs}</defs>${body}`;
}

function drawCharts() {
  $$("[data-spark]").forEach((svg) => {
    if (svg.closest("[hidden]")) return;
    const key = svg.dataset.spark;
    if (key === "net") {
      const down = samples["net-down"] || [], up = samples["net-up"] || [];
      const max = Math.max(1, ...down.filter(isNum), ...up.filter(isNum)) * 1.15;
      drawSpark(svg, [{ values: down, color: "--net-down", cls: "down" }, { values: up, color: "--net-up", cls: "up" }], max);
    } else if (key === "ping") {
      const v = samples.ping || [];
      drawSpark(svg, [{ values: v, color: "--spark" }], Math.max(20, ...v.filter(isNum)) * 1.2);
    } else {
      drawSpark(svg, [{ values: samples[key] || [], color: "--spark" }], 100);
    }
  });
}

/* ---------- discos ---------- */
function disks(items) {
  const list = $("#disk-list");
  const l = latestLimits || {};
  items = Array.isArray(items) ? items : [];
  $("#storage-summary").textContent = items.length ? (items.length === 1 ? "1 unidade" : `${items.length} unidades`) : "Indisponível";
  if (!items.length) { list.innerHTML = '<p class="empty">Nenhum disco acessível</p>'; return; }
  list.innerHTML = items.map((d) => {
    const s = state(d.livre_percentual, l.disco_livre_atencao, l.disco_livre_critico, true);
    const used = isNum(d.percentual_usado) ? Math.max(0, Math.min(100, d.percentual_usado)) : 0;
    const limit = s === "critical" ? l.disco_livre_critico : s === "warning" ? l.disco_livre_atencao : null;
    const icon = STATE_LABEL[s].split(" ")[0];
    const tag = limit !== null
      ? `${icon} ${num(Math.ceil(d.livre_percentual), 0)}% livre · lim. ${num(limit, 0)}%`
      : `${icon} ${isNum(d.percentual_usado) ? num(d.percentual_usado, 0) + "%" : "—"}`;
    return `<div class="disk" data-state="${s}" title="${isNum(d.livre_percentual) ? num(d.livre_percentual, 1) + "% livre" : ""}">
      <b>${escapeHtml(d.unidade)}</b>
      <span>${isNum(d.livre_gb) ? num(d.livre_gb, 0) : "—"} GB livres de ${isNum(d.total_gb) ? num(d.total_gb, 0) : "—"} GB</span>
      <em>${tag}</em>
      <div class="disk-bar"><i style="width:${used}%"></i></div>
    </div>`;
  }).join("");
}

/* ---------- rede ---------- */
function network(n) {
  n = n || {};
  const summary = $("#network-summary");
  if (!n.disponivel) {
    summary.innerHTML = '<span class="net-off">○ Indisponível</span>';
    $("#network-detail").textContent = "Nenhuma interface de rede ativa";
    push("net-down", null); push("net-up", null);
    return;
  }
  const fmt = (v) => (isNum(v) ? num(v, v < 10 ? 2 : 1) : "…");
  summary.innerHTML =
    `<span class="net down"><em>↓</em>${fmt(n.download_mbps)}<small>Mb/s</small></span>` +
    `<span class="net up"><em>↑</em>${fmt(n.upload_mbps)}<small>Mb/s</small></span>`;
  const names = Array.isArray(n.interfaces_ativas) ? n.interfaces_ativas.join(", ") : "";
  $("#network-detail").textContent = (names || "Interface ativa") + (isNum(n.download_mbps) ? "" : " · medindo…");
  push("net-down", isNum(n.download_mbps) ? n.download_mbps : null);
  push("net-up", isNum(n.upload_mbps) ? n.upload_mbps : null);
}

/* ---------- alertas ---------- */
function alertUnit(a) {
  const code = String(a.codigo || "");
  if (code.includes("temperatura")) return " °C";
  if (code.startsWith("disco_")) return "% livre";
  return "%";
}

function alerts(items) {
  if (!Array.isArray(items)) {
    $("#alerts-summary").textContent = "Indisponível";
    $("#alerts-list").innerHTML = '<li data-state="unavailable"><b>○</b><span>Lista de alertas indisponível</span></li>';
    return;
  }
  const real = items.filter((a) => a.nivel === "atencao" || a.nivel === "critico");
  $("#alerts-summary").textContent = real.length
    ? (real.length === 1 ? "1 alerta ativo" : `${real.length} alertas ativos`)
    : "Sem alertas ativos";
  const order = { critico: 0, atencao: 1, indisponivel: 2 };
  const sorted = [...items].sort((a, b) => (order[a.nivel] ?? 3) - (order[b.nivel] ?? 3));
  $("#alerts-list").innerHTML = sorted.length
    ? sorted.map((a) => {
        const s = LEVEL_TO_STATE[a.nivel] || "unavailable";
        const value = a.valor === null || a.valor === undefined ? "Indisponível" : num(a.valor, 1).replace(/,0$/, "") + alertUnit(a);
        return `<li data-state="${s}"><b>${STATE_LABEL[s].split(" ")[0]}</b><span>${escapeHtml(a.titulo)}</span><em>${escapeHtml(value)}</em></li>`;
      }).join("")
    : '<li data-state="normal" class="all-clear"><b>●</b><span>Monitoramento dentro dos limites</span></li>';
}

/* ---------- formulário de limites ---------- */
function form(l, force = false) {
  if (!l) return;
  latestLimits = l;
  if (formDirty && !force) return; // não sobrescreve enquanto o usuário edita
  $$("#alerts-form input").forEach((i) => { if (l[i.name] !== undefined) i.value = l[i.name]; });
  updateScales();
  const s = $("#alerts-form-status");
  if (!s.dataset.state) { s.textContent = "Limites carregados"; s.dataset.state = "ok"; }
}

/* Prévia visual dos limites digitados (sem enviar nada ao servidor). */
function updateScales() {
  $$("[data-scale]").forEach((sc) => {
    const key = sc.dataset.scale;
    const w = $(`#alerts-form input[name="${key}_atencao"]`);
    const c = $(`#alerts-form input[name="${key}_critico"]`);
    const max = Number(w.max) || 100;
    const pos = (inp) => {
      const v = Number(inp.value);
      return inp.value === "" || !Number.isFinite(v) ? null : Math.max(0, Math.min(100, (v / max) * 100));
    };
    const pw = pos(w), pc = pos(c);
    sc.classList.toggle("is-empty", pw === null || pc === null);
    sc.style.setProperty("--w", (pw ?? 0) + "%");
    sc.style.setProperty("--c", (pc ?? 0) + "%");
  });
}

/* ---------- renderização ---------- */
function formatUptime(sec) {
  if (!isNum(sec)) return "--";
  const d = Math.floor(sec / 86400), h = Math.floor((sec % 86400) / 3600), m = Math.floor((sec % 3600) / 60);
  return d ? `${d}d ${h}h ${m}min` : h ? `${h}h ${m}min` : `${m}min`;
}

function render(d) {
  const l = d.limites || latestLimits || {};
  const cpuT = isNum(d.cpu_temperatura_valor) ? d.cpu_temperatura_valor : null;
  const gpu = d.gpu || {};
  const gpuOk = gpu.disponivel === true;
  const gpuT = gpuOk && isNum(gpu.temperatura) ? gpu.temperatura : null;
  latestLimits = l;

  // CPU (referência fixa 80/95%)
  const cpuS = state(isNum(d.cpu) ? d.cpu : null, CPU_USAGE_LIMITS.atencao, CPU_USAGE_LIMITS.critico);
  field("cpu-usage", isNum(d.cpu) ? pctText(d.cpu) : "Indisponível", "Ref. fixa 80 / 95%", cpuS,
    { pct: isNum(d.cpu) ? d.cpu : null, warn: 80, crit: 95, why: reason(cpuS, 80, 95, "%") });

  // Temperatura CPU
  const cpuTS = state(cpuT, l.cpu_temp_atencao, l.cpu_temp_critico);
  field("cpu-temperature", cpuT === null ? "Indisponível" : tempText(cpuT),
    cpuT === null ? "Sensor indisponível" : `Limite: ${l.cpu_temp_atencao} / ${l.cpu_temp_critico} °C`, cpuTS,
    { pct: cpuT, warn: l.cpu_temp_atencao, crit: l.cpu_temp_critico, why: reason(cpuTS, l.cpu_temp_atencao, l.cpu_temp_critico, " °C") });

  // RAM
  const ramS = state(isNum(d.ram) ? d.ram : null, l.ram_atencao, l.ram_critico);
  field("ram", isNum(d.ram) ? pctText(d.ram) : "Indisponível",
    isNum(d.ram_usada_gb) ? `${num(d.ram_usada_gb, 1)} de ${num(d.ram_total_gb, 1)} GB` : "Leitura indisponível", ramS,
    { pct: isNum(d.ram) ? d.ram : null, warn: l.ram_atencao, crit: l.ram_critico, why: reason(ramS, l.ram_atencao, l.ram_critico, "%") });

  // GPU
  if (gpuOk) {
    const util = isNum(gpu.utilizacao) ? gpu.utilizacao : null;
    field("gpu-usage", util === null ? "Indisponível" : pctText(util), "Uso atual", util === null ? "unavailable" : "info", { pct: util });

    const gpuTS = state(gpuT, l.gpu_temp_atencao, l.gpu_temp_critico);
    field("gpu-temperature", gpuT === null ? "Indisponível" : tempText(gpuT),
      gpuT === null ? "Sensor indisponível" : `Limite: ${l.gpu_temp_atencao} / ${l.gpu_temp_critico} °C`, gpuTS,
      { pct: gpuT, warn: l.gpu_temp_atencao, crit: l.gpu_temp_critico, why: reason(gpuTS, l.gpu_temp_atencao, l.gpu_temp_critico, " °C") });

    if (isNum(gpu.memoria_usada) && isNum(gpu.memoria_total) && gpu.memoria_total > 0) {
      const pct = (gpu.memoria_usada / gpu.memoria_total) * 100;
      const vS = state(pct, l.vram_atencao, l.vram_critico);
      field("vram", num(gpu.memoria_usada / 1024, 1) + " GB", `de ${num(gpu.memoria_total / 1024, 1)} GB · ${pctText(pct)}`, vS,
        { pct, warn: l.vram_atencao, crit: l.vram_critico, why: reason(vS, l.vram_atencao, l.vram_critico, "%") });
    } else {
      field("vram", "Indisponível", "Memória de vídeo sem leitura", "unavailable");
    }
  } else {
    ["gpu-usage", "gpu-temperature", "vram"].forEach((n) => field(n, "Indisponível", "Sem leitura da GPU", "unavailable"));
  }

  disks(d.discos);
  network(d.rede);
  alerts(d.alertas);
  perf(d);
  ping(d.ping);
  gameExtras(d);
  drawCharts();

  const list = Array.isArray(d.alertas) ? d.alertas : [];
  const crit = list.some((a) => a.nivel === "critico");
  const warn = list.some((a) => a.nivel === "atencao");
  const partial = cpuT === null || gpuT === null || list.some((a) => a.nivel === "indisponivel");
  const o = $("#overall-status");
  o.textContent = crit ? "■ CRÍTICO" : warn ? "▲ ATENÇÃO" : partial ? "◐ PARCIAL" : "● ESTÁVEL";
  o.dataset.state = crit ? "critical" : warn ? "warning" : partial ? "unavailable" : "normal";
  const detail = crit ? "Há alertas críticos" : warn ? "Há alertas de atenção"
    : partial ? "Um ou mais sensores estão indisponíveis" : "Sensores principais respondendo";
  $("#monitoring-detail").textContent = detail;
  if (Date.now() > gameFlashUntil) $("#game-status").textContent = detail;
  $("#game-status").dataset.state = o.dataset.state;
  $("#computer-name").textContent = d.computador || "Computador";
  $("#connection-host").textContent = d.computador || "--";
  $("#uptime-label").textContent = "Servidor · " + formatUptime(d.uptime_segundos);
  fps(d.fps);
  form(l);
}

/* ---------- conexão ---------- */
function setConnection(ok, label) {
  document.body.classList.toggle("is-offline", !ok);
  $(".connection").dataset.state = ok ? "online" : "offline";
  $("#connection-label").textContent = label || (ok ? "Conectado" : "Sem conexão");
}

async function refresh() {
  if (refreshing) return;
  refreshing = true;
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), REQUEST_TIMEOUT);
  try {
    const r = await fetch("/api/status", { cache: "no-store", credentials: "same-origin", signal: ctrl.signal });
    if (r.status === 401) { location.assign("/login?motivo=sessao"); return; }
    if (!r.ok) throw new Error("HTTP " + r.status);
    const data = await r.json();
    try {
      render(data);
      const voltou = offlineCount > 0;
      offlineCount = 0;
      setConnection(true);
      if (voltou) reconnected();
      viewTick();
    } catch (err) {
      console.error("Resposta de /api/status em formato inesperado", err);
      setConnection(false, "Dados inválidos");
    }
  } catch (err) {
    offlineCount++;
    setConnection(false, offlineCount > 1 ? `Reconectando… (${offlineCount})` : "Sem conexão");
  } finally {
    clearTimeout(timer);
    refreshing = false;
  }
}

/* v6: o servidor voltou (ex.: PC reiniciou o Rannov) -> recarrega a tela atual. */
let offlineCount = 0;
function reconnected() {
  const v = document.body.dataset.currentView;
  shortcutsAt = 0;
  viewOpened(v);
  toast("✓ Conexão com o PC restabelecida", "ok");
}

async function loadLimits() {
  try {
    const r = await fetch("/api/config/alertas", { cache: "no-store", credentials: "same-origin" });
    if (r.status === 401) { location.assign("/login?motivo=sessao"); return; }
    if (r.ok) form((await r.json()).limites, true);
  } catch (err) { /* o /api/status também traz os limites */ }
}

/* ---------- navegação entre telas ---------- */
function showView(name) {
  $$("[data-view]").forEach((v) => {
    const active = v.dataset.view === name;
    v.hidden = !active;
    v.classList.toggle("is-active", active);
  });
  $$(".primary-nav [data-view-target]").forEach((b) => {
    const active = b.dataset.viewTarget === name;
    b.classList.toggle("is-active", active);
    if (active) b.setAttribute("aria-current", "page"); else b.removeAttribute("aria-current");
  });
  document.body.dataset.currentView = name;
  window.scrollTo(0, 0);
  drawCharts();
  viewOpened(name);
}

$$("[data-view-target]").forEach((b) => b.addEventListener("click", () => showView(b.dataset.viewTarget)));

/* ---------- envio dos limites ---------- */
const alertsForm = $("#alerts-form");
alertsForm.addEventListener("input", () => {
  formDirty = true;
  updateScales();
  const s = $("#alerts-form-status");
  s.textContent = "Alterações não salvas"; s.dataset.state = "pending";
});

alertsForm.addEventListener("submit", async (e) => {
  e.preventDefault();
  const s = $("#alerts-form-status");
  const entries = [...new FormData(e.currentTarget)];
  if (entries.some(([, v]) => String(v).trim() === "" || Number.isNaN(Number(v)))) {
    s.textContent = "Preencha todos os campos com números"; s.dataset.state = "error"; return;
  }
  const l = Object.fromEntries(entries.map(([k, v]) => [k, Number(v)]));
  s.textContent = "Salvando…"; s.dataset.state = "pending";
  try {
    const r = await fetch("/api/config/alertas", {
      method: "PUT", credentials: "same-origin",
      headers: { "Content-Type": "application/json", "X-Rannov": "1" },
      body: JSON.stringify(l),
    });
    if (r.status === 401) { location.assign("/login?motivo=sessao"); return; }
    let d = {};
    try { d = await r.json(); } catch (err) { /* resposta sem JSON */ }
    if (!r.ok) throw new Error(d.erro || `Falha ao salvar (HTTP ${r.status})`);
    if (!d.limites) throw new Error("Resposta inesperada do servidor");
    formDirty = false;
    form(d.limites, true);
    s.textContent = "✓ Limites salvos"; s.dataset.state = "ok";
    refresh();
  } catch (x) {
    s.textContent = "✕ " + (x.name === "TypeError" ? "Sem conexão com o servidor" : x.message);
    s.dataset.state = "error";
  }
});

/* =====================================================================
   v4 — chamadas à API, Desempenho extra, Controle, Áudio, Registro
   ===================================================================== */
class ApiError extends Error {
  constructor(message, status) { super(message); this.status = status; }
}

async function api(path, { method = "GET", body, timeout = REQUEST_TIMEOUT } = {}) {
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), timeout);
  const opts = { method, cache: "no-store", credentials: "same-origin", signal: ctrl.signal, headers: {} };
  if (method !== "GET") opts.headers["X-Rannov"] = "1";
  if (body !== undefined) { opts.headers["Content-Type"] = "application/json"; opts.body = JSON.stringify(body); }
  let r;
  try {
    r = await fetch(path, opts);
  } catch (err) {
    throw new ApiError(err && err.name === "AbortError" ? "Tempo esgotado: o PC demorou para responder" : "Sem conexão com o servidor (o PC está ligado e no mesmo Wi-Fi?)", 0);
  } finally {
    clearTimeout(timer);
  }
  if (r.status === 401) { location.assign("/login?motivo=sessao"); throw new ApiError("Sessão encerrada", 401); }
  let data = null;
  try { data = await r.json(); } catch (err) { /* sem JSON */ }
  if (!r.ok) throw new ApiError((data && data.erro) || `Falha (HTTP ${r.status})`, r.status);
  return data || {};
}

/* Linha de status com ícone + texto (some sozinha depois de alguns segundos). */
const sayTimers = {};
function say(sel, text, st = "ok", ms = 5000) {
  const el = $(sel);
  if (!el) return;
  const icon = { ok: "✓", error: "✕", pending: "…", warning: "▲" }[st] || "";
  el.textContent = `${icon} ${text}`;
  el.dataset.state = st;
  clearTimeout(sayTimers[sel]);
  if (ms) sayTimers[sel] = setTimeout(() => { el.textContent = ""; delete el.dataset.state; }, ms);
}

function kv(sel, value) {
  const el = $(sel);
  el.textContent = value === null || value === undefined ? "Indisponível" : value;
  el.classList.toggle("na", value === null || value === undefined);
}

const msText = (v) => (v < 1 ? "<1" : num(v, v < 10 ? 1 : 0)) + " ms";

/* ---------- Desempenho: GPU, CPU e ping ---------- */
function perf(d) {
  const g = d.gpu || {};
  const gp = $("#gpu-panel");
  if (g.disponivel === true) {
    gp.dataset.state = "info";
    const gn = $("#gpu-name");
    gn.textContent = g.nome ? g.nome.replace(/^NVIDIA\s+(GeForce\s+)?/i, "") : "GPU NVIDIA";
    gn.title = g.nome || "";
    kv("#gpu-clock", isNum(g.clock_mhz) ? num(g.clock_mhz) + " MHz" : null);
    kv("#gpu-memclock", isNum(g.clock_memoria_mhz) ? num(g.clock_memoria_mhz) + " MHz" : null);
    kv("#gpu-power", isNum(g.potencia_w)
      ? num(g.potencia_w, 0) + (isNum(g.potencia_limite_w) ? `/${num(g.potencia_limite_w, 0)}` : "") + " W" : null);
    $("#gpu-power").title = isNum(g.potencia_limite_w) ? "Consumo atual / limite de potência" : "";
    kv("#gpu-fan", isNum(g.ventoinha_percentual) ? num(g.ventoinha_percentual) + "%" : null);
  } else {
    gp.dataset.state = "unavailable";
    $("#gpu-name").textContent = "○ Indisponível";
    ["#gpu-clock", "#gpu-memclock", "#gpu-power", "#gpu-fan"].forEach((k) => kv(k, null));
  }

  const cp = $("#cpu-panel");
  const f = isNum(d.cpu_freq_mhz) ? d.cpu_freq_mhz : null;
  cp.dataset.state = f === null && !Array.isArray(d.cpu_por_nucleo) ? "unavailable" : "info";
  setValue($("#cpu-freq"), f === null ? "Indisponível" : num(f / 1000, 2) + " GHz");
  $("#cpu-freq-note").textContent = f === null ? "Frequência sem leitura"
    : (isNum(d.cpu_freq_max_mhz) ? `Máx. ${num(d.cpu_freq_max_mhz / 1000, 2)} GHz · ` : "") + "valor informado pelo sistema";
  const fis = d.cpu_nucleos_fisicos, log = d.cpu_nucleos_logicos;
  $("#cpu-cores").textContent = isNum(fis) && isNum(log) ? `${fis}C / ${log}T` : isNum(log) ? `${log} threads` : "--";
  $("#cpu-cores").title = isNum(fis) && isNum(log) ? `${fis} núcleos físicos · ${log} threads` : "";
  const cores = Array.isArray(d.cpu_por_nucleo) ? d.cpu_por_nucleo.filter(isNum) : [];
  const bars = $("#core-bars");
  if (bars.childElementCount !== cores.length) {
    bars.innerHTML = cores.map(() => "<i><b></b></i>").join("") || '<p class="empty">Sem leitura por núcleo</p>';
  }
  cores.forEach((v, i) => {
    const el = bars.children[i];
    const s = state(v, CPU_USAGE_LIMITS.atencao, CPU_USAGE_LIMITS.critico);
    el.dataset.state = s;
    el.style.setProperty("--v", Math.max(2, Math.min(100, v)) + "%");
    el.title = `Núcleo ${i + 1}: ${num(Math.floor(v))}%`;
  });
}

function ping(p) {
  p = p || {};
  const ok = p.ok === true && isNum(p.ms);
  push("ping", ok ? p.ms : null);
  $("#ping-target").textContent = p.alvo ? "→ " + p.alvo : "--";
  setValue($("#ping-value"), ok ? msText(p.ms) : "Indisponível");
  $("#ping-panel").dataset.state = ok ? "info" : "unavailable";
  $("#ping-state").textContent = ok ? "● RESPONDENDO" : p.alvo ? "○ SEM RESPOSTA" : "○ AGUARDANDO";
  $("#ping-state").title = ok ? "Latência medida pelo PC; sem limite de alerta definido" : "O PC não recebeu resposta do endereço de ping";
  $("#game-ping").dataset.state = ok ? "info" : "unavailable";
  $("#game-ping-value").textContent = ok ? msText(p.ms) : "—";
  const det = $("#network-detail");
  if (ok && det.textContent.indexOf("ping") === -1) det.textContent += ` · ping ${msText(p.ms)}`;
}

/* ---------- Processos ---------- */
let procOrder = "cpu";
let procBusy = false;
async function loadProcs() {
  if (procBusy) return;
  procBusy = true;
  const body = $("#proc-table tbody");
  try {
    const d = await api(`/api/processos?ordem=${procOrder}&limite=6`);
    const list = Array.isArray(d.processos) ? d.processos : [];
    body.innerHTML = list.length ? list.map((p) => `<tr>
        <td title="PID ${escapeHtml(p.pid)}">${escapeHtml(p.nome)}</td>
        <td>${isNum(p.cpu) ? num(p.cpu, 1) + "%" : "—"}</td>
        <td>${isNum(p.memoria_mb) ? (p.memoria_mb >= 1024 ? num(p.memoria_mb / 1024, 1) + " GB" : num(p.memoria_mb) + " MB") : "—"}</td></tr>`).join("")
      : '<tr><td colspan="3" class="empty">Medindo processos…</td></tr>';
  } catch (e) {
    body.innerHTML = `<tr><td colspan="3" class="empty">○ ${escapeHtml(e.message)}</td></tr>`;
  } finally {
    procBusy = false;
  }
}

/* ---------- Atalhos e jogos ---------- */
let shortcuts = null;
let shortcutsAt = 0;
async function loadShortcuts(force = false) {
  if (!force && shortcuts && Date.now() - shortcutsAt < 30000) { renderShortcuts(); return; }
  try {
    shortcuts = await api("/api/atalhos");
    shortcutsAt = Date.now();
    stamp("#games-upd");
    renderShortcuts();
  } catch (e) {
    $("#steam-summary").textContent = "✕ " + e.message;
    $("#apps-summary").textContent = "✕ " + e.message;
  }
}

function initials(name) {
  return String(name).replace(/[^\p{L}\p{N} ]/gu, "").split(/\s+/).filter(Boolean).slice(0, 2).map((w) => w[0]).join("").toUpperCase() || "?";
}

const ORIGIN_LABEL = { steam: "STEAM", epic: "EPIC", gog: "GOG", ubisoft: "UBISOFT", manual: "MEUS" };

function gameTile(j, small = false) {
  const img = j.capa
    ? `<img src="/api/atalhos/steam/${encodeURIComponent(j.appid)}/capa" alt="" loading="lazy" decoding="async">`
    : `<span class="ph">${escapeHtml(initials(j.nome))}</span>`;
  const badge = small ? "" : '<em class="origin o-steam">STEAM</em>';
  return `<button type="button" class="tile${small ? " sm" : ""}" data-open="${escapeHtml(j.id)}" data-origin="steam" title="Abrir ${escapeHtml(j.nome)}">${img}${badge}<span class="tile-name">${escapeHtml(j.nome)}</span></button>`;
}

/* Epic, GOG, Ubisoft e jogos adicionados: ícone do executável (se o PC conseguir extrair) ou a inicial. */
function otherTile(j, small = false) {
  const icon = j.icone ? `<img class="gico" src="/api/jogos/${encodeURIComponent(j.id)}/icone" alt="" loading="lazy" decoding="async">` : "";
  const missing = j.existe === false ? " is-missing" : "";
  const badge = small ? "" : `<em class="origin o-${escapeHtml(j.origem)}">${ORIGIN_LABEL[j.origem] || "JOGO"}</em>`;
  const title = j.existe === false ? `${j.nome}: arquivo não encontrado no PC` : `Abrir ${j.nome}`;
  const btn = `<button type="button" class="tile other${small ? " sm" : ""}${missing}" data-open="${escapeHtml(j.id)}" data-origin="${escapeHtml(j.origem)}" title="${escapeHtml(title)}"><span class="ph">${escapeHtml(initials(j.nome))}</span>${icon}${badge}<span class="tile-name">${escapeHtml(j.nome)}</span></button>`;
  if (small || j.origem !== "manual") return btn;
  return `<div class="tile-wrap" data-origin="manual">${btn}<button type="button" class="tile-edit" data-edit-game="${escapeHtml(j.id)}" title="Renomear ou remover ${escapeHtml(j.nome)}" aria-label="Editar ${escapeHtml(j.nome)}"><svg class="ico"><use href="#i-edit"/></svg></button></div>`;
}

function specialTile(e, small = false) {
  return `<button type="button" class="tile special${small ? " sm" : ""}" data-open="${escapeHtml(e.id)}" data-origin="steam" title="${escapeHtml(e.nome)}"><span class="ph"><svg class="ico"><use href="#i-big"/></svg></span><span class="tile-name">${escapeHtml(e.nome)}</span></button>`;
}

let originFilter = "all";
function allGames(d) {
  const steam = d.steam || {};
  const outros = d.jogos || {};
  const st = (Array.isArray(steam.jogos) ? steam.jogos : []).filter((j) => j.instalado).map((j) => Object.assign({ origem: "steam" }, j));
  const det = Array.isArray(outros.detectados) ? outros.detectados : [];
  const man = Array.isArray(outros.manuais) ? outros.manuais : [];
  return { st, det, man, specials: steam.disponivel && Array.isArray(steam.especiais) ? steam.especiais : [] };
}

function renderShortcuts() {
  const d = shortcuts || {};
  const steam = d.steam || {};
  const { st, det, man, specials } = allGames(d);
  const can = d.abrir_suportado === true;
  const gp = $("#games-panel");
  const total = st.length + det.length + man.length;
  const counts = { steam: st.length, epic: 0, gog: 0, ubisoft: 0, manual: man.length };
  det.forEach((j) => { counts[j.origem] = (counts[j.origem] || 0) + 1; });
  const present = Object.keys(counts).filter((k) => counts[k] > 0);
  if (originFilter !== "all" && !present.includes(originFilter)) originFilter = "all";
  const of = $("#origin-filter");
  of.innerHTML = present.length > 1
    ? [["all", "TODOS"]].concat(present.map((k) => [k, ORIGIN_LABEL[k]])).map(([k, l]) =>
      `<button type="button" data-origin-filter="${k}" class="${originFilter === k ? "is-active" : ""}" aria-pressed="${originFilter === k}">${l}${k === "all" ? "" : " " + counts[k]}</button>`).join("")
    : "";
  gp.dataset.state = total || steam.disponivel ? "info" : "unavailable";
  const sum = $("#steam-summary");
  sum.textContent = total ? (total === 1 ? "1 jogo" : `${total} jogos`) : steam.disponivel ? "Nenhum jogo instalado" : "○ Nenhuma loja encontrada";
  sum.title = present.map((k) => `${ORIGIN_LABEL[k]}: ${counts[k]}`).join(" · ");
  const show = (o) => originFilter === "all" || originFilter === o;
  // v6: busca quando a lista é grande; mais recentes primeiro (Steam LastPlayed + aberto pelo painel)
  const search = $("#game-search");
  search.hidden = total <= SEARCH_MIN;
  const q = search.hidden ? "" : normName(search.value);
  const match = (j) => !q || normName(j.nome).includes(q);
  const byRecent = (list) => list.map((j, i) => [j, i]).sort((a, b) => recency(b[0]) - recency(a[0]) || a[1] - b[1]).map((x) => x[0]);
  const addTile = '<button type="button" class="tile add-tile" id="game-add" title="Adicionar um jogo (.exe, .lnk ou .url)"><span class="ph"><svg class="ico"><use href="#i-plus"/></svg></span><span class="tile-name">ADICIONAR JOGO</span></button>';
  let html = addTile;
  if (show("steam") && !q) html += specials.slice(0, 1).map((e) => specialTile(e)).join("");
  const visible = byRecent(st.concat(det, man)).filter((j) => show(j.origem) && match(j));
  html += visible.map((j) => (j.origem === "steam" ? gameTile(j) : otherTile(j))).join("");
  if (q && !visible.length) html += `<p class="empty">Nenhum jogo com “${escapeHtml(search.value.trim())}”.</p>`;
  const nRun = st.concat(det, man).filter((j) => running.has(j.id)).length;
  if (nRun) sum.textContent += ` · ● ${nRun} aberto${nRun > 1 ? "s" : ""}`;
  if (!total) html += `<p class="empty">${steam.disponivel ? "Nenhum jogo instalado encontrado." : "Steam, Epic, GOG e Ubisoft não encontradas."} Use + para adicionar.</p>`;
  $("#game-tiles").innerHTML = html;

  const apps = Array.isArray(d.atalhos) ? d.atalhos : [];
  const warn = Array.isArray(d.avisos) ? d.avisos : [];
  const asum = $("#apps-summary");
  asum.textContent = (apps.length ? `${apps.length} atalho${apps.length > 1 ? "s" : ""}` : "Nenhum atalho")
    + (warn.length ? ` · ▲ ${warn.length} ignorado${warn.length > 1 ? "s" : ""}` : "");
  asum.title = warn.join("\n");
  $("#app-tiles").innerHTML = apps.length
    ? apps.map((a) => `<button type="button" class="app" data-open="${escapeHtml(a.id)}" title="Abrir ${escapeHtml(a.nome)}"><span class="ph">${escapeHtml(initials(a.nome))}</span><span><b>${escapeHtml(a.nome)}</b><small>${escapeHtml(a.grupo || "")}</small></span></button>`).join("")
    : '<p class="empty">Adicione atalhos em config\\atalhos.json no PC.</p>';

  // faixa do Modo Jogar: Steam (mais recentes primeiro), depois as outras lojas e os seus
  const strip = $("#game-strip");
  const stripHtml = specials.slice(0, 1).map((e) => specialTile(e, true)).join("")
    + byRecent(st.concat(det, man)).slice(0, 16).map((j) => (j.origem === "steam" ? gameTile(j, true) : otherTile(j, true))).join("");
  strip.innerHTML = stripHtml || '<p class="empty">○ Nenhum jogo encontrado</p>';

  $$("[data-open]").forEach((b) => {
    b.disabled = !can;
    if (!can) b.title = "Abrir aplicativos só funciona com o servidor no Windows";
  });
  if (!can) say("#control-status", "Abrir aplicativos só funciona com o servidor rodando no Windows", "warning", 0);
  markRunning();
}

/* v6: jogos/atalhos já abertos no PC (bolinha verde) e ordem por uso recente */
const SEARCH_MIN = 10;       // busca aparece com 11+ jogos
const running = new Set();
const recentOpen = {};
let runningAt = 0;
const normName = (t) => String(t || "").normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase().replace(/[^a-z0-9]+/g, "");
function recency(j) {
  const h = (shortcuts && shortcuts.historico) || {};
  return Math.max(Number(h[j.id]) || 0, Number(j.ultimo_jogo) || 0, recentOpen[j.id] || 0);
}
async function loadRunning(force = false) {
  if (!force && Date.now() - runningAt < 4000) return;
  runningAt = Date.now();
  try {
    const d = await api("/api/jogos/rodando");
    const ids = Array.isArray(d.ids) ? d.ids : [];
    const changed = ids.length !== running.size || ids.some((i) => !running.has(i));
    running.clear();
    ids.forEach((i) => running.add(i));
    if (changed && shortcuts) renderShortcuts(); else markRunning();
  } catch (e) { /* mantém o último estado */ }
}
function markRunning() {
  $$("[data-open]").forEach((b) => {
    const on = running.has(b.dataset.open);
    if (b.classList.contains("is-running") === on) return;
    b.classList.toggle("is-running", on);
    const base = (b.title || "").replace(/ · aberto no PC.*$/, "");
    b.title = on ? `${base} · aberto no PC (tocar traz para frente)` : base;
  });
}

const openingAt = {};      // id -> quando o servidor disse "já está abrindo" (2º toque força)
async function openShortcut(btn) {
  const id = btn.dataset.open;
  const name = btn.querySelector(".tile-name, b");
  const label = name ? name.textContent : id;
  const where = btn.closest(".game") ? "#game-status" : "#control-status";
  const tell = (text, st, ms) => { if (where === "#control-status") say(where, text, st, ms); else flashGame((st === "error" ? "✕ " : st === "warning" ? "▲ " : "✓ ") + text); };
  const again = openingAt[id] && Date.now() - openingAt[id] < 10000;
  $$(`[data-open="${CSS.escape(id)}"]`).forEach((b) => { b.disabled = true; b.classList.add("is-busy"); });
  try {
    const r = await api(`/api/atalhos/${encodeURIComponent(id)}/abrir`, { method: "POST", body: again ? { novamente: true } : {}, timeout: 12000 });
    delete openingAt[id];
    if (r.ja_aberto && r.abrindo) {
      openingAt[id] = Date.now();
      tell(`${label} já está abrindo (aguarde ~${r.segundos} s). Toque de novo para abrir mesmo assim.`, "warning", 9000);
    } else if (r.ja_aberto) {
      tell(r.trazido ? `JÁ ABERTO · ${r.nome || label} trazido para frente${r.minimizou ? " (o jogo em tela cheia foi minimizado)" : ""}`
        : `JÁ ABERTO · ${label} já está rodando no PC (não deu para trazer a janela)`, r.trazido ? "ok" : "warning", 7000);
      running.add(id);
      markRunning();
    } else {
      tell(`Abrindo ${r.nome || label} no PC`, "ok");
      recentOpen[id] = Date.now() / 1000;
      setTimeout(loadRunning, 4000);
    }
  } catch (e) {
    tell(e.message, "error", 8000);
    if (e.status === 404) loadShortcuts(true);
  } finally {
    setTimeout(() => $$(`[data-open="${CSS.escape(id)}"]`).forEach((b) => { b.disabled = !(shortcuts && shortcuts.abrir_suportado); b.classList.remove("is-busy"); }), 1500);
  }
}

let gameFlashUntil = 0;
function flashGame(text) {
  const el = $("#game-status");
  el.textContent = text;
  gameFlashUntil = Date.now() + 5000;
}

/* ---------- Energia (segurar para confirmar) ---------- */
const HOLD_MS = 1500;
let power = null;
let powerTick = 0;

async function loadPower() {
  try {
    power = await api("/api/energia/estado");
    renderPower();
  } catch (e) {
    $("#power-summary").textContent = "✕ " + e.message;
  }
}

function renderPower() {
  const e = power || {};
  const enabled = e.habilitada === true && e.suportada === true;
  const pend = e.pendente || null;
  $("#power-panel").dataset.state = enabled ? (pend ? "warning" : "info") : "unavailable";
  $("#power-summary").textContent = enabled ? (pend ? "▲ AGENDADA" : "● ATIVA") : e.suportada === false ? "○ SÓ WINDOWS" : "○ DESATIVADA";
  $("#power-note").textContent = enabled
    ? `Energia: segure ${num(HOLD_MS / 1000, 1)} s. Suspender/reiniciar/desligar esperam ${e.atraso_segundos} s (dá para cancelar).`
    : e.suportada === false ? "Energia: só funciona com o servidor no Windows."
    : "Energia desativada · ative em Configurações > Painel.";
  $$("[data-power]").forEach((b) => { b.disabled = !enabled || !!pend; });
  const en = $("#power-enable");           // v6: atalho direto para ativar
  en.hidden = enabled || e.suportada !== true;
  if (!en.hidden) $("#power-summary").textContent = "○ DESATIVADA";
  const banner = $("#power-pending");
  banner.hidden = !pend;
  if (pend) $("#power-pending-label").textContent = `${pend.nome.toUpperCase()} EM ${Math.ceil(pend.restante_s)} s`;
}

async function runPower(acao) {
  say("#control-status", "Confirmando…", "pending", 0);
  try {
    const n = await api("/api/energia/nonce", { method: "POST", body: { acao } });
    power = await api("/api/energia/executar", { method: "POST", body: { acao, nonce: n.nonce } });
    renderPower();
    say("#control-status", power.pendente ? `${power.pendente.nome} agendado — toque em CANCELAR para desistir` : "Tela do PC bloqueada", power.pendente ? "warning" : "ok", 8000);
  } catch (e) {
    say("#control-status", e.message, "error", 8000);
    loadPower();
  }
}

/* Segurar para confirmar. opts: { ms, onDone, status } — padrão: ações de energia. */
function setupHold(btn, opts) {
  if (!opts || typeof opts !== "object") opts = {};
  const ms = opts.ms || HOLD_MS;
  const status = opts.status || "#control-status";
  const done = opts.onDone || (() => runPower(btn.dataset.power));
  let timer = null, raf = 0, start = 0;
  const stop = () => {
    clearTimeout(timer); timer = null;
    cancelAnimationFrame(raf);
    btn.classList.remove("is-holding");
    btn.style.setProperty("--p", "0");
  };
  const begin = () => {
    if (btn.disabled || timer) return;
    start = performance.now();
    btn.classList.add("is-holding");
    const tick = () => {
      btn.style.setProperty("--p", String(Math.min(1, (performance.now() - start) / ms)));
      if (timer) raf = requestAnimationFrame(tick);
    };
    timer = setTimeout(() => { stop(); done(btn); }, ms);
    raf = requestAnimationFrame(tick);
  };
  const early = () => { if (timer) { stop(); say(status, "Segure até a barra encher para confirmar", "warning", 3000); } };
  btn.addEventListener("pointerdown", (ev) => { ev.preventDefault(); if (btn.setPointerCapture) btn.setPointerCapture(ev.pointerId); begin(); });
  btn.addEventListener("pointerup", early);
  btn.addEventListener("pointercancel", early);
  btn.addEventListener("lostpointercapture", early);
  btn.addEventListener("keydown", (ev) => { if ((ev.key === " " || ev.key === "Enter") && !ev.repeat) { ev.preventDefault(); begin(); } });
  btn.addEventListener("keyup", (ev) => { if (ev.key === " " || ev.key === "Enter") early(); });
  btn.addEventListener("contextmenu", (ev) => ev.preventDefault());
}

async function cancelPower() {
  const b = $("#power-cancel");
  b.disabled = true;
  try {
    power = await api("/api/energia/cancelar", { method: "POST" });
    say("#control-status", "Ação cancelada", "ok");
  } catch (e) {
    say("#control-status", e.message, "error");
  } finally {
    b.disabled = false;
    loadPower();
  }
}

/* ---------- Áudio ---------- */
let audioState = null;
let audioHold = 0;          // até quando não sobrescrever os controles (usuário mexendo)
function throttle(fn, wait = 150) {
  let last = 0, t = null, val;
  return (v, final = false) => {
    val = v;
    const go = () => { last = Date.now(); t = null; fn(val); };
    if (final) { clearTimeout(t); go(); return; }
    const left = wait - (Date.now() - last);
    if (left <= 0) go(); else if (!t) t = setTimeout(go, left);
  };
}

async function loadAudio() {
  if (Date.now() < audioHold) return;
  try {
    audioState = await api("/api/audio");
    renderAudio();
  } catch (e) {
    $("#audio-device").textContent = "✕ " + e.message;
  }
}

function renderAudio() {
  const a = audioState || {};
  const ok = a.disponivel === true;
  const m = $("#audio-master");
  m.dataset.state = ok ? (a.mudo ? "warning" : "info") : "unavailable";
  $("#audio-device").textContent = ok ? (a.dispositivo || "Saída padrão") + (a.simulado ? " · TESTE" : "") : "○ Indisponível";
  setValue($("#audio-volume"), ok && isNum(a.volume) ? a.volume + "%" : "Indisponível");
  $("#audio-state").textContent = !ok ? "○ INDISPONÍVEL" : a.mudo ? "▲ MUDO ATIVO" : "● SOM ATIVO";
  const sl = $("#audio-slider");
  sl.disabled = !ok;
  if (ok && isNum(a.volume)) { sl.value = a.volume; sl.style.setProperty("--fill", a.volume + "%"); }
  const mb = $("#audio-mute");
  mb.disabled = !ok;
  mb.setAttribute("aria-pressed", ok && a.mudo ? "true" : "false");
  mb.querySelector("span").textContent = ok && a.mudo ? "MUDO ATIVO" : "MUDO";
  $$("[data-media]").forEach((b) => { b.disabled = a.midia_disponivel !== true; });

  const mp = $("#mixer-panel");
  const list = $("#mixer-list");
  const ss = ok && Array.isArray(a.sessoes) ? a.sessoes : [];
  mp.dataset.state = ok ? "info" : "unavailable";
  $("#mixer-summary").textContent = ok ? (ss.length === 1 ? "1 aplicativo" : `${ss.length} aplicativos`) : "○ Indisponível";
  if (!ok) {
    list.innerHTML = `<li class="empty">○ ${escapeHtml(a.motivo || "Áudio indisponível")}</li>`;
    return;
  }
  renderAppRules();
  if (!ss.length) { list.innerHTML = '<li class="empty">Nenhum aplicativo tocando som agora.</li>'; list.dataset.key = ""; return; }
  // v13.5 (refeito): embaixo de cada programa, um botão por aparelho conectado. "PADRÃO" = segue o PC.
  const outs = appOutChoices();
  const porApp = a.por_app_disponivel === true;
  const regras = a.regras_saida || {};
  const def = outs.find((o) => o.padrao);
  $("#mixer-default").textContent = def ? def.nome : "saída padrão";
  const key = ss.map((x) => x.pid + ":" + (regras[x.exe] || "")).join(",") + "|" + JSON.stringify(outs) + "|" + porApp;
  if (list.dataset.key !== key && !list.querySelector(".is-busy")) {
    list.dataset.key = key;
    list.innerHTML = ss.map((x) => {
      const r = regras[x.exe] || "";
      const esperando = r && !outs.some((o) => o.id === r);
      const chips = porApp && x.pid !== 0 && x.exe ? `<div class="app-chips" role="radiogroup" aria-label="Onde ${escapeHtml(x.nome)} toca">
          <button type="button" class="app-chip${!r || (def && r === def.id) ? " is-on" : ""}" data-app-out="" aria-checked="${!r}">PADRÃO${def ? " · " + escapeHtml(def.nome) : ""}</button>
          ${outs.filter((o) => !o.padrao).map((o) => `<button type="button" class="app-chip${r === o.id ? " is-on" : ""}" data-app-out="${escapeHtml(o.id)}" aria-checked="${r === o.id}">${escapeHtml(o.nome)}</button>`).join("")}
          ${esperando ? `<span class="app-wait" title="O aparelho escolhido está desligado: enquanto isso o programa toca no padrão">⏸ ${escapeHtml(outLabel(r))} desligado · tocando no padrão</span>` : ""}
        </div>` : "";
      return `<li data-pid="${escapeHtml(x.pid)}" data-exe="${escapeHtml(x.exe || "")}">
        <span class="ph">${escapeHtml(initials(x.nome))}</span>
        <b title="${escapeHtml(x.nome)}">${escapeHtml(x.nome)}</b>
        <input class="range" type="range" min="0" max="100" step="1" aria-label="Volume de ${escapeHtml(x.nome)}">
        <em></em>
        <button type="button" class="toggle sm" data-mute aria-pressed="false" title="Mudo"><svg class="ico"><use href="#i-mute"/></svg></button>
        ${chips}
      </li>`;
    }).join("");
  }
  ss.forEach((x) => {
    const li = list.querySelector(`li[data-pid="${x.pid}"]`);
    if (!li) return;
    const r = li.querySelector("input");
    r.value = x.volume;
    r.style.setProperty("--fill", x.volume + "%");
    li.querySelector("em").textContent = x.mudo ? "MUDO" : x.volume + "%";
    li.querySelector("[data-mute]").setAttribute("aria-pressed", x.mudo ? "true" : "false");
    li.dataset.state = x.mudo ? "warning" : "info";
  });
}

async function audioPost(path, body, okText) {
  try {
    await api(path, { method: "POST", body });
    if (okText) say("#audio-status", okText, "ok", 2500);
  } catch (e) {
    say("#audio-status", e.message, "error", 6000);
    audioHold = 0;
    loadAudio();
  }
}

const sendMaster = throttle((v) => audioPost("/api/audio/volume", { volume: v }));
const sendSession = {};

/* ---------- Registro e painel ---------- */
const ACTION_LABEL = {
  login: "Entrada", sair: "Saída", servidor_iniciado: "Servidor iniciado", abrir: "Abrir atalho", midia: "Tecla de mídia",
  audio_mudo: "Mudo", limites_salvos: "Limites salvos", energia_agendada: "Energia agendada", energia_executada: "Energia executada",
  energia_cancelada: "Energia cancelada", energia_recusada: "Energia recusada", energia_falhou: "Energia falhou",
  programa_fechado: "Programa fechado", programa_recusado: "Fechar recusado", programa_falhou: "Fechar falhou",
  jogo_adicionado: "Jogo adicionado", jogo_renomeado: "Jogo renomeado", jogo_removido: "Jogo removido", seletor_aberto: "Escolher jogo no PC",
  plano_energia: "Plano de energia", prioridade: "Prioridade", modo_jogo: "Modo jogo", painel_alterado: "Opção alterada",
  painel_recusado: "Opção recusada", preferencias_salvas: "Preferências", senha_alterada: "Troca de senha",
  sessoes_encerradas: "Sessões encerradas", log_limpo: "Registro limpo",
};
async function loadLogs() {
  const body = $("#log-table tbody");
  try {
    const d = await api("/api/logs?limite=100");
    const items = Array.isArray(d.itens) ? d.itens : [];
    $("#logs-summary").textContent = items.length ? `${items.length} mais recentes` : "Vazio";
    body.innerHTML = items.length ? items.map((it) => {
      const when = new Date(it.quando);
      const ok = it.resultado === "ok";
      return `<tr data-state="${ok ? "normal" : "warning"}">
        <td>${Number.isNaN(when.getTime()) ? escapeHtml(it.quando) : escapeHtml(when.toLocaleString("pt-BR", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit", second: "2-digit" }))}</td>
        <td>${escapeHtml(ACTION_LABEL[it.acao] || it.acao)}</td>
        <td>${escapeHtml(it.detalhe || "—")}</td>
        <td>${escapeHtml(it.ip || "PC")}</td>
        <td class="res">${ok ? "● ok" : "▲ " + escapeHtml(it.resultado)}</td></tr>`;
    }).join("") : '<tr><td colspan="5" class="empty">Nenhuma ação registrada ainda.</td></tr>';
  } catch (e) {
    body.innerHTML = `<tr><td colspan="5" class="empty">✕ ${escapeHtml(e.message)}</td></tr>`;
  }
}

const SUBTAB_TITLE = { limits: "Limites de alerta", logs: "Registro de ações", panel: "Opções do servidor",
  prefs: "Tela e atualização", security: "Senha e sessões", system: "Informações do sistema" };
const SUBTAB_HINT = {
  limits: "As alterações são validadas e gravadas localmente no servidor. O uso de CPU usa referência fixa de 80% / 95%.",
  logs: "Ações feitas pelo painel. Senhas e códigos de confirmação nunca são gravados.",
  panel: "Cada alteração pede confirmação de uso único e fica no registro. Vale na hora, sem reiniciar.",
  prefs: "Valem para todos os aparelhos conectados a este PC.",
  security: "A senha fica no PC só como hash PBKDF2. Trocar a senha encerra as outras sessões.",
  system: "Leituras do próprio PC. Use o endereço abaixo no celular (mesma rede Wi-Fi).",
};
let currentSubtab = "limits";
function showSubtab(name) {
  if (!SUBTAB_TITLE[name]) name = "limits";
  currentSubtab = name;
  $$("[data-subview]").forEach((v) => { v.hidden = v.dataset.subview !== name; });
  $$("[data-subtab]").forEach((b) => {
    const on = b.dataset.subtab === name;
    b.classList.toggle("is-active", on);
    b.setAttribute("aria-selected", on ? "true" : "false");
  });
  $("#settings-title").textContent = SUBTAB_TITLE[name];
  $("#settings-hint").textContent = SUBTAB_HINT[name];
  if (name === "logs") loadLogs();
  if (name === "panel") loadPanelConfig();
  if (name === "prefs") loadPrefs();
  if (name === "security") loadSessions();
  if (name === "system") loadSystem();
}

/* ---------- ciclo por tela ---------- */
function viewOpened(name) {
  if (name === "performance") loadProcs();
  if (name === "control") { loadShortcuts(); loadPower(); loadRunning(true); if (controlTab === "abertos") loadOpen(); if (controlTab === "fans") loadFans(); }
  if (name === "game") { loadShortcuts(); loadGame(); loadLive(); loadRunning(true); if (gameTab === "free") loadFree(); }
  if (name === "audio") { loadAudio(); loadOutputs(); loadInputs(); loadMap(); }
  if (name === "settings") showSubtab(currentSubtab);
}

let tickCount = 0;
function viewTick() {
  const v = document.body.dataset.currentView;
  tickCount++;
  if (v === "performance") loadProcs();
  if (v === "audio") loadAudio();
  if (v === "control" || v === "game") loadRunning();
  if (v === "game" && gameTab === "live") loadLive();
  if (v === "game" && gameTab !== "free" && tickCount % 2 === 0) loadGame();
  if (v === "game" && Date.now() > gameFlashUntil && gameFlashUntil) gameFlashUntil = 0;
}

function setupV4() {
  $$("[data-proc-order]").forEach((b) => b.addEventListener("click", () => {
    procOrder = b.dataset.procOrder;
    $$("[data-proc-order]").forEach((x) => {
      x.classList.toggle("is-active", x === b);
      x.setAttribute("aria-pressed", x === b ? "true" : "false");
    });
    loadProcs();
  }));

  document.addEventListener("click", (ev) => {
    const b = ev.target.closest("[data-open]");
    if (b && !b.disabled) openShortcut(b);
  });

  $$("[data-power]").forEach((b) => setupHold(b));
  $("#power-cancel").addEventListener("click", cancelPower);

  const sl = $("#audio-slider");
  sl.addEventListener("input", () => {
    audioHold = Date.now() + 1500;
    setValue($("#audio-volume"), sl.value + "%");
    sl.style.setProperty("--fill", sl.value + "%");
    sendMaster(Number(sl.value));
  });
  sl.addEventListener("change", () => { audioHold = Date.now() + 800; sendMaster(Number(sl.value), true); });
  $("#audio-mute").addEventListener("click", () => {
    const on = !(audioState && audioState.mudo);
    audioHold = 0;
    audioPost("/api/audio/mudo", { mudo: on }, on ? "Som do PC silenciado" : "Som do PC reativado").then(loadAudio);
  });
  $$("[data-media]").forEach((b) => b.addEventListener("click", () => {
    audioPost("/api/midia", { acao: b.dataset.media }, `Comando enviado: ${b.title}`);
  }));
  const ml = $("#mixer-list");
  ml.addEventListener("input", (ev) => {
    const r = ev.target.closest("input[type=range]");
    if (!r) return;
    const pid = r.closest("li").dataset.pid;
    audioHold = Date.now() + 1500;
    r.style.setProperty("--fill", r.value + "%");
    r.closest("li").querySelector("em").textContent = r.value + "%";
    (sendSession[pid] || (sendSession[pid] = throttle((v) => audioPost(`/api/audio/sessoes/${encodeURIComponent(pid)}/volume`, { volume: v }))))(Number(r.value));
  });
  ml.addEventListener("change", (ev) => {
    const r = ev.target.closest("input[type=range]");
    if (!r) return;
    const pid = r.closest("li").dataset.pid;
    audioHold = Date.now() + 800;
    if (sendSession[pid]) sendSession[pid](Number(r.value), true);
  });
  ml.addEventListener("click", (ev) => {
    const c = ev.target.closest("[data-app-out]");
    if (c && !c.classList.contains("is-on")) { c.classList.add("is-busy"); setAppOutput(c.closest("li").dataset.exe, c.dataset.appOut, c); }
  });
  $("#app-rules").addEventListener("click", (ev) => {
    const b = ev.target.closest("[data-rule-exe]");
    if (b) setAppOutput(b.dataset.ruleExe, "", b);
  });
  ml.addEventListener("click", (ev) => {
    const b = ev.target.closest("[data-mute]");
    if (!b) return;
    const li = b.closest("li");
    const on = b.getAttribute("aria-pressed") !== "true";
    audioHold = 0;
    audioPost(`/api/audio/sessoes/${encodeURIComponent(li.dataset.pid)}/mudo`, { mudo: on }).then(loadAudio);
  });

  $$("[data-subtab]").forEach((b) => b.addEventListener("click", () => showSubtab(b.dataset.subtab)));
  $("#logs-reload").addEventListener("click", loadLogs);

  // energia: estado a cada 10 s; a cada 1 s enquanto houver ação agendada
  loadPower();
  setInterval(() => {
    powerTick++;
    if ((power && power.pendente) || powerTick % 10 === 0) loadPower();
  }, 1000);
}

/* =====================================================================
   v5 — Abertos, jogos de outras lojas, Modo Jogar dinâmico, Configurações
   ===================================================================== */
const mbText = (mb) => (isNum(mb) ? (mb >= 1024 ? num(mb / 1024, 1) + " GB" : num(mb) + " MB") : "—");
const cpuText = (v) => (isNum(v) ? num(v, v < 10 ? 1 : 0) + "%" : "—");

/* Ícones vindos do PC: se não carregar, some e fica a inicial (CSP não permite onerror inline). */
document.addEventListener("error", (ev) => {
  const t = ev.target;
  if (t && t.tagName === "IMG" && (t.classList.contains("gico") || t.classList.contains("pico"))) t.remove();
}, true);

/* ---------- FPS (MSI Afterburner) ---------- */
function fps(v) {
  if (liveData && Date.now() - liveAt < 6000) return;   // Modo Jogar aberto: o /api/jogar/ao-vivo manda
  if (isNum(v)) {
    field("fps", String(Math.round(v)), "lido do MSI Afterburner", "info");
    $$('[data-state-tag="fps"]').forEach((e) => { e.textContent = "● AO VIVO"; });
  } else {
    field("fps", "Indisponível", "Abra o MSI Afterburner + RivaTuner no PC", "unavailable");
  }
}

/* ---------- Áudio: saída de som padrão ---------- */
let outData = null, outBusy = false, outHoldUntil = 0;
const outSplit = (nome) => {
  const m = String(nome || "").match(/^(.*?)\s*\((.*)\)\s*$/);
  return m && m[1] ? [m[1], m[2]] : [String(nome || "Saída"), ""];
};
const outIcon = (nome) => (/hdmi|display|monitor|\btv\b|tela|dp audio/i.test(nome) ? "i-big" : "i-audio");

async function loadOutputs(force = false) {
  if (outBusy || Date.now() < outHoldUntil) return;
  outBusy = true;
  try {
    outData = await api("/api/audio/saidas" + (force ? "?forcar=1" : ""), { timeout: 10000 });
    stamp("#out-upd");
    renderOutputs();
    if (audioState) renderAudio();
    renderCalls();
  } catch (e) {
    $("#out-list").innerHTML = `<p class="empty">✕ ${escapeHtml(e.message)}</p>`;
  } finally {
    outBusy = false;
  }
}

function renderOutputs() {
  const d = outData || {};
  const panel = $("#audio-out");
  const list = $("#out-list");
  const items = Array.isArray(d.saidas) ? d.saidas : [];
  $("#out-edit-btn").disabled = !d.disponivel || !items.length;
  if (!d.disponivel) {
    panel.dataset.state = "unavailable";
    list.innerHTML = `<p class="empty">○ ${escapeHtml(d.motivo || "Indisponível")}</p>`;
    list.dataset.key = "";
    return;
  }
  panel.dataset.state = "info";
  const key = JSON.stringify(items);
  if (list.dataset.key !== key) {
    list.dataset.key = key;
    list.innerHTML = items.length ? items.map((x) => {
      const [main, sub] = outSplit(x.nome);
      const title = x.apelido || main;
      const small = x.apelido ? main + (sub ? " · " + sub : "") : sub;
      const off = x.estado && x.estado !== "ativo";
      const offTxt = x.estado === "desativado" ? "○ DESATIVADA NO WINDOWS" : "○ DESCONECTADA";
      const offTip = x.estado === "desativado" ? "Desativada no Windows: ative em Configurações > Som > Mais configurações de som" : "O Windows vê esta saída, mas ela está desligada/desconectada. Ligue o aparelho e aguarde alguns segundos.";
      return `<button type="button" role="radio" class="out-btn${x.padrao ? " is-active" : ""}${off ? " is-off" : ""}" data-out-id="${escapeHtml(x.id)}" aria-checked="${x.padrao}" ${off ? "disabled" : ""} title="${escapeHtml(off ? x.nome + " — " + offTip : x.nome)}">
        <svg class="ico"><use href="#${outIcon(x.nome)}"/></svg>
        <span class="out-txt"><b>${escapeHtml(title)}</b><small>${escapeHtml(small || " ")}</small></span>
        <em>${x.padrao ? "● O PC OUVE AQUI" : off ? offTxt : "○ TOCAR P/ OUVIR AQUI"}</em></button>`;
    }).join("") : '<p class="empty">Nenhuma saída de som ativa no PC.</p>';
  }
  const prev = renderOutputs.ids;
  renderOutputs.ids = items.filter((x) => x.estado !== "desconectado" && x.estado !== "desativado").map((x) => x.id);
  if (prev) {
    const novas = items.filter((x) => renderOutputs.ids.includes(x.id) && !prev.includes(x.id));
    if (novas.length) say("#audio-status", `Nova saída de som: ${novas.map((x) => x.apelido || outSplit(x.nome)[0]).join(", ")}`, "ok", 6000);
  }
  const cur = items.find((x) => x.padrao);
  if (cur && cur.apelido) $("#audio-device").textContent = cur.apelido + (d.simulado ? " · TESTE" : "");
  const sel = $("#out-edit-dev");
  if (document.activeElement !== sel) {
    const was = sel.value;
    sel.innerHTML = items.map((x) => `<option value="${escapeHtml(x.id)}">${escapeHtml(outSplit(x.nome)[0])}</option>`).join("");
    if (items.some((x) => x.id === was)) sel.value = was;
  }
}

async function setOutput(btn) {
  if (btn.classList.contains("is-active") || btn.disabled) return;
  const all = $$("#out-list [data-out-id]");
  all.forEach((b) => { b.disabled = true; });
  btn.classList.add("is-busy");
  outHoldUntil = Date.now() + 1500;
  try {
    const r = await api("/api/audio/saida-padrao", { method: "POST", body: { id: btn.dataset.outId }, timeout: 12000 });
    say("#audio-status", `Som agora sai em: ${outSplit(r.nome)[0]}`, "ok");
  } catch (e) {
    say("#audio-status", e.message, "error", 8000);
  }
  outHoldUntil = 0;
  $("#out-list").dataset.key = "";
  await loadOutputs();
  loadAudio();
}

function toggleOutEdit(on) {
  const f = $("#out-edit");
  f.hidden = !on;
  $("#out-list").hidden = on;
  $("#out-edit-btn").classList.toggle("is-active", on);
  $("#out-edit-btn").querySelector("span").textContent = on ? "FECHAR" : "APELIDOS";
  if (on) {
    const cur = (outData && outData.saidas || []).find((x) => x.padrao);
    if (cur) $("#out-edit-dev").value = cur.id;
    fillOutName();
  }
}

function fillOutName() {
  const id = $("#out-edit-dev").value;
  const x = (outData && outData.saidas || []).find((y) => y.id === id);
  $("#out-edit-name").value = x && x.apelido ? x.apelido : "";
}

async function saveOutName(ev) {
  ev.preventDefault();
  const id = $("#out-edit-dev").value;
  const apelido = $("#out-edit-name").value.trim();
  try {
    await api("/api/audio/saidas/apelido", { method: "PUT", body: { id, apelido } });
    say("#audio-status", apelido ? `Apelido salvo: ${apelido}` : "Apelido removido", "ok");
    $("#out-list").dataset.key = "";
    await loadOutputs();
    toggleOutEdit(false);
  } catch (e) {
    say("#audio-status", e.message, "error", 8000);
  }
}

function setupOutputs() {
  $("#out-list").addEventListener("click", (ev) => {
    const b = ev.target.closest("[data-out-id]");
    if (b) setOutput(b);
  });
  $("#out-edit-btn").addEventListener("click", () => toggleOutEdit($("#out-edit").hidden));
  $("#out-edit-dev").addEventListener("change", fillOutName);
  $("#out-edit").addEventListener("submit", saveOutName);
}

/* ---------- v13.5: saída por aplicativo ---------- */
const exeName = (exe) => String(exe || "").replace(/\.exe$/i, "");
function appOutChoices() {
  const items = outData && Array.isArray(outData.saidas) ? outData.saidas : [];
  return items.filter((x) => !x.estado || x.estado === "ativo").map((x) => ({ id: x.id, nome: x.apelido || outSplit(x.nome)[0], padrao: !!x.padrao }));
}
function outLabel(id) {
  const x = (outData && outData.saidas || []).find((y) => y.id === id);
  return x ? (x.apelido || outSplit(x.nome)[0]) : "aparelho desligado";
}
function renderAppRules() {
  const box = $("#app-rules");
  const r = (audioState && audioState.regras_saida) || {};
  const exes = Object.keys(r);
  box.hidden = !exes.length;
  const key = JSON.stringify(r) + "|" + JSON.stringify(appOutChoices());
  if (box.dataset.key === key) return;
  box.dataset.key = key;
  box.innerHTML = exes.length ? `<span class="app-rules-t">EXCEÇÕES SALVAS:</span>` + exes.sort().map((e) =>
    `<span class="app-rule${appOutChoices().some((o) => o.id === r[e]) ? "" : " is-wait"}"><b>${escapeHtml(exeName(e))}</b> → ${escapeHtml(outLabel(r[e]))}<button type="button" class="app-rule-x" data-rule-exe="${escapeHtml(e)}" title="Tirar a regra: ${escapeHtml(exeName(e))} volta a tocar na saída padrão" aria-label="Tirar a regra de ${escapeHtml(exeName(e))}">✕</button></span>`).join("") : "";
}
async function setAppOutput(exe, id, el) {
  if (!exe) return;
  audioHold = Date.now() + 2500;
  if (el) el.disabled = true;
  try {
    const r = await api("/api/audio/app-saida", { method: "PUT", body: { exe, id: id || null }, timeout: 12000 });
    say("#audio-status", id ? `${exeName(exe)} agora toca em: ${r.nome}${r.aplicado_agora ? "" : " (vale quando ele tocar som)"}` : `${exeName(exe)} volta a tocar na saída padrão`, "ok", 6000);
  } catch (e) {
    say("#audio-status", e.message, "error", 8000);
  }
  if (el) { el.disabled = false; el.classList.remove("is-busy"); }
  audioHold = 0;
  $("#mixer-list").dataset.key = "";
  loadAudio();
}

/* v13.5: detecção automática — o Windows avisa que um aparelho entrou/saiu/mudou e o /api/eventos
   (a cada ~1 s) traz audio_versao; quando muda, o que está aberto relê na hora. */
let audioVer = null;
function handleAudioVersion(v) {
  if (typeof v !== "number") return;
  if (audioVer === null) { audioVer = v; return; }
  if (v === audioVer) return;
  audioVer = v;
  const view = document.body.dataset.currentView;
  if (view === "audio") {
    outHoldUntil = 0; inHoldUntil = 0;
    $("#out-list").dataset.key = ""; $("#in-list").dataset.key = "";
    loadOutputs(true); loadInputs(true); loadAudio();
  } else {
    loadInputs(true);                          // mesmo fora da aba: avisa microfone novo
  }
  if (!$("#switch-drawer").hidden) { $("#screens").dataset.key = ""; loadScreens(); }
  if (view === "audio" || !$("#switch-drawer").hidden) setTimeout(loadMap, 2500);   // o vigia anota a troca em até 2 s
}

/* v13.5: tabela "quem está conectado no quê" (ÁUDIO e TELAS) */
let mapData = null, mapBusy = false;
const MAP_EST = { ativo: ["● CONECTADO", "ok"], desconectado: ["○ NADA PLUGADO", "off"], desativado: ["○ DESATIVADO NO WINDOWS", "off"], ausente: ["✕ NÃO ENCONTRADO", "bad"] };
async function loadMap() {
  if (mapBusy) return;
  mapBusy = true;
  try { mapData = await api("/api/audio/mapa", { timeout: 12000 }); renderMap(); }
  catch (e) { $$("[data-conn-map]").forEach((b) => { b.innerHTML = `<p class="empty">✕ ${escapeHtml(e.message)}</p>`; }); }
  finally { mapBusy = false; }
}
function renderMap() {
  const d = mapData || {};
  const key = JSON.stringify([d.aparelhos, d.trocas, d.motivo]);
  const its = d.aparelhos || [];
  const on = its.filter((x) => x.estado === "ativo");
  const sum = d.disponivel ? `${on.filter((x) => x.tipo === "microfone").length} microfone(s) · ${on.filter((x) => x.tipo !== "microfone").length} saída(s) conectados` : "";
  $$(".conn-sum").forEach((e) => { e.textContent = sum; });
  $$("[data-conn-map]").forEach((box) => {
    if (box.dataset.key === key) return;
    box.dataset.key = key;
    if (!d.disponivel) { box.innerHTML = `<p class="empty">○ ${escapeHtml(d.motivo || "Indisponível")}</p>`; return; }
    const rows = its.map((x) => {
      const [main, sub] = outSplit(x.nome);
      const [txt, st] = MAP_EST[x.estado] || [x.estado, "off"];
      const usos = x.usos && x.usos.length ? x.usos.map((u) => `<span class="conn-use${u.como === "regra" || u.como === "escolhido" ? " is-set" : ""}" title="${u.como === "regra" ? "Escolhido por você (fica salvo)" : u.como === "escolhido" ? "Escolhido no Windows" : "Segue o padrão do PC"}">${escapeHtml(u.programa)}</span>`).join("") : '<span class="conn-none">—</span>';
      return `<tr data-st="${st}"><td class="conn-k">${x.tipo === "microfone" ? "🎙 MIC" : "🔊 SAÍDA"}</td>
        <td><b>${escapeHtml(x.apelido || main)}</b><small>${escapeHtml(x.apelido ? x.nome : sub)}</small></td>
        <td class="conn-st">${txt}${x.padrao ? '<em>★ PADRÃO DO PC</em>' : x.estado === "ativo" ? '<em class="conn-free">LIVRE P/ USAR</em>' : ""}</td>
        <td class="conn-uses">${usos}</td></tr>`;
    }).join("");
    const trocas = (d.trocas || []).map((t) => `<li><time>${new Date(t.quando * 1000).toLocaleTimeString("pt-BR", { hour: "2-digit", minute: "2-digit", second: "2-digit" })}</time>${escapeHtml(t.texto)}</li>`).join("");
    box.innerHTML = `<table class="conn-table"><thead><tr><th>TIPO</th><th>APARELHO</th><th>SITUAÇÃO</th><th>QUEM USA</th></tr></thead><tbody>${rows}</tbody></table>
      <div class="conn-log"><b>ÚLTIMAS TROCAS</b>${trocas ? `<ul>${trocas}</ul>` : '<p>Nenhuma troca desde que o servidor ligou. Plugue ou tire um aparelho e ela aparece aqui na hora.</p>'}</div>`;
  });
}

/* ---------- v13.5: microfone (entrada) ---------- */
let inData = null, inBusy = false, inHoldUntil = 0;
async function loadInputs(force = false) {
  if (inBusy || Date.now() < inHoldUntil) return;
  inBusy = true;
  try {
    inData = await api("/api/audio/entradas" + (force ? "?forcar=1" : ""), { timeout: 10000 });
    stamp("#in-upd");
    renderInputs();
    renderCalls();
  } catch (e) {
    $("#in-list").innerHTML = `<p class="empty">✕ ${escapeHtml(e.message)}</p>`;
  } finally {
    inBusy = false;
  }
}
function renderInputs() {
  const d = inData || {};
  const panel = $("#audio-in");
  const list = $("#in-list");
  const items = Array.isArray(d.entradas) ? d.entradas : [];
  if (!d.disponivel) {
    panel.dataset.state = "unavailable";
    list.innerHTML = `<p class="empty">○ ${escapeHtml(d.motivo || "Indisponível")}</p>`;
    list.dataset.key = "";
    return;
  }
  panel.dataset.state = "info";
  const ids = items.filter((x) => x.estado === "ativo").map((x) => x.id);
  if (renderInputs.ids) {
    const novos = items.filter((x) => ids.includes(x.id) && !renderInputs.ids.includes(x.id));
    const saiu = renderInputs.ids.filter((id) => !ids.includes(id)).length;
    const cur = items.find((x) => x.padrao);
    const txt = novos.length ? `Microfone detectado: ${novos.map((x) => x.apelido || outSplit(x.nome)[0]).join(", ")}` : saiu ? "Um microfone foi desconectado" : "";
    if (txt) { toast("🎙 " + txt + (cur ? ` · em uso: ${cur.apelido || outSplit(cur.nome)[0]}` : ""), "ok", 6000); say("#audio-status", txt, "ok", 6000); }
  }
  renderInputs.ids = ids;
  const key = JSON.stringify(items) + "|" + (d.iris_segue_padrao !== false);
  if (list.dataset.key === key) return;
  list.dataset.key = key;
  list.innerHTML = items.length ? items.map((x) => {
    const [main, sub] = outSplit(x.nome);
    const title = x.apelido || main;
    const small = x.apelido ? main + (sub ? " · " + sub : "") : sub;
    const off = x.estado && x.estado !== "ativo";
    const tag = x.padrao ? (d.iris_segue_padrao !== false ? "● FALANDO POR AQUI · ÍRIS OUVE" : "● FALANDO POR AQUI") : off ? (x.estado === "desativado" ? "○ DESATIVADO NO WINDOWS" : "○ NADA PLUGADO") : "○ TOCAR P/ FALAR POR AQUI";
    return `<button type="button" role="radio" class="out-btn${x.padrao ? " is-active" : ""}${off ? " is-off" : ""}" data-in-id="${escapeHtml(x.id)}" aria-checked="${x.padrao}" ${off ? "disabled" : ""} title="${escapeHtml(x.nome)}">
      <svg class="ico"><use href="#i-mic"/></svg>
      <span class="out-txt"><b>${escapeHtml(title)}</b><small>${escapeHtml(small || " ")}</small></span>
      <em>${tag}</em></button>`;
  }).join("") : '<p class="empty">Nenhum microfone no PC.</p>';
}
async function setInput(btn) {
  if (btn.classList.contains("is-active") || btn.disabled) return;
  $$("#in-list [data-in-id]").forEach((b) => { b.disabled = true; });
  btn.classList.add("is-busy");
  inHoldUntil = Date.now() + 15000;
  try {
    const r = await api("/api/audio/entrada-padrao", { method: "POST", body: { id: btn.dataset.inId }, timeout: 25000 });
    say("#audio-status", `Microfone agora: ${outSplit(r.nome)[0]} · Íris: ${r.iris}`, "ok", 7000);
  } catch (e) {
    say("#audio-status", e.message, "error", 8000);
  }
  inHoldUntil = 0;
  $("#in-list").dataset.key = "";
  await loadInputs(true);
}
/* v13.6: MODO LEVE — um toque desliga a Íris inteira para jogar */
let leveOn = null, leveBusy = false;
function handleModoLeve(on) {
  if (typeof on !== "boolean" || leveBusy) return;
  leveOn = on;
  document.body.classList.toggle("modo-leve", on);
  $("#leve-banner").hidden = true;            // v13.9: sem faixa na tela; o próprio botão mostra e religa
  const b = $("#leve-btn");
  b.querySelector("b").textContent = on ? "⚡ LEVE LIGADO" : "⚡ MODO LEVE";
  b.title = on ? "Modo leve LIGADO (Íris desligada). Toque para religar a Íris." : "Desliga a Íris (IA, voz, escuta, janela 3D) para o jogo rodar leve. Fica só temperatura e uso.";
  b.setAttribute("aria-pressed", on ? "true" : "false");
  b.querySelector("small").textContent = on ? "TOQUE P/ RELIGAR A ÍRIS" : "DESLIGADO · TOQUE P/ JOGAR";
}
async function setModoLeve(on) {
  if (leveBusy) return;
  leveBusy = true;
  const b = $("#leve-btn");
  b.classList.add("is-busy");
  b.querySelector("small").textContent = on ? "DESLIGANDO A ÍRIS…" : "RELIGANDO A ÍRIS…";
  try {
    const r = await api("/api/modo-leve", { method: "POST", body: { ligar: on }, timeout: 40000 });
    leveBusy = false;
    handleModoLeve(!!r.ligado);
    toast(r.ligado ? "⚡ MODO LEVE ligado: IA, voz, escuta e janela 3D desligadas. Bom jogo!" : "Íris religada (a voz leva ~1 min para carregar)", "ok", 6000);
  } catch (e) {
    leveBusy = false;
    toast("✕ " + e.message, "error", 8000);
    handleModoLeve(leveOn);
  }
  b.classList.remove("is-busy");
}

/* v13.5: LIGAÇÕES — aparelho de comunicação do Windows (separado do som do PC) */
function renderCalls() {
  const outs = (outData && outData.saidas || []).filter((x) => x.estado === "ativo");
  const ins = (inData && inData.entradas || []).filter((x) => x.estado === "ativo");
  const chip = (x, tipo) => `<button type="button" class="app-chip${x.padrao_comunicacao ? " is-on" : ""}" data-call-tipo="${tipo}" data-call-id="${escapeHtml(x.id)}" aria-checked="${!!x.padrao_comunicacao}" title="${escapeHtml(x.nome)}">${escapeHtml(x.apelido || outSplit(x.nome)[0])}${x.apelido ? "" : ` <small>${escapeHtml(outSplit(x.nome)[1])}</small>`}</button>`;
  const ko = JSON.stringify(outs.map((x) => [x.id, x.padrao_comunicacao, x.apelido]));
  const ki = JSON.stringify(ins.map((x) => [x.id, x.padrao_comunicacao, x.apelido]));
  const bo = $("#call-out"), bi = $("#call-in");
  if (bo && bo.dataset.key !== ko && !bo.querySelector(".is-busy")) { bo.dataset.key = ko; bo.innerHTML = outs.length ? outs.map((x) => chip(x, "saida")).join("") : '<span class="app-wait">Nenhuma saída conectada</span>'; }
  if (bi && bi.dataset.key !== ki && !bi.querySelector(".is-busy")) { bi.dataset.key = ki; bi.innerHTML = ins.length ? ins.map((x) => chip(x, "microfone")).join("") : '<span class="app-wait">Nenhum microfone conectado: plugue o do fone na entrada ROSA</span>'; }
}
async function setCall(b) {
  if (b.classList.contains("is-on")) return;
  b.classList.add("is-busy");
  try {
    const r = await api("/api/audio/comunicacao", { method: "POST", body: { tipo: b.dataset.callTipo, id: b.dataset.callId }, timeout: 12000 });
    say("#audio-status", (b.dataset.callTipo === "saida" ? "Ligações agora tocam em: " : "Nas ligações você fala por: ") + outSplit(r.nome)[0], "ok", 6000);
  } catch (e) { say("#audio-status", e.message, "error", 8000); }
  b.classList.remove("is-busy");
  $("#call-out").dataset.key = ""; $("#call-in").dataset.key = "";
  outHoldUntil = 0; inHoldUntil = 0;
  await Promise.all([loadOutputs(true), loadInputs(true)]);
}

function setupConnToggle() {
  $("#audio-call").addEventListener("click", (ev) => { const b = ev.target.closest("[data-call-id]"); if (b) setCall(b); });
  const b = $("#conn-toggle");
  if (!b) return;
  b.addEventListener("click", () => {
    const box = b.parentElement.querySelector("[data-conn-map]");
    const on = box.hidden;
    box.hidden = !on;
    b.setAttribute("aria-expanded", on ? "true" : "false");
    b.querySelector("em").textContent = on ? "ESCONDER ▴" : "VER ▾";
    b.closest(".conn-panel").classList.toggle("is-open", on);
    if (on) loadMap();
  });
}
function setupInputs() {
  setupConnToggle();
  $("#in-list").addEventListener("click", (ev) => {
    const b = ev.target.closest("[data-in-id]");
    if (b) setInput(b);
  });
  $("#in-reload").addEventListener("click", () => { inHoldUntil = 0; $("#in-list").dataset.key = ""; loadInputs(true); });
}

/* ---------- Modo Jogar: jogo detectado e números ao vivo ---------- */
let liveData = null, liveAt = 0, liveBusy = false;
const ORIGIN_NOW = { steam: "STEAM", epic: "EPIC", gog: "GOG", ubisoft: "UBISOFT", manual: "SEU JOGO", palpite: "PALPITE" };

function durText(s) {
  if (!isNum(s)) return "--";
  if (s < 60) return `há ${Math.max(1, Math.round(s))} s`;
  const m = Math.floor(s / 60);
  if (m < 60) return `há ${m} min`;
  const h = Math.floor(m / 60);
  return `há ${h} h${m % 60 ? " " + String(m % 60).padStart(2, "0") + " min" : ""}`;
}

function naText(el, text, ok) {
  el.textContent = text;
  el.classList.toggle("is-na", !ok);
}

function gameExtras(d) {
  if (!$("#gm-clock")) return;
  const g = d.gpu || {};
  const ok = g.disponivel === true;
  const short = (n) => String(n || "").replace(/^NVIDIA\s+/i, "").replace(/^GeForce\s+/i, "");
  naText($("#gm-gpu-name"), ok && g.nome ? short(g.nome) : "sem leitura", ok);
  naText($("#gm-gpu-fan"), ok && isNum(g.ventoinha_percentual) ? `ventoinha ${num(g.ventoinha_percentual)}%` : (ok ? "ventoinha indisponível" : "sem leitura"), ok && isNum(g.ventoinha_percentual));
  const clk = ok && isNum(g.clock_mhz);
  $("#gm-clock").dataset.state = clk ? "info" : "unavailable";
  setValue($("#gm-clock-value"), clk ? `${Math.round(g.clock_mhz)} MHz` : "Indisponível");
  naText($("#gm-clock-mem"), ok && isNum(g.clock_memoria_mhz) ? `memória ${Math.round(g.clock_memoria_mhz)} MHz` : ok ? "memória indisponível" : "sem leitura", ok && isNum(g.clock_memoria_mhz));
  const pw = ok && isNum(g.potencia_w);
  $("#gm-power").dataset.state = pw ? "info" : "unavailable";
  setValue($("#gm-power-value"), pw ? `${num(g.potencia_w, g.potencia_w < 100 ? 1 : 0)} W` : "Indisponível");
  const lim = ok && isNum(g.potencia_limite_w) && g.potencia_limite_w > 0;
  naText($("#gm-power-limit"), lim ? `de ${num(g.potencia_limite_w)} W${pw ? " · " + pctText((g.potencia_w / g.potencia_limite_w) * 100) : ""}` : ok ? "limite indisponível" : "sem leitura", lim);
  const l = d.limites || {};
  const ct = isNum(d.cpu_temperatura_valor);
  naText($("#gm-cpu-temp-note"), ct ? `limite ${num(l.cpu_temp_atencao)} °C` : "sem sensor", ct);
  const f = isNum(d.cpu_freq_mhz) && d.cpu_freq_mhz > 0;
  naText($("#gm-cpu-clock"), f ? `${num(d.cpu_freq_mhz / 1000, 2)} GHz` : "clock indisponível", f);
}

async function loadLive() {
  if (liveBusy || !$("#now-card")) return;
  liveBusy = true;
  try {
    liveData = await api("/api/jogar/ao-vivo");
    liveAt = Date.now();
    renderLive(liveData);
  } catch (e) {
    $("#now-tag").textContent = "✕ " + e.message;
  } finally {
    liveBusy = false;
  }
}

function nowArt(j) {
  const art = $("#now-art");
  let key = "none", html = `<span class="ph">${escapeHtml(j ? initials(j.nome) : "?")}</span>`;
  if (j) {
    if (j.appid && j.capa) {
      key = "capa:" + j.appid;
      html += `<img class="gico cover" src="/api/atalhos/steam/${encodeURIComponent(j.appid)}/capa" alt="" decoding="async">`;
    } else if (j.id && j.icone_jogo) {
      key = "jogo:" + j.id;
      html += `<img class="gico" src="/api/jogos/${encodeURIComponent(j.id)}/icone" alt="" decoding="async">`;
    } else {
      key = `proc:${j.pid}:${j.criado}`;
      html += `<img class="pico" src="/api/abertos/${encodeURIComponent(j.pid)}/icone?criado=${encodeURIComponent(j.criado)}" alt="" decoding="async">`;
    }
  }
  if (art.dataset.key === key) return;
  art.dataset.key = key;
  art.classList.toggle("has-cover", key.startsWith("capa:"));
  art.innerHTML = html;
}

function renderLive(d) {
  const card = $("#now-card");
  const j = d && d.jogo;
  const tag = $("#now-tag");
  card.classList.toggle("is-guess", !!(j && j.palpite));
  nowArt(j);
  if (!d.suportado) {
    card.dataset.state = "unavailable";
    tag.textContent = "○ SÓ NO WINDOWS";
    $("#now-name").textContent = "Indisponível";
    $("#now-origin").textContent = "A detecção do jogo usa a janela em primeiro plano do Windows";
    $("#now-time").textContent = "";
  } else if (!j) {
    card.dataset.state = "unavailable";
    tag.textContent = "○ NENHUM JOGO";
    $("#now-name").textContent = "Nenhum jogo na tela";
    $("#now-origin").textContent = d.frente ? `Na frente: ${d.frente.nome}` : "Nenhuma janela em primeiro plano";
    $("#now-time").textContent = "";
  } else {
    card.dataset.state = "info";
    tag.textContent = j.palpite ? "◐ PALPITE · TELA CHEIA" : j.em_frente ? "● DETECTADO" : "◑ EM SEGUNDO PLANO";
    tag.title = j.palpite ? "Não está na lista de jogos: é o app em tela cheia. Adicione com + em Controle para virar jogo conhecido."
      : `Reconhecido por: ${j.como}`;
    $("#now-name").textContent = j.nome;
    $("#now-name").title = j.titulo || j.nome;
    $("#now-origin").textContent = (ORIGIN_NOW[j.origem] || j.origem.toUpperCase()) + (j.executavel ? ` · ${j.executavel}` : "");
    $("#now-time").textContent = "aberto " + durText(j.rodando_s);
  }
  const has = !!j;
  $("#now-name").classList.toggle("is-na", !has);
  naText($("#now-cpu"), has && isNum(j.cpu) ? cpuText(j.cpu) : (has ? "lendo…" : "--"), has && isNum(j.cpu));
  naText($("#now-ram"), has && isNum(j.memoria_mb) ? mbText(j.memoria_mb) : "--", has && isNum(j.memoria_mb));
  const m = d.modo || {};
  naText($("#now-mode"), m.ativo ? "▲ ATIVO" : "○ DESLIGADO", !!m.ativo);
  $("#now-mode-wrap").dataset.state = m.ativo ? "warning" : "unavailable";

  const q = d.quadros || {};
  if (isNum(q.fps)) {
    field("fps", String(Math.round(q.fps)), "lido do MSI Afterburner (RivaTuner)", "info");
    $$('[data-state-tag="fps"]').forEach((e) => { e.textContent = "● AO VIVO"; });
  } else {
    field("fps", "Indisponível", "Abra o MSI Afterburner + RivaTuner no PC", "unavailable");
  }
  naText($("#ft-value"), isNum(q.frametime_ms) ? `${num(q.frametime_ms, 1)} ms` : "Indisponível", isNum(q.frametime_ms));
  naText($("#low-value"), isNum(q.low1) ? String(Math.round(q.low1)) : "Indisponível", isNum(q.low1));
  $("#low-value").title = isNum(q.low1) ? "1% low do RivaTuner" : "Ative \"Framerate 1% low\" no monitoramento do Afterburner";
}

/* ---------- Controle: abas ---------- */
let controlTab = "jogos";
function showControlTab(name) {
  controlTab = name;
  $$("[data-csub]").forEach((v) => { v.hidden = v.dataset.csub !== name; });
  $$("[data-ctab]").forEach((b) => {
    const on = b.dataset.ctab === name;
    b.classList.toggle("is-active", on);
    b.setAttribute("aria-selected", on ? "true" : "false");
  });
  if (name === "abertos") loadOpen();
  if (name === "fans") loadFans();
}

/* ---------- Controle: programas abertos ---------- */
let openData = null;
let openBusy = false;
async function loadOpen() {
  if (openBusy) return;
  openBusy = true;
  try {
    openData = await api("/api/abertos");
    stamp("#open-upd");
    renderOpen();
  } catch (e) {
    $("#open-summary").textContent = "✕ " + e.message;
  } finally {
    openBusy = false;
  }
}

function openRow(p) {
  const prot = p.protegido;
  const icon = `<span class="ph">${escapeHtml(initials(p.nome))}<img class="pico" src="/api/abertos/${encodeURIComponent(p.pid)}/icone?criado=${encodeURIComponent(p.criado)}" alt="" loading="lazy" decoding="async"></span>`;
  const title = (p.titulos || [])[0] || "";
  const extra = p.janelas > 1 ? ` (+${p.janelas - 1})` : "";
  const show = `<button type="button" class="op-btn op-show" data-show title="Trazer esta janela para a frente no PC"><svg class="ico"><use href="#i-swap"/></svg><span>MOSTRAR</span></button>`;
  const acts = show + (prot
    ? `<em class="op-lock" title="${escapeHtml("Protegido: " + prot)}"><svg class="ico"><use href="#i-lock"/></svg>PROTEGIDO · ${escapeHtml(prot)}</em>`
    : `<button type="button" class="hold op-btn op-close" data-act="fechar" title="Pede para o programa fechar (como clicar no X). Segure 1 s."><i class="fill" aria-hidden="true"></i><svg class="ico"><use href="#i-x"/></svg><span>FECHAR</span></button>
       <button type="button" class="hold danger op-btn op-kill" data-act="forcar" title="Encerra na hora, sem salvar. Segure 1,5 s."><i class="fill" aria-hidden="true"></i><svg class="ico"><use href="#i-bolt"/></svg><span>FORÇAR</span></button>`);
  const procs = Array.isArray(p.processos) && p.processos.length > 1 ? `<em class="op-procs" title="${escapeHtml(p.processos.map((x) => `${x.executavel || "?"} (PID ${x.pid})`).join("\n"))}">${p.processos.length} PROC.</em>` : "";
  const front = p.frente ? '<em class="op-front">● NA FRENTE</em>' : "";
  return `<li data-pid="${escapeHtml(p.pid)}" data-criado="${escapeHtml(p.criado)}" data-state="${prot ? "unavailable" : "info"}">
      ${icon}
      <div class="op-name" data-show title="Tocar traz para a frente no PC"><b title="${escapeHtml(p.executavel || p.nome)}">${escapeHtml(p.nome)}</b>${front}${procs}<small title="${escapeHtml((p.titulos || []).join("\n"))}">${escapeHtml(title + extra)}</small></div>
      <span class="op-num"><i>PID</i><span data-k="pid">${escapeHtml(p.pid)}</span></span>
      <span class="op-num"><i>RAM</i><span data-k="ram">${mbText(p.memoria_mb)}</span></span>
      <span class="op-num"><i>CPU</i><span data-k="cpu">${cpuText(p.cpu)}</span></span>
      <span class="op-acts">${acts}</span></li>`;
}

function renderOpen() {
  const d = openData || {};
  const list = $("#open-list");
  const panel = $("#open-panel");
  const items = Array.isArray(d.itens) ? d.itens : [];
  const usable = items.filter((p) => !p.protegido).length;
  $("#open-count").textContent = d.suportado ? String(items.length) : "";
  if (!d.suportado) {
    panel.dataset.state = "unavailable";
    $("#open-summary").textContent = "○ Só no Windows";
    list.innerHTML = '<li class="empty">○ A lista de programas abertos só funciona com o servidor rodando no Windows.</li>';
    return;
  }
  panel.dataset.state = d.habilitado ? "info" : "unavailable";
  $("#open-summary").textContent = (items.length === 1 ? "1 programa" : `${items.length} programas`)
    + (d.habilitado ? (items.length - usable ? ` · ${items.length - usable} protegido${items.length - usable > 1 ? "s" : ""}` : "") : " · ○ FECHAR DESATIVADO");
  if (list.querySelector(".is-holding, .is-busy")) return;     // não mexe na linha que está sendo usada
  if (!items.length) { list.dataset.key = ""; list.innerHTML = '<li class="empty">Nenhum programa com janela aberta no PC.</li>'; return; }
  const key = items.map((p) => p.pid + ":" + (p.protegido ? 1 : 0) + ":" + (p.frente ? 1 : 0) + ":" + ((p.processos || []).length)).join(",") + "|" + d.habilitado;
  if (list.dataset.key !== key) {
    list.dataset.key = key;
    list.innerHTML = items.map(openRow).join("");
    list.querySelectorAll(".op-btn.hold").forEach((b) => {
      b.disabled = !d.habilitado;
      if (!d.habilitado) b.title = "Ative em Configurações > Painel";
      setupHold(b, { ms: b.dataset.act === "forcar" ? HOLD_MS : 1000, onDone: () => closeProgram(b.closest("li"), b.dataset.act) });
    });
  }
  items.forEach((p) => {
    const li = list.querySelector(`li[data-pid="${p.pid}"]`);
    if (!li) return;
    li.querySelector('[data-k="ram"]').textContent = mbText(p.memoria_mb);
    li.querySelector('[data-k="cpu"]').textContent = cpuText(p.cpu);
    const t = li.querySelector(".op-name small");
    const title = ((p.titulos || [])[0] || "") + (p.janelas > 1 ? ` (+${p.janelas - 1})` : "");
    if (t.textContent !== title) t.textContent = title;
  });
}

/* Fechar/forçar um processo: pede confirmação de uso único e depois executa. */
async function killProcess(pid, criado, acao) {
  const n = await api("/api/abertos/nonce", { method: "POST", body: { acao, pid, criado } });
  return api("/api/abertos/fechar", { method: "POST", body: { acao, pid, criado, nonce: n.nonce }, timeout: 20000 });
}

async function closeProgram(li, acao) {
  if (!li) return;
  const name = li.querySelector(".op-name b").textContent;
  li.classList.add("is-busy");
  say("#control-status", `${acao === "forcar" ? "Forçando" : "Fechando"} ${name}…`, "pending", 0);
  try {
    const r = await killProcess(Number(li.dataset.pid), Number(li.dataset.criado), acao);
    say("#control-status", r.mensagem || `${name} fechado`, r.como === "janela" ? "ok" : "warning", 8000);
  } catch (e) {
    say("#control-status", e.message, "error", 8000);
  } finally {
    li.classList.remove("is-busy");
    $("#open-list").dataset.key = "";
    loadOpen();
  }
}

/* ---------- Controle: adicionar / editar jogos ---------- */
let modalMode = "add";
let editId = null;
let removeArmed = 0;
let pickerPoll = null;

function openGameModal(mode, id) {
  modalMode = mode;
  editId = id || null;
  const m = $("#game-modal");
  $("#game-modal-add").hidden = mode !== "add";
  $("#game-modal-edit").hidden = mode !== "edit";
  $("#game-modal-status").textContent = "";
  removeArmed = 0;
  $("#game-remove").textContent = "REMOVER DA LISTA";
  if (mode === "add") {
    $("#game-modal-title").textContent = "ADICIONAR JOGO";
    $("#game-path").value = "";
    $("#game-name").value = "";
    const sup = shortcuts && shortcuts.jogos && shortcuts.jogos.suporte_seletor === true;
    $("#game-pick").disabled = !sup;
    $("#game-pick").title = sup ? "Abre a janela de escolha na tela do PC" : "Só funciona com o servidor no Windows";
  } else {
    const man = (shortcuts && shortcuts.jogos && shortcuts.jogos.manuais) || [];
    const j = man.find((x) => x.id === id);
    if (!j) return;
    $("#game-modal-title").textContent = "EDITAR JOGO";
    $("#game-edit-file").textContent = j.arquivo + (j.existe === false ? " (não encontrado no PC)" : "");
    $("#game-edit-name").value = j.nome;
  }
  m.hidden = false;
}

function closeGameModal() { $("#game-modal").hidden = true; }

function modalSay(text, st, ms = 0) { say("#game-modal-status", text, st, ms); }

async function addGamePath(ev) {
  ev.preventDefault();
  const caminho = $("#game-path").value.trim();
  if (!caminho) { modalSay("Cole o caminho completo do arquivo no PC", "error"); return; }
  modalSay("Conferindo o arquivo no PC…", "pending");
  try {
    const r = await api("/api/jogos/manuais", { method: "POST", body: { caminho, nome: $("#game-name").value.trim() || null } });
    modalSay(`${r.jogo.nome} adicionado`, "ok");
    await loadShortcuts(true);
    setTimeout(closeGameModal, 900);
  } catch (e) {
    modalSay(e.message, "error");
  }
}

async function pickOnPc() {
  const b = $("#game-pick");
  b.disabled = true;
  try {
    await api("/api/jogos/seletor", { method: "POST" });
    modalSay("Janela aberta na tela do PC — escolha o arquivo lá", "pending");
    clearInterval(pickerPoll);
    const started = Date.now();
    pickerPoll = setInterval(async () => {
      let st;
      try { st = await api("/api/jogos/seletor"); } catch (e) { return; }
      if (st.estado === "aberto" && Date.now() - started < 320000) return;
      clearInterval(pickerPoll);
      b.disabled = false;
      if (st.estado === "ok") {
        const nome = st.jogo ? st.jogo.nome : "Jogo";
        if (!$("#game-modal").hidden) modalSay(`${nome} adicionado`, "ok");
        say("#control-status", `${nome} adicionado aos jogos`, "ok");
        await loadShortcuts(true);
        setTimeout(closeGameModal, 900);
      } else {
        modalSay(st.mensagem || "A escolha não terminou", st.estado === "cancelado" ? "warning" : "error");
      }
    }, 1000);
  } catch (e) {
    b.disabled = false;
    modalSay(e.message, "error");
  }
}

async function saveGameName(ev) {
  ev.preventDefault();
  const nome = $("#game-edit-name").value.trim();
  if (!nome) { modalSay("Digite um nome", "error"); return; }
  try {
    await api(`/api/jogos/manuais/${encodeURIComponent(editId)}`, { method: "PUT", body: { nome } });
    modalSay("Nome salvo", "ok");
    await loadShortcuts(true);
    setTimeout(closeGameModal, 700);
  } catch (e) { modalSay(e.message, "error"); }
}

async function removeGame() {
  const b = $("#game-remove");
  if (Date.now() > removeArmed) {
    removeArmed = Date.now() + 4000;
    b.textContent = "TOQUE DE NOVO P/ REMOVER";
    setTimeout(() => { if (Date.now() > removeArmed) b.textContent = "REMOVER DA LISTA"; }, 4100);
    return;
  }
  removeArmed = 0;
  try {
    await api(`/api/jogos/manuais/${encodeURIComponent(editId)}`, { method: "DELETE" });
    say("#control-status", "Jogo removido da lista (o arquivo no PC não foi apagado)", "ok");
    closeGameModal();
    loadShortcuts(true);
  } catch (e) { modalSay(e.message, "error"); }
}

/* ---------- Modo Jogar ---------- */
let gameTab = "live";
let gameData = null;
let gameBusy = false;
function showGameTab(name) {
  gameTab = name;
  $$("[data-gsub]").forEach((v) => { v.hidden = v.dataset.gsub !== name; });
  $$("[data-gtab]").forEach((b) => {
    const on = b.dataset.gtab === name;
    b.classList.toggle("is-active", on);
    b.setAttribute("aria-selected", on ? "true" : "false");
  });
  if (name === "free") loadFree(); else loadGame();
  if (name === "live") loadLive();
}

async function loadGame() {
  if (gameBusy) return;
  gameBusy = true;
  try {
    gameData = await api("/api/jogar/estado");
    renderGame();
  } catch (e) {
    $("#plan-summary").textContent = "✕ " + e.message;
  } finally {
    gameBusy = false;
  }
}

const PLAN_SHORT = (n) => n.replace(/^Plano\s+/i, "").replace(/Economia de energia/i, "Economia").replace(/Desempenho máximo/i, "Máximo");

function renderGame() {
  const g = gameData || {};
  const plans = Array.isArray(g.planos) ? g.planos : [];
  const pb = $("#plan-buttons");
  const tp = $("#tune-plan");
  if (!g.suporte_planos || !plans.length) {
    tp.dataset.state = "unavailable";
    $("#plan-summary").textContent = g.suporte_planos ? "○ Não consegui ler" : "○ Só no Windows";
    pb.innerHTML = '<p class="empty">Planos de energia do Windows indisponíveis.</p>';
  } else {
    tp.dataset.state = "info";
    const act = plans.find((p) => p.ativo);
    $("#plan-summary").textContent = act ? "● " + act.nome : "○ Nenhum ativo";
    const key = plans.map((p) => p.guid + (p.ativo ? "*" : "")).join(",");
    if (pb.dataset.key !== key) {
      pb.dataset.key = key;
      pb.innerHTML = plans.map((p) => `<button type="button" data-plan="${escapeHtml(p.guid)}" class="${p.ativo ? "is-active" : ""}" aria-pressed="${p.ativo}" title="${escapeHtml(p.nome)}">${p.ativo ? "● " : ""}${escapeHtml(PLAN_SHORT(p.nome))}</button>`).join("");
    }
  }
  const fg = g.primeiro_plano;
  const pr = $("#prio-buttons");
  const tpr = $("#tune-prio");
  const prios = Array.isArray(g.prioridades) ? g.prioridades : [];
  const prioName = { baixa: "Baixa", abaixo: "Abaixo do normal", normal: "Normal", acima: "Acima do normal", alta: "Alta", tempo_real: "Tempo real" };
  const ok = fg && !fg.protegido;
  tpr.dataset.state = ok ? "info" : "unavailable";
  $("#prio-target").textContent = fg ? `${fg.protegido ? "○ " : fg.e_jogo ? "● " : "Na frente: "}${fg.nome}${fg.prioridade ? " · " + (prioName[fg.prioridade] || fg.prioridade) : ""}` : "○ Nenhum programa na frente";
  $("#prio-target").title = fg ? (fg.protegido ? `Protegido: ${fg.protegido}` : fg.e_jogo ? (fg.palpite ? "Jogo (palpite: app em tela cheia)" : "Jogo detectado") : "Programa em primeiro plano no PC") : "";
  const pkey = prios.map((p) => p.id).join(",") + "|" + (fg ? fg.pid + ":" + fg.prioridade : "") + "|" + ok;
  if (pr.dataset.key !== pkey) {
    pr.dataset.key = pkey;
    pr.innerHTML = prios.map((p) => `<button type="button" data-prio="${p.id}" class="${fg && fg.prioridade === p.id ? "is-active" : ""}" aria-pressed="${!!(fg && fg.prioridade === p.id)}" ${ok ? "" : "disabled"}>${escapeHtml(p.id === "acima" ? "Acima" : p.nome)}</button>`).join("");
  }
  const m = g.modo || {};
  const tm = $("#tune-mode");
  const mb = $("#mode-button");
  tm.dataset.state = m.ativo ? "warning" : ok ? "info" : "unavailable";
  $("#mode-summary").textContent = m.ativo ? `▲ ATIVO · ${m.nome}` : "○ DESLIGADO";
  mb.textContent = m.ativo ? "REVERTER" : "ATIVAR";
  mb.disabled = !(m.ativo || (ok && g.suporte_planos));
  mb.title = m.ativo ? "Volta o plano e a prioridade de antes" : "Plano Alto desempenho (se existir) + prioridade Alta no programa da frente";
}

async function gamePost(path, body, okText) {
  try {
    const r = await api(path, { method: "POST", body, timeout: 15000 });
    flashGame("✓ " + (typeof okText === "function" ? okText(r) : okText));
  } catch (e) {
    flashGame("✕ " + e.message);
  } finally {
    $("#plan-buttons").dataset.key = "";
    $("#prio-buttons").dataset.key = "";
    loadGame();
  }
}

/* ---------- Modo Jogar: liberar recursos ---------- */
let freeData = null;
const freeChecked = new Set();
async function loadFree() {
  try {
    freeData = await api("/api/abertos/segundo-plano?limite=12");
    renderFree();
  } catch (e) {
    $("#free-summary").textContent = "✕ " + e.message;
  }
}

function renderFree() {
  const d = freeData || {};
  const items = Array.isArray(d.itens) ? d.itens : [];
  const list = $("#free-list");
  const fp = $("#free-panel");
  if (!d.suportado || !d.habilitado) {
    fp.dataset.state = "unavailable";
    $("#free-summary").textContent = d.suportado ? "○ FECHAR DESATIVADO" : "○ Só no Windows";
    list.innerHTML = `<li class="empty">○ ${d.suportado ? "Fechar programas está desativado em Configurações > Painel." : "Só funciona com o servidor rodando no Windows."}</li>`;
    updateFree();
    return;
  }
  fp.dataset.state = "info";
  const pids = new Set(items.map((p) => p.pid + ":" + p.criado));
  [...freeChecked].forEach((k) => { if (!pids.has(k)) freeChecked.delete(k); });
  list.innerHTML = items.length ? items.map((p) => {
    const k = p.pid + ":" + p.criado;
    return `<li data-state="info"><label class="free-row">
      <input type="checkbox" data-free="${escapeHtml(k)}" data-mb="${escapeHtml(p.memoria_mb || 0)}" ${freeChecked.has(k) ? "checked" : ""}>
      <span class="ph">${escapeHtml(initials(p.nome))}</span>
      <div class="op-name"><b>${escapeHtml(p.nome)}</b><small>PID ${escapeHtml(p.pid)}</small></div>
      <span class="op-num"><i>RAM</i>${mbText(p.memoria_mb)}</span>
      <span class="op-num"><i>CPU</i>${cpuText(p.cpu)}</span></label></li>`;
  }).join("") : '<li class="empty">Nada pesado em segundo plano agora.</li>';
  updateFree();
}

function updateFree() {
  const boxes = [...$$("#free-list input[data-free]")].filter((b) => b.checked);
  const mb = boxes.reduce((t, b) => t + Number(b.dataset.mb || 0), 0);
  const d = freeData || {};
  const n = (Array.isArray(d.itens) ? d.itens : []).length;
  if (d.suportado && d.habilitado) $("#free-summary").textContent = boxes.length ? `${boxes.length} marcado${boxes.length > 1 ? "s" : ""} · ${mbText(mb)}` : `${n} processos · maiores em RAM`;
  const run = $("#free-run");
  run.disabled = !boxes.length;
  run.querySelector("span").textContent = boxes.length ? `SEGURE: FECHAR ${boxes.length}` : "FECHAR SELECIONADOS";
}

async function runFree() {
  const boxes = [...$$("#free-list input[data-free]")].filter((b) => b.checked);
  if (!boxes.length) return;
  let ok = 0;
  const erros = [];
  flashGame(`… Fechando ${boxes.length} processo${boxes.length > 1 ? "s" : ""}`);
  for (const b of boxes) {
    const [pid, criado] = b.dataset.free.split(":");
    try {
      await killProcess(Number(pid), Number(criado), "fechar");
      ok++;
    } catch (e) {
      erros.push(e.message);
    }
    freeChecked.delete(b.dataset.free);
  }
  flashGame(erros.length ? `▲ ${ok} fechado(s), ${erros.length} falhou: ${erros[0]}` : `✓ ${ok} processo${ok > 1 ? "s" : ""} fechado${ok > 1 ? "s" : ""}`);
  loadFree();
}

/* ---------- Configurações: painel (opções do servidor) ---------- */
let panelCfg = null;
async function loadPanelConfig() {
  try {
    panelCfg = (await api("/api/config/painel")).painel || {};
    renderPanelCfg();
  } catch (e) {
    say("#settings-status", e.message, "error", 6000);
  }
}

function ensureOption(sel, value, label) {
  const el = $(sel);
  if (![...el.options].some((o) => o.value === String(value))) {
    const o = document.createElement("option");
    o.value = String(value); o.textContent = label;
    el.append(o);
  }
  el.value = String(value);
}

function renderPanelCfg() {
  const p = panelCfg || {};
  const en = p.energia_habilitada === true;
  const ce = $("#cfg-energia");
  ce.textContent = en ? "● ATIVADAS" : "○ DESATIVADAS";
  ce.dataset.state = en ? "normal" : "unavailable";
  $("#cfg-power-card").dataset.state = en ? "info" : "unavailable";
  $("#cfg-energia-on").hidden = en;
  $("#cfg-energia-off").hidden = !en;
  $("#cfg-atraso").disabled = false;
  if (isNum(p.energia_atraso_segundos)) ensureOption("#cfg-atraso", p.energia_atraso_segundos, p.energia_atraso_segundos + " s");
  const fc = p.fechar_programas_habilitado === true;
  const cf = $("#cfg-fechar");
  cf.textContent = fc ? "● ATIVADO" : "○ DESATIVADO";
  cf.dataset.state = fc ? "normal" : "unavailable";
  $("#cfg-close-card").dataset.state = fc ? "info" : "unavailable";
  const fb = $("#cfg-fechar-btn");
  fb.disabled = false;
  fb.textContent = fc ? "DESATIVAR" : "ATIVAR";
  fb.classList.toggle("danger", fc);
  if (document.activeElement !== $("#cfg-ping")) $("#cfg-ping").value = p.ping_alvo || "";
  $("#cfg-ping-now").textContent = p.ping_alvo ? "→ " + p.ping_alvo : "--";
  if (isNum(p.ping_intervalo_segundos)) ensureOption("#cfg-ping-int", p.ping_intervalo_segundos, p.ping_intervalo_segundos + " s");
}

const PANEL_TEXT = {
  energia_habilitada: (v) => (v ? "Ações de energia ativadas" : "Ações de energia desativadas"),
  fechar_programas_habilitado: (v) => (v ? "Fechar programas ativado" : "Fechar programas desativado"),
  energia_atraso_segundos: (v) => `Espera para cancelar: ${v} s`,
  ping_alvo: (v) => `Ping agora mede ${v}`,
  ping_intervalo_segundos: (v) => `Ping a cada ${v} s`,
};
async function setPanel(chave, valor) {
  say("#settings-status", "Confirmando…", "pending", 0);
  try {
    const n = await api("/api/config/painel/nonce", { method: "POST", body: { chave, valor } });
    const r = await api("/api/config/painel", { method: "PUT", body: { chave, valor, nonce: n.nonce } });
    panelCfg = r.painel;
    say("#settings-status", PANEL_TEXT[chave](valor), "ok");
    if (chave.startsWith("energia")) loadPower();
  } catch (e) {
    say("#settings-status", e.message, "error", 8000);
  }
  renderPanelCfg();
}

/* ---------- Configurações: tela (preferências) ---------- */
const CARD_LABEL = { "cpu-usage": "CPU", "cpu-temperature": "CPU TEMP", ram: "RAM", "gpu-usage": "GPU", "gpu-temperature": "GPU TEMP", vram: "VRAM" };
let prefs = null;
let prefsMeta = { intervalos_ms: [1000, 2000, 3000, 5000, 10000], cards: Object.keys(CARD_LABEL) };

function setRefresh(ms) {
  if (!isNum(ms) || ms < 500) return;
  refreshMs = ms;
  if (refreshTimer !== null) { clearInterval(refreshTimer); refreshTimer = setInterval(refresh, refreshMs); }
  const lbl = $("#refresh-label");
  if (lbl) lbl.textContent = num(ms / 1000, ms % 1000 ? 1 : 0) + " s";
}

function applyPrefs() {
  if (!prefs) return;
  const fans = prefs.mostrar_fans_rgb !== false;
  $("#ctab-fans").hidden = !fans;
  if (!fans && controlTab === "fans") showControlTab("jogos");
  setRefresh(prefs.intervalo_ms);
  const show = new Set(prefs.cards_home || []);
  const grid = $(".metric-grid");
  let n = 0;
  grid.querySelectorAll(":scope > [data-card]").forEach((c) => {
    const on = show.has(c.dataset.card);
    c.hidden = !on;
    if (on) n++;
  });
  grid.style.setProperty("--cols", String(Math.max(1, n)));
}

async function loadPrefs() {
  try {
    const d = await api("/api/config/preferencias");
    prefs = d.preferencias;
    if (Array.isArray(d.intervalos_ms)) prefsMeta.intervalos_ms = d.intervalos_ms;
    if (Array.isArray(d.cards)) prefsMeta.cards = d.cards;
    applyPrefs();
    renderPrefs();
  } catch (e) { /* mantém o padrão */ }
}

function renderPrefs() {
  if (!prefs) return;
  $("#pref-int-now").textContent = "a cada " + num(prefs.intervalo_ms / 1000, prefs.intervalo_ms % 1000 ? 1 : 0) + " s";
  $("#pref-interval").innerHTML = prefsMeta.intervalos_ms.map((ms) =>
    `<button type="button" data-pref-int="${ms}" class="${ms === prefs.intervalo_ms ? "is-active" : ""}" aria-pressed="${ms === prefs.intervalo_ms}">${num(ms / 1000, ms % 1000 ? 1 : 0)} s</button>`).join("");
  const fans = prefs.mostrar_fans_rgb !== false;
  $("#pref-fans").checked = fans;
  $("#pref-tabs-now").textContent = fans ? "● FANS/RGB VISÍVEL" : "○ FANS/RGB OCULTA";
  $("#pref-cards-now").textContent = `${prefs.cards_home.length} de ${prefsMeta.cards.length}`;
  $("#pref-cards").innerHTML = prefsMeta.cards.map((c) =>
    `<label class="check"><input type="checkbox" data-pref-card="${escapeHtml(c)}" ${prefs.cards_home.includes(c) ? "checked" : ""}><span>${escapeHtml(CARD_LABEL[c] || c)}</span></label>`).join("");
}

async function savePrefs(next) {
  try {
    if (prefs && next.mostrar_fans_rgb === undefined) next = Object.assign({ mostrar_fans_rgb: prefs.mostrar_fans_rgb !== false }, next);
    const r = await api("/api/config/preferencias", { method: "PUT", body: next });
    prefs = r.preferencias;
    applyPrefs();
    say("#settings-status", "Preferências salvas", "ok", 2500);
  } catch (e) {
    say("#settings-status", e.message, "error", 6000);
  }
  renderPrefs();
}

/* ---------- Configurações: segurança ---------- */
async function loadSessions() {
  try {
    const d = await api("/api/sessoes");
    const items = Array.isArray(d.itens) ? d.itens : [];
    $("#sess-summary").textContent = items.length === 1 ? "1 aberta" : `${items.length} abertas`;
    $("#sess-list").innerHTML = items.map((it) => {
      const when = isNum(it.criada) ? new Date(it.criada * 1000).toLocaleString("pt-BR", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" }) : "antes do último reinício";
      return `<li data-state="${it.atual ? "normal" : "info"}"><b>${it.atual ? "● ESTE APARELHO" : "○ OUTRO"}</b><span>${escapeHtml(it.ip || "—")}</span><small>desde ${escapeHtml(when)}</small></li>`;
    }).join("") || '<li class="empty">Nenhuma sessão.</li>';
    $("#sess-end").disabled = items.length < 2;
  } catch (e) {
    $("#sess-summary").textContent = "✕ " + e.message;
  }
}

async function changePassword(ev) {
  ev.preventDefault();
  const atual = $("#pw-atual").value, nova = $("#pw-nova").value, nova2 = $("#pw-nova2").value;
  if (!atual || !nova) { say("#pw-status", "Preencha a senha atual e a nova", "error", 6000); return; }
  if (nova !== nova2) { say("#pw-status", "As duas senhas novas não são iguais", "error", 6000); return; }
  if (nova.length < 6) { say("#pw-status", "A nova senha precisa ter 6 caracteres ou mais", "error", 6000); return; }
  say("#pw-status", "Trocando…", "pending", 0);
  try {
    const r = await api("/api/senha", { method: "POST", body: { atual, nova }, timeout: 15000 });
    ["#pw-atual", "#pw-nova", "#pw-nova2"].forEach((k) => { $(k).value = ""; });
    say("#pw-status", `Senha trocada${r.sessoes_encerradas ? ` · ${r.sessoes_encerradas} outra(s) sessão(ões) encerrada(s)` : ""}`, "ok", 8000);
    loadSessions();
  } catch (e) {
    say("#pw-status", e.message, "error", 8000);
  }
}

/* ---------- Configurações: sistema ---------- */
async function loadSystem() {
  try {
    const s = await api("/api/sistema");
    $("#sys-host").textContent = s.computador || "--";
    kv("#sys-os", s.sistema || null);
    kv("#sys-cpu", s.cpu_nome ? s.cpu_nome.replace(/\(R\)|\(TM\)|CPU|Processor/gi, "").replace(/\s+/g, " ").trim() + (isNum(s.nucleos) ? ` · ${s.nucleos}C/${s.threads}T` : "") : null);
    $("#sys-cpu").title = s.cpu_nome || "";
    kv("#sys-gpu", s.gpu_nome || null);
    kv("#sys-ram", isNum(s.ram_total_gb) ? num(s.ram_total_gb, 1) + " GB" : null);
    const ips = Array.isArray(s.ips) ? s.ips : [];
    kv("#sys-ips", ips.length ? ips.map((i) => `${i.ip}:${s.porta}`).join(" · ") : null);
    $("#sys-ips").title = ips.map((i) => `${i.interface}: http://${i.ip}:${s.porta}`).join("\n");
    kv("#sys-port", isNum(s.porta) ? String(s.porta) : null);
    kv("#sys-boot", isNum(s.ligado_ha_s) ? formatUptime(s.ligado_ha_s) : null);
    kv("#sys-up", isNum(s.servidor_ha_s) ? formatUptime(s.servidor_ha_s) : null);
    $("#sys-version").textContent = `PAINEL v${s.versao_painel || "?"}${s.simulado ? " · TESTE" : ""}`;
  } catch (e) {
    say("#settings-status", e.message, "error", 6000);
  }
}

/* ---------- Configurações: limpar registro ---------- */
async function clearLogs() {
  const dias = Number($("#logs-clear-days").value);
  try {
    const n = await api("/api/logs/nonce", { method: "POST", body: { dias } });
    const r = await api("/api/logs/limpar", { method: "POST", body: { dias, nonce: n.nonce } });
    say("#settings-status", `${r.removidas} registro(s) apagado(s)`, "ok");
    loadLogs();
  } catch (e) {
    say("#settings-status", e.message, "error", 6000);
  }
}

function setupV5() {
  $$("[data-ctab]").forEach((b) => b.addEventListener("click", () => showControlTab(b.dataset.ctab)));
  $$("[data-gtab]").forEach((b) => b.addEventListener("click", () => showGameTab(b.dataset.gtab)));
  $("#open-reload").addEventListener("click", () => { $("#open-list").dataset.key = ""; loadOpen(); });

  // jogos: filtro por loja, adicionar e editar
  $("#games-panel").addEventListener("click", (ev) => {
    const f = ev.target.closest("[data-origin-filter]");
    if (f) { originFilter = f.dataset.originFilter; renderShortcuts(); return; }
    if (ev.target.closest("#game-add")) { openGameModal("add"); return; }
    const e = ev.target.closest("[data-edit-game]");
    if (e) openGameModal("edit", e.dataset.editGame);
  });
  $("#game-modal-close").addEventListener("click", closeGameModal);
  $("#game-modal").addEventListener("click", (ev) => { if (ev.target.id === "game-modal") closeGameModal(); });
  document.addEventListener("keydown", (ev) => { if (ev.key === "Escape" && !$("#game-modal").hidden) closeGameModal(); });
  $("#game-path-form").addEventListener("submit", addGamePath);
  $("#game-pick").addEventListener("click", pickOnPc);
  $("#game-modal-edit").addEventListener("submit", saveGameName);
  $("#game-remove").addEventListener("click", removeGame);

  // Modo Jogar
  $("#plan-buttons").addEventListener("click", (ev) => {
    const b = ev.target.closest("[data-plan]");
    if (!b || b.classList.contains("is-active")) return;
    gamePost("/api/jogar/plano", { guid: b.dataset.plan }, (r) => `Plano de energia: ${r.nome}`);
  });
  $("#prio-buttons").addEventListener("click", (ev) => {
    const b = ev.target.closest("[data-prio]");
    const fg = gameData && gameData.primeiro_plano;
    if (!b || b.disabled || !fg) return;
    gamePost("/api/jogar/prioridade", { pid: fg.pid, criado: fg.criado, nivel: b.dataset.prio }, (r) => `${r.nome}: prioridade ${b.textContent}`);
  });
  $("#mode-button").addEventListener("click", () => {
    const g = gameData || {};
    const on = !(g.modo && g.modo.ativo);
    const fg = g.primeiro_plano;
    if (on && !fg) return;
    gamePost("/api/jogar/modo", on ? { ativar: true, pid: fg.pid, criado: fg.criado } : { ativar: false },
      (r) => (on ? "Modo jogo: " : "Revertido: ") + (r.feito || []).join(" · "));
  });
  $("#free-reload").addEventListener("click", loadFree);
  $("#free-list").addEventListener("change", (ev) => {
    const b = ev.target.closest("input[data-free]");
    if (!b) return;
    if (b.checked) freeChecked.add(b.dataset.free); else freeChecked.delete(b.dataset.free);
    updateFree();
  });
  setupHold($("#free-run"), { ms: HOLD_MS, onDone: runFree, status: "#game-status" });

  // Configurações
  setupHold($("#cfg-energia-on"), { ms: HOLD_MS, onDone: () => setPanel("energia_habilitada", true), status: "#settings-status" });
  $("#cfg-energia-off").addEventListener("click", () => setPanel("energia_habilitada", false));
  $("#cfg-atraso").addEventListener("change", (ev) => setPanel("energia_atraso_segundos", Number(ev.target.value)));
  $("#cfg-fechar-btn").addEventListener("click", () => setPanel("fechar_programas_habilitado", !(panelCfg && panelCfg.fechar_programas_habilitado)));
  $("#cfg-ping-form").addEventListener("submit", (ev) => {
    ev.preventDefault();
    const v = $("#cfg-ping").value.trim();
    if (!/^[A-Za-z0-9.:-]{1,253}$/.test(v) || v.startsWith("-")) { say("#settings-status", "Endereço inválido (ex.: 8.8.8.8 ou 192.168.0.1)", "error", 6000); return; }
    setPanel("ping_alvo", v);
  });
  $("#cfg-ping-int").addEventListener("change", (ev) => setPanel("ping_intervalo_segundos", Number(ev.target.value)));
  $("#pref-interval").addEventListener("click", (ev) => {
    const b = ev.target.closest("[data-pref-int]");
    if (b && prefs) savePrefs({ intervalo_ms: Number(b.dataset.prefInt), cards_home: prefs.cards_home });
  });
  $("#pref-cards").addEventListener("change", () => {
    const cards = [...$$("#pref-cards input:checked")].map((i) => i.dataset.prefCard);
    if (!cards.length) { say("#settings-status", "Deixe pelo menos um cartão", "warning", 4000); renderPrefs(); return; }
    if (prefs) savePrefs({ intervalo_ms: prefs.intervalo_ms, cards_home: cards });
  });
  $("#pw-form").addEventListener("submit", changePassword);
  $("#sess-end").addEventListener("click", async () => {
    try {
      const r = await api("/api/sessoes/encerrar-outras", { method: "POST" });
      say("#settings-status", `${r.encerradas} sessão(ões) encerrada(s)`, "ok");
    } catch (e) { say("#settings-status", e.message, "error", 6000); }
    loadSessions();
  });
  setupHold($("#logs-clear"), { ms: 1000, onDone: clearLogs, status: "#settings-status" });
  loadPrefs();
}

/* =====================================================================
   v6 — trocar janela (TELAS), ajudas, ventoinhas/RGB, avisos rápidos
   ===================================================================== */
let toastTimer = 0;
function toast(text, st = "ok", ms = 3500) {
  let el = $("#toast");
  if (!el) { el = document.createElement("p"); el.id = "toast"; el.className = "toast hud"; el.setAttribute("role", "status"); document.body.append(el); }
  el.textContent = text;
  el.dataset.state = st;
  el.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { el.hidden = true; }, ms);
}

/* Traz uma janela para a frente no PC (pid + criado validados no servidor). */
async function showWindow(p, where) {
  const r = await api("/api/abertos/mostrar", { method: "POST", body: { pid: p.pid, criado: p.criado, hwnd: p.hwnd === undefined ? null : p.hwnd }, timeout: 12000 });
  const txt = `${r.nome || p.nome} na frente do PC${r.minimizou ? " (jogo em tela cheia minimizado)" : ""}`;
  if (where) say(where, txt, "ok", 4000);
  return txt;
}

async function showFromRow(li) {
  if (!li || li.classList.contains("is-busy")) return;
  const p = (openData && openData.itens || []).find((x) => String(x.pid) === li.dataset.pid);
  if (!p) return;
  li.classList.add("is-busy", "is-showing");
  say("#control-status", `Trazendo ${p.nome} para a frente…`, "pending", 0);
  try { await showWindow(p, "#control-status"); }
  catch (e) { say("#control-status", e.message, "error", 8000); }
  finally { li.classList.remove("is-busy", "is-showing"); $("#open-list").dataset.key = ""; loadOpen(); }
}

/* Gaveta TELAS */
let switchData = null, switchBusy = false;
async function loadSwitch() {
  if (switchBusy) return;
  switchBusy = true;
  try { switchData = await api("/api/abertos"); stamp("#switch-upd"); renderSwitch(); }
  catch (e) { $("#switch-summary").textContent = "✕ " + e.message; }
  finally { switchBusy = false; }
}
function renderSwitch() {
  const d = switchData || {};
  const list = $("#switch-list");
  const items = Array.isArray(d.itens) ? d.itens : [];
  if (!d.suportado) {
    $("#switch-summary").textContent = "○ Só no Windows";
    list.innerHTML = '<p class="empty">○ Trocar de janela só funciona com o servidor rodando no Windows.</p>';
    return;
  }
  $("#switch-summary").textContent = items.length === 1 ? "1 app aberto" : `${items.length} apps abertos`;
  if (list.querySelector(".is-busy")) return;
  const key = items.map((p) => p.pid + ":" + (p.frente ? 1 : 0)).join(",");
  if (list.dataset.key === key) return;
  list.dataset.key = key;
  list.innerHTML = items.length ? items.map((p) => {
    const title = (p.titulos || [])[0] || "";
    return `<button type="button" class="sw-item${p.frente ? " is-front" : ""}" data-sw-pid="${escapeHtml(p.pid)}" title="${escapeHtml(title || p.nome)}">
      <span class="ph">${escapeHtml(initials(p.nome))}<img class="pico" src="/api/abertos/${encodeURIComponent(p.pid)}/icone?criado=${encodeURIComponent(p.criado)}" alt="" loading="lazy" decoding="async"></span>
      <span class="sw-txt"><b>${escapeHtml(p.nome)}</b><small>${p.frente ? "● NA FRENTE" : escapeHtml(title)}</small></span></button>`;
  }).join("") : '<p class="empty">Nenhum programa com janela aberta no PC.</p>';
}
/* v13.5: cartões por tela — o que passa em cada tela, onde o som sai, qual microfone escuta */
let scrData = null, scrBusy = false, scrHold = 0;
async function loadScreens() {
  if (scrBusy || Date.now() < scrHold) return;
  scrBusy = true;
  try { scrData = await api("/api/telas", { timeout: 12000 }); renderScreens(); }
  catch (e) { $("#screens").innerHTML = `<p class="empty">✕ ${escapeHtml(e.message)}</p>`; }
  finally { scrBusy = false; }
}
function scrOptions(list, cur, padrao) {
  const has = list.some((o) => o.id === cur);
  return `<option value="">${padrao}</option>` + list.map((o) => `<option value="${escapeHtml(o.id)}"${o.id === cur ? " selected" : ""}>${escapeHtml(outSplit(o.nome)[0])}</option>`).join("")
    + (cur && !has ? `<option value="${escapeHtml(cur)}" selected>(aparelho desligado)</option>` : "");
}
function renderScreens() {
  const box = $("#screens");
  const d = scrData || {};
  if (!d.suportado) { box.innerHTML = '<p class="empty">○ Só funciona com o servidor no Windows.</p>'; return; }
  if (box.querySelector("select:focus, .is-busy")) return;
  const key = JSON.stringify([d.monitores, d.programas, d.saidas, d.entradas]);
  if (box.dataset.key === key) return;
  box.dataset.key = key;
  const ms = d.monitores || [], ps = d.programas || [];
  const semAudio = d.audio_disponivel === false;
  box.innerHTML = ms.map((m) => {
    const aqui = ps.filter((p) => p.monitor === m.numero);
    const outros = ps.filter((p) => p.monitor !== m.numero);
    const rows = aqui.length ? aqui.map((p) => `<li data-pid="${escapeHtml(p.pid)}" title="${escapeHtml(p.titulo || p.nome)}">
        <span class="ph">${escapeHtml(initials(p.nome))}<img class="pico" src="/api/abertos/${encodeURIComponent(p.pid)}/icone?criado=${encodeURIComponent(p.criado)}" alt="" loading="lazy" decoding="async"></span>
        <b>${escapeHtml(p.nome)}${p.frente ? ' <em class="scr-front">● NA FRENTE</em>' : ""}</b>
        <small class="scr-snd">${p.com_som || p.saida ? "🔊 " + escapeHtml(p.saida ? ((d.saidas || []).find((o) => o.id === p.saida) || { nome: "aparelho desligado" }).nome.replace(/\s*\(.*\)\s*$/, "") : "padrão do PC") : ""}</small>
        ${ms.filter((o) => o.numero !== m.numero).map((o) => `<button type="button" class="mini-btn scr-move" data-scr-move="${o.numero}" title="Levar ${escapeHtml(p.nome)} para a tela ${o.numero} (${escapeHtml(o.rotulo)})">→ TELA ${o.numero}</button>`).join("")}
      </li>`).join("") : '<li class="empty">Nada aberto nesta tela.</li>';
    return `<section class="scr-card hud" data-tela="${m.numero}">
      <header><b>TELA ${m.numero}</b><span>${escapeHtml(m.rotulo)}${m.principal ? " · principal" : ""}</span></header>
      <ul class="scr-progs">${rows}</ul>
      ${outros.length ? `<select class="mini-select scr-bring" data-scr-bring="${m.numero}" aria-label="Trazer um programa para a tela ${m.numero}"><option value="">＋ Passar outro programa nesta tela…</option>${outros.map((p) => `<option value="${escapeHtml(p.pid)}">${escapeHtml(p.nome)}</option>`).join("")}</select>` : ""}
    </section>`;
  }).join("") + (semAudio ? `<p class="empty">○ Som por programa indisponível: ${escapeHtml(d.audio_motivo || "")}</p>` : "")
    + '<p class="scr-note">Onde cada programa toca se escolhe na aba ÁUDIO (CADA PROGRAMA).</p>';
}
async function screenMove(pid, tela, el) {
  const p = (scrData && scrData.programas || []).find((x) => String(x.pid) === String(pid));
  if (!p) return;
  if (el) el.classList.add("is-busy");
  scrHold = Date.now() + 1500;
  say("#switch-status", `Levando ${p.nome} para a tela ${tela}…`, "pending", 0);
  try {
    await api("/api/telas/mover", { method: "POST", body: { pid: p.pid, criado: p.criado, hwnd: p.hwnd === undefined ? null : p.hwnd, tela: Number(tela) }, timeout: 12000 });
    say("#switch-status", `${p.nome} agora passa na tela ${tela}`, "ok", 4000);
  } catch (e) { say("#switch-status", e.message, "error", 8000); }
  if (el) el.classList.remove("is-busy");
  scrHold = 0;
  $("#screens").dataset.key = "";
  setTimeout(loadScreens, 300);
}
async function screenAudio(pid, k, id, el) {
  const p = (scrData && scrData.programas || []).find((x) => String(x.pid) === String(pid));
  if (!p || !p.exe) return;
  el.disabled = true;
  scrHold = Date.now() + 2500;
  try {
    const r = await api(k === "saida" ? "/api/audio/app-saida" : "/api/audio/app-entrada", { method: "PUT", body: { exe: p.exe, id: id || null }, timeout: 12000 });
    const quando = id && !r.aplicado_agora ? " (vale quando ele tocar som)" : "";
    say("#switch-status", k === "saida" ? (id ? `Som de ${p.nome}: ${outSplit(r.nome)[0]}${quando}` : `Som de ${p.nome}: padrão do PC`)
      : (id ? `${p.nome} escuta: ${outSplit(r.nome)[0]}${quando}` : `${p.nome} escuta o microfone padrão`), "ok", 6000);
  } catch (e) { say("#switch-status", e.message, "error", 8000); }
  el.disabled = false;
  scrHold = 0;
  $("#screens").dataset.key = "";
  loadScreens();
}
function setupScreens() {
  const box = $("#screens");
  box.addEventListener("click", (ev) => {
    const b = ev.target.closest("[data-scr-move]");
    if (b) screenMove(b.closest("li").dataset.pid, b.dataset.scrMove, b);
  });
  box.addEventListener("change", (ev) => {
    const s = ev.target;
    if (s.dataset.scrBring) { if (s.value) screenMove(s.value, s.dataset.scrBring, s); return; }
    if (s.dataset.scrK) screenAudio(s.closest("li").dataset.pid, s.dataset.scrK, s.value, s);
  });
}

function openSwitch() {
  $("#switch-drawer").hidden = false;
  $("#screens").dataset.key = "";
  loadScreens();
  loadMap();
  $("#switch-list").dataset.key = "";
  if (switchData) renderSwitch(); else $("#switch-list").innerHTML = '<p class="empty">… Lendo janelas do PC</p>';
  loadSwitch();
}
function closeSwitch() { $("#switch-drawer").hidden = true; say("#switch-status", "", "ok", 1); }
async function switchTo(btn) {
  const p = (switchData && switchData.itens || []).find((x) => String(x.pid) === btn.dataset.swPid);
  if (!p || btn.classList.contains("is-busy")) return;
  btn.classList.add("is-busy");
  say("#switch-status", `Trazendo ${p.nome}…`, "pending", 0);
  try {
    const t = await showWindow(p);
    say("#switch-status", t, "ok", 3000);
    toast("✓ " + t);
    setTimeout(closeSwitch, 500);
  } catch (e) {
    say("#switch-status", e.message, "error", 8000);
  } finally {
    btn.classList.remove("is-busy");
    $("#switch-list").dataset.key = "";
    setTimeout(loadSwitch, 700);
  }
}

/* Atualização automática + "atualizado às" (hora do celular) */
function stamp(sel) {
  const el = $(sel);
  if (!el) return;
  const d = new Date();
  el.dateTime = d.toISOString();
  el.textContent = d.toLocaleTimeString("pt-BR", { hour: "2-digit", minute: "2-digit", second: "2-digit" });
  el.title = "Última atualização";
}
const AUTO = [
  { when: () => document.body.dataset.currentView === "audio", every: 3000, run: () => loadOutputs() },
  { when: () => document.body.dataset.currentView === "audio", every: 5000, run: () => loadInputs() },
  { when: () => document.body.dataset.currentView === "control" && controlTab === "abertos", every: 3000, run: () => loadOpen() },
  { when: () => document.body.dataset.currentView === "control" && controlTab === "fans", every: 4000, run: () => loadFans(true) },
  { when: () => !$("#switch-drawer").hidden, every: 3000, run: () => loadSwitch() },
  { when: () => !$("#switch-drawer").hidden, every: 4000, run: () => loadScreens() },
  { when: () => !$("#switch-drawer").hidden || document.body.dataset.currentView === "audio", every: 4000, run: () => loadMap() },
  { when: () => (document.body.dataset.currentView === "control" && controlTab === "jogos") || document.body.dataset.currentView === "game", every: 30000, run: () => loadShortcuts(true) },
];
function autoTick() {
  if (document.hidden || document.body.classList.contains("is-offline")) return;
  const now = Date.now();
  AUTO.forEach((a) => {
    if (!a.when()) { a.last = 0; return; }
    if (!a.last) { a.last = now; return; }          // a tela acabou de abrir: o viewOpened já carregou
    if (now - a.last >= a.every) { a.last = now; a.run(); }
  });
}
async function rescanGames() {
  const b = $("#games-reload");
  b.disabled = true; b.classList.add("is-busy");
  say("#control-status", "Procurando jogos nas bibliotecas…", "pending", 0);
  try {
    const before = shortcuts ? allGames(shortcuts) : null;
    const n0 = before ? before.st.length + before.det.length + before.man.length : 0;
    shortcuts = await api("/api/jogos/atualizar", { method: "POST", timeout: 20000 });
    shortcutsAt = Date.now();
    stamp("#games-upd");
    renderShortcuts();
    const a = allGames(shortcuts);
    const n = a.st.length + a.det.length + a.man.length;
    say("#control-status", n > n0 ? `✓ ${n - n0} jogo(s) novo(s) encontrado(s)` : `Lista de jogos atualizada (${n})`, "ok", 5000);
  } catch (e) {
    say("#control-status", e.message, "error", 8000);
  } finally { b.disabled = false; b.classList.remove("is-busy"); }
}

/* Ventoinhas e RGB */
let fansData = null, rgbData = null, rgbDev = null, fansBusy = false;
const RGB_COLORS = ["#ff2a2a", "#ff8a00", "#ffd400", "#2bff6a", "#00e5ff", "#1f6bff", "#a64dff", "#ff3fb4", "#ffffff"];
let rgbColor = "#00e5ff";
async function loadFans(withRgb = true, force = false) {
  if (fansBusy) return;
  fansBusy = true;
  try {
    const [f, r] = await Promise.all([api("/api/ventoinhas" + (force ? "?forcar=1" : ""), { timeout: 10000 }), withRgb || !rgbData ? api("/api/rgb", { timeout: 8000 }) : Promise.resolve(rgbData)]);
    fansData = f; rgbData = r;
    stamp("#fans-upd");
    if (withRgb) stamp("#rgb-upd");
    renderFans(); renderRgb();
  } catch (e) {
    $("#fans-summary").textContent = "✕ " + e.message;
  } finally { fansBusy = false; }
}
function renderFans() {
  const d = fansData || {};
  const items = Array.isArray(d.itens) ? d.itens : [];
  $("#fans-panel").dataset.state = items.length ? "info" : "unavailable";
  $("#fans-summary").textContent = items.length ? `● ${items.length} leitura${items.length > 1 ? "s" : ""}` : "○ Nenhum sensor";
  $("#fans-summary").title = (d.fontes || []).join(" + ");
  $("#fans-list").innerHTML = items.length ? items.map((f) => {
    const pct = isNum(f.percentual) ? f.percentual : null;
    return `<li data-state="info"><span class="fan-k"><svg class="ico"><use href="#i-fan"/></svg><b>${escapeHtml(f.nome)}</b><small>${escapeHtml(f.grupo || "")} · ${escapeHtml(f.fonte)}</small></span>
      <strong class="${isNum(f.rpm) ? "" : "is-na"}">${isNum(f.rpm) ? num(f.rpm) + " <i>RPM</i>" : "RPM indisponível"}</strong>
      <span class="fan-bar" title="${pct === null ? "Porcentagem indisponível" : pct + "%"}"><i style="--w:${pct === null ? 0 : pct}%"></i><em>${pct === null ? "—" : pct + "%"}</em></span></li>`;
  }).join("") : `<li class="empty">○ Nenhum controlador detectado.<br><small>Para ver o RPM das ventoinhas da placa-mãe, abra o <b>LibreHardwareMonitor</b> no PC (fica na bandeja). A ventoinha da placa de vídeo aparece com o <b>nvidia-smi</b> (driver NVIDIA) ou o <b>MSI Afterburner</b>.</small></li>`;
  const c = d.controle || {};
  $("#fans-note").textContent = "🔒 " + (c.motivo || "Só leitura");
}
function renderRgb() {
  const d = rgbData || {};
  const devs = Array.isArray(d.dispositivos) ? d.dispositivos : [];
  const ok = d.disponivel && devs.length;
  $("#rgb-panel").dataset.state = ok ? "info" : "unavailable";
  $("#rgb-summary").textContent = d.disponivel ? (devs.length ? `● ${devs.length} dispositivo${devs.length > 1 ? "s" : ""}` : "○ Nenhum dispositivo") : "○ OpenRGB não encontrado";
  $("#rgb-ctl").hidden = !ok;
  $("#rgb-devs").hidden = !ok;
  const em = $("#rgb-empty");
  em.hidden = !!ok;
  if (!ok) {
    em.innerHTML = d.disponivel
      ? "○ O OpenRGB está aberto, mas não achou nenhum dispositivo. Rode o OpenRGB como administrador e veja se ele mostra suas peças."
      : `○ Nenhum controlador detectado.<br><small>Instale o <b>OpenRGB</b> (openrgb.org), abra e ligue <b>SDK Server › Start Server</b> (porta 6742). Ele precisa ficar aberto. O Rannov só conecta em 127.0.0.1 (este PC).</small>`;
    return;
  }
  if (rgbDev === null || !devs.some((x) => x.indice === rgbDev)) rgbDev = devs[0].indice;
  $("#rgb-devs").innerHTML = devs.map((x) => `<button type="button" data-rgb-dev="${x.indice}" class="${x.indice === rgbDev ? "is-active" : ""}" aria-pressed="${x.indice === rgbDev}" title="${escapeHtml(x.fabricante + " " + x.nome)}"><i class="sw" style="--c:${/^#[0-9a-f]{6}$/i.test(x.cor || "") ? x.cor : "#334"}"></i><b>${escapeHtml(x.nome)}</b><small>${escapeHtml(x.tipo)} · ${x.leds} LEDs</small></button>`).join("");
  const dev = devs.find((x) => x.indice === rgbDev);
  $("#rgb-mode").innerHTML = '<option value="">EFEITO…</option>' + (dev.modos || []).map((m) => `<option value="${m.indice}"${m.indice === dev.modo_ativo ? " selected" : ""}>${escapeHtml(m.nome)}${m.indice === dev.modo_ativo ? " ●" : ""}</option>`).join("");
  $("#rgb-swatches").innerHTML = RGB_COLORS.map((c) => `<button type="button" data-rgb-color="${c}" class="${c === rgbColor ? "is-active" : ""}" style="--c:${c}" aria-label="Cor ${c}"></button>`).join("")
    + `<label class="rgb-custom" title="Outra cor"><input type="color" id="rgb-pick" value="${rgbColor}" aria-label="Escolher outra cor"></label>`;
}
async function rgbPost(path, body, okText) {
  say("#control-status", "Enviando para o OpenRGB…", "pending", 0);
  try {
    const r = await api(path, { method: "POST", body, timeout: 8000 });
    say("#control-status", okText(r), "ok", 4000);
  } catch (e) { say("#control-status", e.message, "error", 8000); }
  setTimeout(() => loadFans(true), 400);
}

function setupV6() {
  // tocar dá retorno visual no iPhone (:active só funciona com um ouvinte de toque)
  document.addEventListener("touchstart", () => {}, { passive: true });
  // TELAS
  document.addEventListener("click", (ev) => { if (ev.target.closest("[data-switch-open]")) openSwitch(); });
  $("#switch-close").addEventListener("click", closeSwitch);
  $("#switch-drawer").addEventListener("click", (ev) => {
    if (ev.target.id === "switch-drawer") { closeSwitch(); return; }
    const b = ev.target.closest("[data-sw-pid]");
    if (b) switchTo(b);
  });
  document.addEventListener("keydown", (ev) => { if (ev.key === "Escape" && !$("#switch-drawer").hidden) closeSwitch(); });
  // Abertos: MOSTRAR / tocar no nome
  $("#open-list").addEventListener("click", (ev) => {
    const b = ev.target.closest("[data-show]");
    if (b) showFromRow(b.closest("li"));
  });
  // Energia: ATIVAR leva direto ao botão em Configurações > Painel
  $("#power-enable").addEventListener("click", () => {
    showView("settings");
    showSubtab("panel");
    const card = $("#cfg-power-card");
    card.classList.remove("is-flash");
    void card.offsetWidth;
    card.classList.add("is-flash");
    setTimeout(() => card.classList.remove("is-flash"), 3200);
    say("#settings-status", "Segure SEGURE P/ ATIVAR por 1,5 s para ligar as ações de energia", "warning", 7000);
    const on = $("#cfg-energia-on");
    if (on && !on.hidden) on.focus({ preventScroll: true });
  });
  // ajudas ⓘ (abre uma de cada vez; toque fora fecha)
  document.addEventListener("click", (ev) => {
    const b = ev.target.closest("[data-help]");
    $$("[data-help]").forEach((x) => {
      const open = x === b && x.getAttribute("aria-expanded") !== "true";
      x.setAttribute("aria-expanded", open ? "true" : "false");
      const pop = $(`[data-help-pop="${x.dataset.help}"]`);
      if (pop) pop.hidden = !open;
    });
  });
  // busca de jogos
  $("#game-search").addEventListener("input", () => renderShortcuts());
  // ventoinhas / RGB
  $("#rgb-reload").addEventListener("click", () => loadFans(true, true));
  $("#fans-reload").addEventListener("click", () => loadFans(true, true));
  $("#switch-reload").addEventListener("click", () => { $("#switch-list").dataset.key = ""; loadSwitch(); });
  $("#out-reload").addEventListener("click", () => { outHoldUntil = 0; $("#out-list").dataset.key = ""; loadOutputs(true); });
  $("#games-reload").addEventListener("click", rescanGames);
  // atualização automática enquanto a tela está visível
  setInterval(autoTick, 1000);
  $("#rgb-panel").addEventListener("click", (ev) => {
    const d = ev.target.closest("[data-rgb-dev]");
    if (d) { rgbDev = Number(d.dataset.rgbDev); renderRgb(); return; }
    const c = ev.target.closest("[data-rgb-color]");
    if (c) { rgbColor = c.dataset.rgbColor; renderRgb(); }
  });
  $("#rgb-panel").addEventListener("input", (ev) => {
    if (ev.target.id === "rgb-pick") { rgbColor = ev.target.value; $$("[data-rgb-color]").forEach((x) => x.classList.toggle("is-active", x.dataset.rgbColor === rgbColor)); }
    if (ev.target.id === "rgb-bright") $("#rgb-bright-v").textContent = ev.target.value + "%";
  });
  $("#rgb-apply").addEventListener("click", () => rgbPost("/api/rgb/cor", { dispositivo: rgbDev, cor: rgbColor, brilho: Number($("#rgb-bright").value) },
    (r) => `${r.nome}: cor ${rgbColor} a ${$("#rgb-bright").value}%`));
  $("#rgb-off").addEventListener("click", () => rgbPost("/api/rgb/desligar", { dispositivo: rgbDev }, (r) => `${r.nome}: LEDs apagados`));
  $("#rgb-mode").addEventListener("change", (ev) => {
    if (ev.target.value === "") return;
    rgbPost("/api/rgb/modo", { dispositivo: rgbDev, modo: Number(ev.target.value) }, (r) => `Efeito: ${r.nome}`);
  });
  // preferência da aba
  $("#pref-fans").addEventListener("change", (ev) => {
    if (prefs) savePrefs({ intervalo_ms: prefs.intervalo_ms, cards_home: prefs.cards_home, mostrar_fans_rgb: ev.target.checked });
  });
}

/* ---------- relógio ---------- */
function clock() {
  const d = new Date();
  const pad = (n) => String(n).padStart(2, "0");
  const hh = pad(d.getHours()), mm = pad(d.getMinutes()), ss = pad(d.getSeconds());
  const t = $("#clock-time");
  t.textContent = `${hh}:${mm}`;
  const sec = document.createElement("small");
  sec.textContent = ":" + ss;
  t.append(sec);
  $("#clock-date").textContent = d.toLocaleDateString("pt-BR", { weekday: "short", day: "2-digit", month: "short" }).replace(/\./g, "");
}

$("#history-size").textContent = HISTORY_SIZE;
setupV4();
setupV5();
setupOutputs();
setupInputs();
setupScreens();

// v13.9: copiar que funciona também em http no iPhone (navigator.clipboard só existe em https)
async function copyText(t) {
  try { if (navigator.clipboard && window.isSecureContext) { await navigator.clipboard.writeText(t); return true; } } catch (err) { /* cai no outro jeito */ }
  const ta = document.createElement("textarea");
  ta.value = t; ta.setAttribute("readonly", ""); ta.style.cssText = "position:fixed;top:0;left:0;opacity:0;font-size:16px";
  document.body.append(ta);
  ta.focus(); ta.select(); ta.setSelectionRange(0, t.length);
  let ok = false;
  try { ok = document.execCommand("copy"); } catch (err) { ok = false; }
  ta.remove();
  return ok;
}
const isIOS = () => /iPhone|iPad|iPod/.test(navigator.userAgent) || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
const isSafari = () => isIOS() && !/CriOS|FxiOS|EdgiOS|Brave|OPiOS|GSA/.test(navigator.userAgent) && !!navigator.vendor && navigator.vendor.includes("Apple") && !navigator.brave;

// ===== v13.7 CONECTAR CELULAR (QR de convite, compartilhar, celular como mouse) =====
const phoneState = { dest: "/", link: "" };
const isTouchPhone = () => matchMedia("(pointer: coarse)").matches && innerWidth < 900;
async function loadPhone() {
  const qr = $("#phone-qr");
  qr.innerHTML = '<p class="empty">… gerando</p>';
  $("#phone-status").textContent = "";
  try {
    const d = await api(`/api/conectar?ir=${encodeURIComponent(phoneState.dest)}`);
    phoneState.link = d.link_convite;
    $("#phone-mouse-here").href = d.mouse_seguro || "/mouse";
    qr.innerHTML = d.qr_convite;          // SVG gerado pelo próprio servidor
    $("#phone-min").textContent = d.validade_min;
    if (d.qr_certificado) $("#phone-cert-qr").innerHTML = d.qr_certificado;
    $("#phone-how").textContent = phoneState.dest === "/mouse"
      ? "Aponte a câmera do celular para o QR: abre direto o touchpad (mouse, teclado, 🎤 mandar áudio, copiar e colar)."
      : "Abra a câmera do celular e aponte para o QR code. Entra direto, sem senha.";
    const ul = $("#phone-addrs");
    ul.innerHTML = "";
    d.enderecos.forEach((e) => { const li = document.createElement("li"); li.textContent = e; ul.append(li); });
  } catch (err) {
    qr.innerHTML = "";
    $("#phone-status").textContent = "Não consegui gerar: " + err.message;
  }
}
function openPhone() {
  $("#phone-modal").hidden = false;
  $("#phone-mouse-here").hidden = !isTouchPhone();
  $("#phone-ios").hidden = !(isIOS() && !isSafari());
  loadPhone();
}
function setupPhone() {
  document.querySelectorAll("[data-phone-open]").forEach((b) => b.addEventListener("click", openPhone));
  $("#phone-close").addEventListener("click", () => { $("#phone-modal").hidden = true; });
  $("#phone-modal").addEventListener("click", (ev) => { if (ev.target.id === "phone-modal") ev.currentTarget.hidden = true; });
  document.querySelectorAll("[data-phone-dest]").forEach((b) => b.addEventListener("click", () => {
    document.querySelectorAll("[data-phone-dest]").forEach((x) => x.classList.toggle("is-on", x === b));
    phoneState.dest = b.dataset.phoneDest;
    loadPhone();
  }));
  $("#phone-new").addEventListener("click", loadPhone);
  $("#phone-safari").addEventListener("click", async () => {
    // convite novo para o PAINEL, aberto no Safari (esquema x-safari-http do iOS 17+)
    try {
      const d = await api("/api/conectar?ir=/");
      location.href = d.link_convite.replace(/^http:\/\//, "x-safari-http://").replace(/^https:\/\//, "x-safari-https://");
      setTimeout(() => { $("#phone-status").textContent = "Se o Safari não abriu: abra o Safari e digite luther.local:8765"; }, 1500);
    } catch (err) { $("#phone-status").textContent = "Falhou: " + err.message; }
  });
  $("#phone-copy").addEventListener("click", async () => {
    const ok = await copyText(phoneState.link);
    $("#phone-status").textContent = ok ? "Link copiado. Vale uma vez só." : "Segure o link para copiar: " + phoneState.link;
  });
  $("#phone-share").addEventListener("click", async () => {
    const texto = phoneState.dest === "/mouse" ? "Usar o celular como mouse do PC" : "Abrir o painel RANNOV";
    if (navigator.share) {
      try { await navigator.share({ title: "RANNOV CONTROL", text: texto, url: phoneState.link }); } catch (err) { /* cancelado */ }
    } else {
      location.href = "https://wa.me/?text=" + encodeURIComponent(texto + ": " + phoneState.link);
    }
  });
}
setupPhone();

// ===== v13.9 REFORÇO DO FONE (Equalizer APO) =====
const BOOST_STEPS = [0, 3, 6, 9, 12, 15];
function renderBoost(d) {
  const box = $("#audio-boost");
  box.hidden = !d.instalado;
  if (!d.instalado) return;
  const ul = $("#boost-list");
  ul.innerHTML = "";
  BOOST_STEPS.forEach((db) => {
    const b = document.createElement("button");
    b.type = "button"; b.className = "chip boost-chip"; b.setAttribute("role", "radio");
    const on = Math.abs(d.db - db) < 1.5;
    b.setAttribute("aria-checked", on ? "true" : "false");
    if (on) b.classList.add("is-on");
    b.textContent = db === 0 ? "NORMAL" : `+${db} dB`;
    b.addEventListener("click", () => setBoost(db));
    ul.append(b);
  });
}
async function loadBoost() { try { renderBoost(await api("/api/audio/reforco")); } catch (err) { /* sem APO */ } }
async function setBoost(db) {
  try { renderBoost(await api("/api/audio/reforco", { method: "POST", body: { db } })); toast?.(`Reforço do fone: ${db ? "+" + db + " dB" : "normal"}`); }
  catch (err) { toast?.("Não consegui mudar o reforço: " + err.message); }
}
loadBoost();
document.querySelectorAll('[data-view-target="audio"]').forEach((b) => b.addEventListener("click", loadBoost));
$("#leve-btn").addEventListener("click", () => setModoLeve(!leveOn));
$("#leve-off").addEventListener("click", () => setModoLeve(false));
api("/api/modo-leve").then((r) => handleModoLeve(!!r.ligado)).catch(() => {});
setupV6();
clock();
loadLimits();
refresh();
setInterval(clock, 1000);
refreshTimer = setInterval(refresh, refreshMs);
document.addEventListener("visibilitychange", () => { if (!document.hidden) refresh(); });
