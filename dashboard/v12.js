/* RANNOV CONTROL — v12: aba ROTINA (cérebro nuvem/local, cuidador 24h, despertadores, timers, notas, modos e rotinas,
   integrações, pastas e sites), cartão "Ativação e voz do dono" na aba ÍRIS, avisos da Íris (toasts),
   selo do cérebro no chat e botão EXPLICAR na tela do PC.
 * Depende das funções globais do app.js / luther.js ($, $$, api, say, toast, escapeHtml, setupHold, showSubtab, askLuther…).
 * Nada sensível fica no navegador (nem senha, nem chave, nem voz). */
"use strict";

const V12 = { busy: false, lastAviso: null, locTimer: 0, cfgCu: null };
const ST = "#settings-status";
const esc = (s) => escapeHtml(String(s == null ? "" : s));
const segOn = (box, attr, val) => $$(`${box} [data-${attr}]`).forEach((b) => { const on = b.dataset[attr] === val; b.classList.toggle("is-active", on); b.setAttribute("aria-pressed", on ? "true" : "false"); });
const DIAS = ["seg", "ter", "qua", "qui", "sex", "sáb", "dom"];
const hm = (s) => { s = Math.max(0, Math.round(s)); const m = Math.floor(s / 60), x = s % 60; return m >= 60 ? `${Math.floor(m / 60)}h${String(m % 60).padStart(2, "0")}` : `${m}:${String(x).padStart(2, "0")}`; };
async function call(fn, okMsg) {
  try { const r = await fn(); if (okMsg) say(ST, okMsg, "ok"); return r; }
  catch (e) { say(ST, e.message, "error", 6000); return null; }
}

/* ---------------------------------------------------------------- cérebro */
const BRAIN_TXT = { nuvem: "☁ NUVEM", local: "⌂ LOCAL", nenhum: "✕ SEM CÉREBRO", rotina: "⚙ ROTINA" };
function renderBrain(c) {
  if (!c) return;
  segOn("#br-modo", "cerebro", c.modo);
  const agora = c.ultimo || c.previsto;
  $("#br-summary").textContent = BRAIN_TXT[c.previsto] || "--";
  $("#br-ativo").textContent = (agora === "local" ? `local (${c.modelo_local})` : agora === "nuvem" ? "nuvem (Claude)" : agora || "--") + (c.ultimo ? "" : " · previsto");
  $("#br-motivo").textContent = c.motivo || (c.modo === "local" ? "forçado no painel" : "—") + (c.nuvem_pausada_s ? ` · nuvem volta em ${hm(c.nuvem_pausada_s)}` : "");
  const o = c.ollama || {};
  const od = $("#br-ollama");
  od.textContent = o.ok ? (o.modelo_instalado ? `pronto (${c.modelo_local})` : `aberto, mas falta: ollama pull ${c.modelo_local}`) : "não encontrado (abra o Ollama)";
  od.classList.toggle("na", !(o.ok && o.modelo_instalado));
  V12.modeloLocal = c.modelo_local;
  setBrainBadge(c.previsto, c.motivo);
}
function setBrainBadge(cerebro, motivo) {
  const b = $("#luther-brain");
  if (!b || !cerebro) return;
  b.hidden = false;
  b.textContent = BRAIN_TXT[cerebro] || cerebro;
  b.dataset.cerebro = cerebro;
  const sum = $("#luther-sum");
  if (sum && cerebro === "local" && V12.modeloLocal) sum.textContent = V12.modeloLocal;
  else if (sum && cerebro === "nuvem" && window.LU && LU.state && LU.state.configurada) sum.textContent = LU.state.modelo;
  b.title = cerebro === "local" ? "Respondendo com o modelo local (Ollama)" + (motivo ? ": " + motivo : "") : "Respondendo com o Claude (nuvem)";
}
async function loadBrain() { const r = await call(() => api("/api/ia/cerebro")); renderBrain(r); }

/* ---------------------------------------------------------------- cuidador */
function renderCuidador(e) {
  const c = e.cfg; V12.cfgCu = c;
  $("#cu-ligado").checked = c.ligado; $("#cu-falar").checked = c.falar_no_pc;
  segOn("#cu-freq", "freq", c.frequencia);
  $("#cu-si").value = c.silencio_inicio; $("#cu-sf").value = c.silencio_fim; $("#cu-max").value = c.max_por_dia;
  $$("#cu-tipos [data-tipo]").forEach((i) => { i.checked = !!c.tipos[i.dataset.tipo]; });
  $$("#cu-alertas [data-alerta]").forEach((i) => { i.checked = !!c.alertas[i.dataset.alerta]; });
  $("#cu-br-ligado").checked = c.briefing.ligado; $("#cu-br-hora").value = c.briefing.hora;
  $("#cu-summary").textContent = c.ligado ? `● ${e.hoje.checkins} HOJE` : "○ DESLIGADO";
}
async function cuSave(mud, msg) { const r = await call(() => api("/api/cuidador", { method: "PUT", body: mud }), msg || "Salvo"); if (r) renderCuidador(r); }

/* ---------------------------------------------------------------- modo e rotinas */
function renderModo(m, rot) {
  segOn("#mo-modo", "modo", m.modo);
  $("#mo-summary").textContent = m.modo.toUpperCase();
  $("#mo-rotinas").innerHTML = rot.length ? rot.map((r) => `<li><span><b>${esc(r.nome)}</b><small>${esc((r.frases || []).map((f) => `"${f}"`).join(" · "))} — ${r.acoes.length} ações</small></span><button type="button" class="mini-btn" data-rodar="${esc(r.nome)}">▶ RODAR</button></li>`).join("") : '<li class="empty">Nenhuma rotina.</li>';
}

/* ---------------------------------------------------------------- despertadores e timers */
function renderDesp(itens, timers) {
  $("#de-summary").textContent = `${itens.filter((i) => i.ligado).length} LIGADOS`;
  $("#de-lista").innerHTML = itens.length ? itens.map((i) => `<li class="${i.ligado ? "" : "off"}"><label class="check"><input type="checkbox" data-de-lig="${esc(i.id)}" ${i.ligado ? "checked" : ""}><span><b>${esc(i.horas.join(" · "))}</b> ${esc(i.rotulo)}<small>${esc(i.dias_texto)} · ${i.tipo}${i.fixo ? " · fixo" : ""}${i.notas ? " · " + esc(i.notas) : ""}</small></span></label>${i.fixo ? "" : `<button type="button" class="mini-btn" data-de-del="${esc(i.id)}" aria-label="Apagar ${esc(i.rotulo)}">✕</button>`}</li>`).join("") : '<li class="empty">Nenhum despertador.</li>';
  $("#ti-lista").innerHTML = timers.map((t) => `<li><span><b data-fim="${t.fim}">${hm(t.resta_s)}</b> ${esc(t.rotulo)}</span><button type="button" class="mini-btn" data-ti-del="${esc(t.id)}" aria-label="Cancelar timer">✕</button></li>`).join("");
}
function tickTimers() { $$("#ti-lista [data-fim]").forEach((b) => { b.textContent = hm(Number(b.dataset.fim) - Date.now() / 1000); }); }
async function loadDesp() { const r = await call(() => api("/api/despertadores")); if (r) renderDesp(r.itens, r.timers); }

/* ---------------------------------------------------------------- notas */
async function loadNotas() {
  const r = await call(() => api("/api/notas")); if (!r) return;
  $("#no-summary").textContent = `${r.notas.length}`;
  $("#no-lista").innerHTML = r.notas.length ? r.notas.map((n) => `<li><span>${esc(n.texto)}<small>${new Date(n.quando * 1000).toLocaleString("pt-BR", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" })}</small></span><button type="button" class="mini-btn" data-no-del="${esc(n.id)}" aria-label="Apagar nota">✕</button></li>`).join("") : '<li class="empty">Sem notas. Diga "Íris, anota…".</li>';
}

/* ---------------------------------------------------------------- integrações */
function renderInteg(d) {
  $$("#in-apis [data-api]").forEach((i) => { i.checked = !!d.apis[i.dataset.api]; });
  $("#in-lim-busca").value = d.limites.busca_web_por_dia; $("#in-lim-esp").value = d.limites.especialista_por_dia;
  $("#in-uso").textContent = `${d.uso_hoje.busca_web} buscas · ${d.uso_hoje.especialista} especialista`;
  const n = Object.values(d.apis).filter(Boolean).length + d.mcp.filter((m) => m.ligado).length;
  $("#in-summary").textContent = n ? `● ${n} LIGADAS` : "○ TODAS DESLIGADAS";
  const est = {}; (d.mcp_estado || []).forEach((m) => { est[m.nome] = m; });
  $("#in-mcp").innerHTML = d.mcp.length ? d.mcp.map((m) => `<li><span><b>MCP · ${esc(m.nome)}</b><small>${esc(m.descricao || m.alvo)} · ${m.ligado ? (est[m.nome] && est[m.nome].conectado ? `conectado, ${est[m.nome].ferramentas} ferramentas` : "ligado, sem conexão") : "desligado"}</small></span>${m.ligado ? `<button type="button" class="mini-btn" data-mcp-off="${esc(m.nome)}">DESLIGAR</button>` : `<button type="button" class="hold tune-btn mini" data-mcp-on="${esc(m.nome)}" title="Segure para ligar"><i class="fill" aria-hidden="true"></i><span>SEGURE P/ LIGAR</span></button>`}</li>`).join("") : '<li class="empty">Nenhum servidor MCP cadastrado no PC.</li>';
  $$("#in-mcp [data-mcp-on]").forEach((b) => setupHold(b, { ms: HOLD_MS, status: ST, onDone: () => mcpSet(b.dataset.mcpOn, true) }));
}
async function loadInteg() { const r = await call(() => api("/api/integracoes")); if (r) renderInteg(r); }
async function mcpSet(nome, ligado) {
  const r = await call(async () => {
    const body = { nome, ligado };
    if (ligado) body.nonce = (await api("/api/integracoes/mcp/nonce", { method: "POST", body: { nome } })).nonce;
    return api("/api/integracoes/mcp", { method: "PUT", body, timeout: 30000 });
  }, ligado ? `MCP ${nome} ligado` : `MCP ${nome} desligado`);
  if (r) { renderInteg(r); if (r.falhas && r.falhas[nome]) say(ST, `MCP ${nome}: ${r.falhas[nome]}`, "error", 8000); }
}

/* ---------------------------------------------------------------- pastas e sites */
function renderPastas(p) {
  $("#ar-summary").textContent = p.length ? `${p.length} PASTA(S)` : "NENHUMA";
  $("#ar-lista").innerHTML = p.length ? p.map((x) => `<li><span><b>${esc(x.nome)}</b><small>${esc(x.caminho)} · ${x.escrita ? "lê e cria .txt/.md" : "só leitura"}</small></span><button type="button" class="mini-btn" data-ar-del="${esc(x.caminho)}">REMOVER</button></li>`).join("") : '<li class="empty">Nenhuma pasta liberada.</li>';
}
function renderSites(l) {
  const s = Object.entries(l.sites), a = Object.entries(l.apps);
  $("#si-summary").textContent = `${s.length} SITES · ${a.length} APPS`;
  $("#si-lista").innerHTML = s.map(([n, u]) => `<li><span><b>${esc(n)}</b><small>${esc(u)}</small></span><button type="button" class="mini-btn" data-si-del="sites" data-nome="${esc(n)}" aria-label="Remover ${esc(n)}">✕</button></li>`).join("") +
    a.map(([n, u]) => `<li><span><b>${esc(n)}</b><small>programa · ${esc(u)}</small></span><button type="button" class="mini-btn" data-si-del="apps" data-nome="${esc(n)}" aria-label="Remover ${esc(n)}">✕</button></li>`).join("");
}

/* ---------------------------------------------------------------- tudo da aba ROTINA */
async function loadRotina() {
  if (V12.busy) return;
  V12.busy = true;
  try {
    const d = await api("/api/v12", { timeout: 12000 });
    renderCuidador(d.cuidador); renderModo(d.modo, d.rotinas); renderDesp(d.despertadores, d.timers);
    renderInteg(Object.assign({}, d.integracoes, { mcp_estado: d.mcp })); renderPastas(d.arquivos); renderSites(d.abrir);
    loadNotas(); loadBrain();
  } catch (e) { say(ST, e.message, "error", 6000); }
  finally { V12.busy = false; }
}

/* ---------------------------------------------------------------- ativação e verificação de voz (aba ÍRIS) */
function renderLocutor(l) {
  $("#loc-cad").textContent = l.inscrito ? `sim (${Math.round(l.segundos_fala || 0)} s de fala, consistência ${(l.consistencia || 0).toFixed(2)})` : "não";
  $("#loc-cad").classList.toggle("na", !l.inscrito);
  $("#loc-modelo").textContent = l.modelo_ok ? "ok" : "falta o arquivo (veja o LEIA-ME)";
  $("#loc-modelo").classList.toggle("na", !l.modelo_ok);
  $("#loc-ligado").checked = l.ligado; $("#loc-ligado").disabled = !l.inscrito;
  $("#loc-limiar").value = l.limiar; $("#loc-limiar-val").textContent = Number(l.limiar).toFixed(2);
  $("#loc-gravar").disabled = !l.modelo_ok || l.gravacao.gravando;
  $("#loc-apagar").disabled = !l.inscrito;
  const g = l.gravacao;
  $("#loc-gravar-box").hidden = !g.gravando; $("#loc-cancelar").hidden = !g.gravando;
  if (g.gravando) $("#loc-tempo").textContent = `${g.resta_s} s · ${Number(g.fala_s || 0).toFixed(0)} s de fala (mín. ${g.fala_min_s || 6}, ideal ${g.fala_ideal_s || 10})`;
  renderNivelMic(g);
  const av = $("#loc-aviso");
  if (av) { const t = l.inscrito && l.aviso ? "⚠ " + l.aviso : ""; av.textContent = t; av.hidden = !t; }
  $("#at-summary").textContent = g.gravando ? "● GRAVANDO" : l.ligado ? "● SÓ SUA VOZ" : l.inscrito ? "○ VERIFICAÇÃO DESLIGADA" : "○ SEM CADASTRO";
  clearTimeout(V12.locTimer);
  if (g.gravando || V12.locEsperando) {
    V12.locTimer = setTimeout(loadLocutor, 1000);
    if (!g.gravando && V12.locEsperando) {
      V12.locEsperando = false;
      if (g.erro) say(ST, "Cadastro de voz: " + g.erro, "error", 8000); else if (l.inscrito) say(ST, "Voz cadastrada. Agora ligue a verificação.", "ok", 6000);
    }
  }
}
/* v12.1: nível REAL do microfone durante a gravação (número vindo do PC; sem leitura = "--") */
function renderNivelMic(g) {
  const bar = $("#loc-nivel-bar"), txt = $("#loc-nivel-txt"), alvo = $("#loc-nivel-alvo");
  if (!bar || !txt) return;
  const n = typeof g.nivel === "number" ? g.nivel : null, p = typeof g.nivel_pico === "number" ? g.nivel_pico : null;
  const bom = g.nivel_bom || 0.01;
  const pct = (v) => Math.max(0, Math.min(100, Math.round(Math.sqrt(Math.min(1, v / 0.2)) * 100)));   // escala com raiz: fala baixa ainda aparece
  if (alvo) alvo.style.left = pct(bom) + "%";
  if (n == null) { bar.style.width = "0%"; txt.textContent = "nível do microfone: --"; bar.classList.remove("baixo"); return; }
  bar.style.width = pct(Math.max(n, p || 0)) + "%";
  const baixo = (p == null ? n : p) < bom;
  bar.classList.toggle("baixo", baixo);
  txt.textContent = `nível do microfone: ${(p == null ? n : p).toFixed(3).replace(".", ",")}${baixo ? " · BAIXO: fale mais perto ou aumente a entrada no Windows" : " · ok"}${g.detector ? " · " + g.detector : ""}`;
}
async function loadLocutor() { const r = await call(() => api("/api/locutor")); if (r) renderLocutor(r); }
async function loadAtivacao() {
  const v = await call(() => api("/api/voz")); if (v) { segOn("#at-sens", "sens", v.sensibilidade_ativacao || "media"); const m = $("#at-midia"); if (m) m.checked = v.checar_midia_ativacao !== false; }
  loadLocutor();
  loadPoderes();
}

/* ---------------------------------------------------------------- v12.1: o que a Íris pode (lido do PC) */
async function loadPoderes() {
  const d = await call(() => api("/api/luther/poderes", { timeout: 12000 }));
  if (!d) return;
  const st = (t) => /^(ligad|liberad|disponível|configurada|só os nomes)/.test(t) ? "on" : (/desconhecido/.test(t) ? "na" : "off");
  $("#po-lista").innerHTML = (d.grupos || []).map((g) => `<li class="po-${st(g.status)}"><b>${esc(g.grupo)}</b><span>${esc(g.status)}</span>${g.como_ligar_ou_mudar ? `<small>${esc(g.como_ligar_ou_mudar)}</small>` : ""}${g.obs ? `<small>${esc(g.obs)}</small>` : ""}</li>`).join("");
  $("#po-painel").innerHTML = (d.so_no_painel || []).map((t) => `<li>🔒 ${esc(t)}</li>`).join("");
  const on = (d.grupos || []).filter((g) => st(g.status) === "on").length;
  $("#po-summary").textContent = `${on}/${(d.grupos || []).length} LIGADOS`;
}

/* ---------------------------------------------------------------- avisos da Íris (check-in, briefing, chuva…) */
const AVISO_ICO = { checkin: "💧", briefing: "☀", chuva: "☂", compromisso: "📅", pc_quente: "🔥", lembrete: "🔔", rotina: "⚙", info: "ℹ" };
function handleAvisos(list, seq) {
  if (V12.lastAviso === null) { V12.lastAviso = seq; return; }      // ao abrir o painel não repete avisos velhos
  for (const a of list) {
    if (a.seq <= V12.lastAviso) continue;
    toast(`${AVISO_ICO[a.tipo] || "ℹ"} ${a.texto}`, a.tipo === "pc_quente" ? "error" : "ok", 9000);
  }
  V12.lastAviso = Math.max(V12.lastAviso, seq);
}

/* ---------------------------------------------------------------- ligações */
function setupV12() {
  SUBTAB_TITLE.rotina = "Rotina da Íris";
  SUBTAB_HINT.rotina = "Cérebro, cuidados, despertadores, notas e integrações. Tudo fica só no PC e cada mudança vai para o registro.";
  const orig = showSubtab;
  showSubtab = function (name) { orig(name); if (name === "rotina") loadRotina(); if (name === "luther") loadAtivacao(); };
  AUTO.push({ when: () => document.body.dataset.currentView === "settings" && currentSubtab === "rotina", every: 15000, run: () => { if (!document.activeElement || !document.activeElement.closest(".rotina-grid")) loadRotina(); } });
  setInterval(tickTimers, 1000);

  $("#br-modo").addEventListener("click", async (ev) => { const b = ev.target.closest("[data-cerebro]"); if (!b) return; renderBrain(await call(() => api("/api/ia/cerebro", { method: "PUT", body: { modo: b.dataset.cerebro } }), "Cérebro: " + b.textContent)); });
  // cuidador
  ["#cu-ligado", "#cu-falar"].forEach((s) => $(s).addEventListener("change", (ev) => cuSave({ [ev.target.dataset.cu]: ev.target.checked })));
  $("#cu-freq").addEventListener("click", (ev) => { const b = ev.target.closest("[data-freq]"); if (b) cuSave({ frequencia: b.dataset.freq }, "Frequência: " + b.textContent); });
  $("#cu-si").addEventListener("change", (ev) => ev.target.value && cuSave({ silencio_inicio: ev.target.value }));
  $("#cu-sf").addEventListener("change", (ev) => ev.target.value && cuSave({ silencio_fim: ev.target.value }));
  $("#cu-max").addEventListener("change", (ev) => cuSave({ max_por_dia: Number(ev.target.value) }));
  $("#cu-tipos").addEventListener("change", (ev) => { const i = ev.target.closest("[data-tipo]"); if (i) cuSave({ tipos: { [i.dataset.tipo]: i.checked } }); });
  $("#cu-alertas").addEventListener("change", (ev) => { const i = ev.target.closest("[data-alerta]"); if (i) cuSave({ alertas: { [i.dataset.alerta]: i.checked } }); });
  $("#cu-br-ligado").addEventListener("change", (ev) => cuSave({ briefing: { ligado: ev.target.checked } }));
  $("#cu-br-hora").addEventListener("change", (ev) => ev.target.value && cuSave({ briefing: { hora: ev.target.value } }));
  $("#cu-br-ouvir").addEventListener("click", async (ev) => {
    const b = ev.currentTarget; b.disabled = true;
    const r = await call(() => api("/api/briefing", { method: "POST", body: { falar: true }, timeout: 30000 }));
    if (r) { toast("☀ " + r.texto, "ok"); say(ST, "Briefing falado no PC (se a voz estiver liberada).", "ok"); }
    b.disabled = false;
  });
  // modo e rotinas
  $("#mo-modo").addEventListener("click", async (ev) => { const b = ev.target.closest("[data-modo]"); if (!b) return; if (await call(() => api("/api/modo", { method: "PUT", body: { modo: b.dataset.modo } }), "Modo: " + b.textContent)) { segOn("#mo-modo", "modo", b.dataset.modo); $("#mo-summary").textContent = b.dataset.modo.toUpperCase(); } });
  $("#mo-rotinas").addEventListener("click", async (ev) => {
    const b = ev.target.closest("[data-rodar]"); if (!b) return; b.disabled = true;
    const r = await call(() => api("/api/rotinas/executar", { method: "POST", body: { nome: b.dataset.rodar }, timeout: 30000 }));
    if (r) { const f = r.resultados.filter((x) => !x.ok).length; say(ST, `Rotina ${r.rotina}: ${r.resultados.length - f} ok${f ? `, ${f} falharam` : ""}`, f ? "warning" : "ok"); loadRotina(); }
    b.disabled = false;
  });
  // despertadores e timers
  $("#de-form").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    if (!$("#de-hora").value) { say(ST, "Escolha a hora", "warning"); return; }
    if (await call(() => api("/api/despertadores", { method: "POST", body: { rotulo: $("#de-rotulo").value || ($("#de-tipo").value === "alarme" ? "Despertador" : "Lembrete"), horas: [$("#de-hora").value], dias: $("#de-dias").value, tipo: $("#de-tipo").value } }), "Criado")) { $("#de-rotulo").value = ""; loadDesp(); }
  });
  $("#de-lista").addEventListener("change", async (ev) => { const i = ev.target.closest("[data-de-lig]"); if (i) { await call(() => api(`/api/despertadores/${encodeURIComponent(i.dataset.deLig)}`, { method: "PUT", body: { ligado: i.checked } }), i.checked ? "Ligado" : "Desligado"); loadDesp(); } });
  $("#de-lista").addEventListener("click", async (ev) => { const b = ev.target.closest("[data-de-del]"); if (b) { b.disabled = true; await call(() => api(`/api/despertadores/${encodeURIComponent(b.dataset.deDel)}`, { method: "DELETE" }), "Apagado"); loadDesp(); } });
  $("#ti-form").addEventListener("submit", async (ev) => { ev.preventDefault(); if (await call(() => api("/api/timers", { method: "POST", body: { segundos: Math.round(Number($("#ti-min").value) * 60), rotulo: $("#ti-rotulo").value || "Timer" } }), "Timer iniciado")) { $("#ti-rotulo").value = ""; loadDesp(); } });
  $("#ti-lista").addEventListener("click", async (ev) => { const b = ev.target.closest("[data-ti-del]"); if (b) { await call(() => api(`/api/timers/${encodeURIComponent(b.dataset.tiDel)}`, { method: "DELETE" }), "Timer cancelado"); loadDesp(); } });
  // notas
  $("#no-form").addEventListener("submit", async (ev) => { ev.preventDefault(); const t = $("#no-texto").value.trim(); if (!t) return; if (await call(() => api("/api/notas", { method: "POST", body: { texto: t } }), "Nota salva")) { $("#no-texto").value = ""; loadNotas(); } });
  $("#no-lista").addEventListener("click", async (ev) => { const b = ev.target.closest("[data-no-del]"); if (b) { await call(() => api(`/api/notas/${encodeURIComponent(b.dataset.noDel)}`, { method: "DELETE" }), "Nota apagada"); loadNotas(); } });
  // integrações
  $("#in-apis").addEventListener("change", async (ev) => { const i = ev.target.closest("[data-api]"); if (!i) return; const r = await call(() => api("/api/integracoes/api", { method: "PUT", body: { api: i.dataset.api, ligado: i.checked } }), i.checked ? "Ligada" : "Desligada"); if (r) loadInteg(); else i.checked = !i.checked; });
  $("#in-lim-busca").addEventListener("change", (ev) => call(() => api("/api/integracoes/limite", { method: "PUT", body: { chave: "busca_web_por_dia", valor: Number(ev.target.value) } }), "Limite salvo"));
  $("#in-lim-esp").addEventListener("change", (ev) => call(() => api("/api/integracoes/limite", { method: "PUT", body: { chave: "especialista_por_dia", valor: Number(ev.target.value) } }), "Limite salvo"));
  $("#in-mcp").addEventListener("click", (ev) => { const b = ev.target.closest("[data-mcp-off]"); if (b) mcpSet(b.dataset.mcpOff, false); });
  // pastas
  setupHold($("#ar-add"), { ms: HOLD_MS, status: ST, onDone: async () => {
    const c = $("#ar-caminho").value.trim(); if (!c) { say(ST, "Escreva o caminho da pasta", "warning"); return; }
    const r = await call(async () => { const n = await api("/api/arquivos/nonce", { method: "POST" }); return api("/api/arquivos/pastas", { method: "POST", body: { caminho: c, escrita: $("#ar-escrita").checked, nonce: n.nonce } }); }, "Pasta liberada");
    if (r) { $("#ar-caminho").value = ""; $("#ar-escrita").checked = false; renderPastas(r.pastas); }
  } });
  $("#ar-lista").addEventListener("click", async (ev) => { const b = ev.target.closest("[data-ar-del]"); if (b) { const r = await call(() => api("/api/arquivos/remover", { method: "POST", body: { caminho: b.dataset.arDel } }), "Pasta removida"); if (r) renderPastas(r.pastas); } });
  // sites
  $("#si-form").addEventListener("submit", async (ev) => { ev.preventDefault(); const r = await call(() => api("/api/abrir/sites", { method: "POST", body: { nome: $("#si-nome").value, url: $("#si-url").value.trim() } }), "Site adicionado"); if (r) { $("#si-nome").value = ""; $("#si-url").value = ""; renderSites(r); } });
  $("#si-lista").addEventListener("click", async (ev) => { const b = ev.target.closest("[data-si-del]"); if (b) { const r = await call(() => api("/api/abrir/remover", { method: "POST", body: { tipo: b.dataset.siDel, nome: b.dataset.nome } }), "Removido"); if (r) renderSites(r); } });
  // ativação e verificação de voz
  $("#at-sens").addEventListener("click", async (ev) => { const b = ev.target.closest("[data-sens]"); if (!b) return; if (await call(() => api("/api/voz/config", { method: "PUT", body: { sensibilidade_ativacao: b.dataset.sens } }), "Sensibilidade: " + b.textContent)) segOn("#at-sens", "sens", b.dataset.sens); });
  $("#at-midia").addEventListener("change", async (ev) => { const ok = await call(() => api("/api/voz/config", { method: "PUT", body: { checar_midia_ativacao: ev.target.checked } }), ev.target.checked ? "Trava de mídia ligada" : "Trava de mídia desligada"); if (!ok) ev.target.checked = !ev.target.checked; });
  $("#po-reload").addEventListener("click", () => loadPoderes());
  $("#loc-gravar").addEventListener("click", async () => { const r = await call(() => api("/api/locutor/gravar", { method: "POST" }), "Gravando: leia o texto em voz alta"); if (r) { V12.locEsperando = true; loadLocutor(); } });
  $("#loc-cancelar").addEventListener("click", async () => { V12.locEsperando = false; const r = await call(() => api("/api/locutor/cancelar", { method: "POST" }), "Cancelado"); if (r) renderLocutor(r); });
  $("#loc-ligado").addEventListener("change", async (ev) => { const r = await call(() => api("/api/locutor", { method: "PUT", body: { ligado: ev.target.checked } }), ev.target.checked ? "Verificação de voz ligada" : "Verificação de voz desligada"); if (r) renderLocutor(r); else loadLocutor(); });
  $("#loc-limiar").addEventListener("input", (ev) => { $("#loc-limiar-val").textContent = Number(ev.target.value).toFixed(2); });
  $("#loc-limiar").addEventListener("change", async (ev) => { const r = await call(() => api("/api/locutor", { method: "PUT", body: { limiar: Number(ev.target.value) } }), "Rigor salvo"); if (r) renderLocutor(r); });
  setupHold($("#loc-apagar"), { ms: HOLD_MS, status: ST, onDone: async () => {
    const r = await call(async () => { const n = await api("/api/locutor/nonce", { method: "POST" }); return api("/api/locutor/apagar", { method: "POST", body: { nonce: n.nonce } }); }, "Voz cadastrada apagada");
    if (r) renderLocutor(r);
  } });
  // tela do PC: EXPLICAR (item 9) — pede à Íris, que captura e descreve (só na nuvem)
  $("#screen-explain").addEventListener("click", () => {
    if (typeof closeScreen === "function") closeScreen();
    if (typeof openLuther === "function") openLuther();
    askLuther("Explica o que está na minha tela agora.");
  });
  // selo do cérebro no chat
  api("/api/ia/cerebro").then((c) => { V12.modeloLocal = c.modelo_local; setBrainBadge(c.previsto, c.motivo); }).catch(() => {});
}
setupV12();
