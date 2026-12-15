/* RANNOV CONTROL — v11: tela Jarvis no modo voz só com o núcleo 3D (luther-core.js), nível real do microfone/voz, onda de sucesso.
   v9 (v8 + escuta fluida: Whisper, VAD, Smart Turn, interromper falando; v8: voz Piper, modo conversa): agenda + alarmes, Íris (chat, voz, tela "Jarvis"), casa inteligente, ver a tela.
 * Depende das funções globais do app.js ($, $$, api, say, toast, escapeHtml, setupHold, showView, showSubtab...).
 * Nada sensível é guardado no navegador: só a preferência "ler respostas em voz alta" (localStorage). */
"use strict";

const L7 = {
  sound: { ctx: null, ok: false, timer: 0 },
  ev: { busy: false, lastSeqPedidos: null, assistSeq: -1, timer: 0, failures: 0 },
  jarvis: { hideTimer: 0, dismissed: false, localAsk: false },
  alarm: { current: null, list: [] },
};
const pad2 = (n) => String(n).padStart(2, "0");
const isoDay = (d) => `${d.getFullYear()}-${pad2(d.getMonth() + 1)}-${pad2(d.getDate())}`;
const fromIso = (s) => { const [y, m, d] = s.split("-").map(Number); return new Date(y, m - 1, d); };
const WEEK = ["SEG", "TER", "QUA", "QUI", "SEX", "SÁB", "DOM"];
const MONTHS = ["JANEIRO", "FEVEREIRO", "MARÇO", "ABRIL", "MAIO", "JUNHO", "JULHO", "AGOSTO", "SETEMBRO", "OUTUBRO", "NOVEMBRO", "DEZEMBRO"];
const onPC = ["127.0.0.1", "localhost", "[::1]"].includes(location.hostname);

/* =====================================================================
   SOM (Web Audio). iOS só libera áudio depois de um toque do usuário.
   ===================================================================== */
function unlockSound() {
  try {
    const AC = window.AudioContext || window.webkitAudioContext;
    if (!AC) return;
    if (!L7.sound.ctx) L7.sound.ctx = new AC();
    const ctx = L7.sound.ctx;
    if (ctx.state === "suspended") ctx.resume();
    // toca um "nada" para o iOS liberar
    const o = ctx.createOscillator(), g = ctx.createGain();
    g.gain.value = 0.0001; o.connect(g).connect(ctx.destination); o.start(); o.stop(ctx.currentTime + 0.02);
    const was = L7.sound.ok;
    L7.sound.ok = ctx.state === "running" || ctx.state === "suspended";
    setTimeout(() => { L7.sound.ok = ctx.state === "running"; renderSoundState(); }, 120);
    if (!was) renderSoundState();
  } catch (e) { /* sem Web Audio */ }
}
function renderSoundState() {
  $$("[data-sound-unlock]").forEach((b) => { b.hidden = L7.sound.ok; });
  const d = $("#dev-sound");
  if (d) d.textContent = L7.sound.ok ? "● SOM ATIVO" : "○ SOM BLOQUEADO";
  const u = $("#sound-unlock");
  if (u) u.textContent = L7.sound.ok ? "✓ SOM ATIVO" : "🔔 ATIVAR SOM";
}
function beep(freq = 880, dur = 0.18, when = 0, vol = 0.25) {
  const ctx = L7.sound.ctx;
  if (!ctx || ctx.state !== "running") return;
  const t = ctx.currentTime + when;
  const o = ctx.createOscillator(), g = ctx.createGain();
  o.type = "square"; o.frequency.value = freq;
  g.gain.setValueAtTime(0.0001, t); g.gain.exponentialRampToValueAtTime(vol, t + 0.02); g.gain.exponentialRampToValueAtTime(0.0001, t + dur);
  o.connect(g).connect(ctx.destination); o.start(t); o.stop(t + dur + 0.02);
}
function alarmSoundStart() {
  if (L7.sound.timer) return;
  const ring = () => { beep(988, 0.16, 0); beep(784, 0.16, 0.22); beep(988, 0.16, 0.44); };
  ring();
  L7.sound.timer = setInterval(ring, 1600);
  if (navigator.vibrate) navigator.vibrate([300, 150, 300]);
}
function alarmSoundStop() { clearInterval(L7.sound.timer); L7.sound.timer = 0; }

/* =====================================================================
   EVENTOS (todos os aparelhos): alarmes, tela Jarvis, pedidos da Íris
   ===================================================================== */
async function pollEvents() {
  if (L7.ev.busy || document.hidden) return;
  L7.ev.busy = true;
  try {
    const d = await api("/api/eventos", { timeout: 6000 });
    L7.ev.failures = 0;
    handleAlarms(d.alarmes || []);
    handleAssistant(d.assistente || {});
    handleVoice(d.voz || {});
    handlePedidos(d.pedidos || [], d.seq_pedidos || 0);
    if (typeof handleAvisos === "function") handleAvisos(d.avisos || [], d.seq_avisos || 0);   // v12
    if (typeof handleAudioVersion === "function") handleAudioVersion(d.audio_versao);          // v13.5
    if (typeof handleModoLeve === "function") handleModoLeve(d.modo_leve);                    // v13.6
  } catch (e) { L7.ev.failures++; }
  finally { L7.ev.busy = false; }
}
function scheduleEvents() {
  clearTimeout(L7.ev.timer);
  const fast = !$("#jarvis").hidden || !$("#alarm-overlay").hidden;
  L7.ev.timer = setTimeout(async () => { await pollEvents(); scheduleEvents(); }, fast ? 600 : 1000);
}
function handleVoice(v) {
  const ind = $("#voice-ind");
  const on = v.habilitada && ["aguardando", "ocupada", "iniciando", "conversa"].includes(v.estado);
  ind.hidden = !on;
  ind.title = on ? `Escuta ligada no PC: diga "${(v.frases || [])[0] || "íris"}"` : "";
}
function handlePedidos(list, seq) {
  if (L7.ev.lastSeqPedidos === null) { L7.ev.lastSeqPedidos = seq; return; }   // ao abrir o painel não repete pedidos velhos
  for (const p of list) {
    if (p.seq <= L7.ev.lastSeqPedidos) continue;
    runPedido(p, false);
  }
  L7.ev.lastSeqPedidos = Math.max(L7.ev.lastSeqPedidos, seq);
}
function runPedido(p, mine) {
  // um pedido de painel abre algo na frente: a tela Jarvis sai do caminho nesta conversa
  if (!(p.tipo === "abrir_agenda" && p.silencioso) && !(p.tipo === "abrir_tela" && onPC && !mine)) {
    if (!$("#jarvis").hidden) { L7.jarvis.dismissed = true; hideJarvis(0); }
  }
  if (p.tipo === "abrir_agenda") {
    if (p.silencioso) { if (!$("#agenda-modal").hidden) loadAgenda(); return; }
    openAgenda(p.dia);
  } else if (p.tipo === "abrir_tela") {
    if (onPC && !mine) return;            // o próprio PC não precisa ver a si mesmo
    openScreen(p.monitor || "todos");
  } else if (p.tipo === "abrir_telas") {
    if (typeof openSwitch === "function") openSwitch();
  } else if (p.tipo === "abrir_casa") {
    showView("control"); showControlTab("casa");
  }
}

/* ---------- alarmes ---------- */
function handleAlarms(list) {
  L7.alarm.list = list;
  const ov = $("#alarm-overlay");
  if (!list.length) {
    if (!ov.hidden) { ov.hidden = true; alarmSoundStop(); }
    L7.alarm.current = null;
    return;
  }
  const a = list[0];
  if (!L7.alarm.current || L7.alarm.current.chave !== a.chave) {
    L7.alarm.current = a;
    $("#alarm-kind").textContent = a.id === "teste" ? "TESTE DE ALARME" : (a.tipo === "tarefa" ? "TAREFA" : "LEMBRETE");
    $("#alarm-title").textContent = a.titulo;
    const dia = a.dia === isoDay(new Date()) ? "hoje" : fromIso(a.dia).toLocaleDateString("pt-BR", { weekday: "long", day: "2-digit", month: "short" });
    $("#alarm-when").textContent = a.hora ? `${dia} às ${a.hora}${a.lembrete_min ? ` · aviso ${a.lembrete_min >= 60 ? a.lembrete_min / 60 + " h" : a.lembrete_min + " min"} antes` : ""}` : dia;
    $("#alarm-notes").textContent = a.notas || "";
    $("#alarm-notes").hidden = !a.notas;
  }
  $("#alarm-more").textContent = list.length > 1 ? `+${list.length - 1} outro(s) lembrete(s)` : "";
  if (ov.hidden) { ov.hidden = false; $("#alarm-dismiss").focus({ preventScroll: true }); }
  renderSoundState();
  if (L7.sound.ok) alarmSoundStart();
}
async function answerAlarm(acao, minutos) {
  const a = L7.alarm.current;
  if (!a) return;
  alarmSoundStop();
  $("#alarm-overlay").hidden = true;
  L7.alarm.current = null;
  try {
    await api("/api/alarmes/responder", { method: "POST", body: { chave: a.chave, acao, minutos } });
    toast(acao === "soneca" ? `⏰ Soneca: toca de novo em ${minutos} min` : "✓ Lembrete dispensado");
  } catch (e) { toast(e.message, "error"); }
  pollEvents();
}

/* =====================================================================
   AGENDA
   ===================================================================== */
const AG = { month: null, day: null, data: [], busy: false, edit: null, tipo: "evento", delArmed: 0 };
function openAgenda(dia) {
  const d = dia ? fromIso(dia) : new Date();
  AG.day = isoDay(d);
  AG.month = new Date(d.getFullYear(), d.getMonth(), 1);
  $("#agenda-modal").hidden = false;
  closeForm();
  renderSoundState();
  loadAgenda();
}
function closeAgenda() { $("#agenda-modal").hidden = true; }
function monthRange() {
  const first = AG.month;
  const start = new Date(first); start.setDate(1 - ((first.getDay() + 6) % 7));     // segunda antes do dia 1
  const end = new Date(start); end.setDate(start.getDate() + 41);
  return [start, end];
}
async function loadAgenda() {
  if (AG.busy) return;
  AG.busy = true;
  const [s, e] = monthRange();
  try {
    const d = await api(`/api/agenda?de=${isoDay(s)}&ate=${isoDay(e)}`);
    AG.data = d.ocorrencias || [];
    renderCalendar(); renderDay(); updateClockBadge();
  } catch (err) { say("#agenda-status", err.message, "error", 8000); }
  finally { AG.busy = false; }
}
function renderCalendar() {
  const [s] = monthRange();
  $("#cal-month").textContent = `${MONTHS[AG.month.getMonth()]} ${AG.month.getFullYear()}`;
  const hoje = isoDay(new Date());
  const byDay = {};
  AG.data.forEach((o) => { (byDay[o.dia] = byDay[o.dia] || []).push(o); });
  let html = WEEK.map((w) => `<span class="cal-wd">${w}</span>`).join("");
  for (let i = 0; i < 42; i++) {
    const d = new Date(s); d.setDate(s.getDate() + i);
    const k = isoDay(d), its = byDay[k] || [];
    const cls = ["cal-day", d.getMonth() !== AG.month.getMonth() ? "other" : "", k === hoje ? "today" : "", k === AG.day ? "sel" : ""].join(" ");
    const dots = its.slice(0, 3).map((o) => `<i class="${o.tipo === "tarefa" ? (o.feito ? "t done" : "t") : "e"}"></i>`).join("");
    html += `<button type="button" class="${cls}" data-day="${k}" aria-label="${d.toLocaleDateString("pt-BR", { day: "numeric", month: "long" })}${its.length ? ", " + its.length + " item(ns)" : ""}"><b>${d.getDate()}</b><span class="dots">${dots}</span></button>`;
  }
  $("#cal-grid").innerHTML = html;
}
function renderDay() {
  const d = fromIso(AG.day);
  const hoje = isoDay(new Date());
  $("#day-title").textContent = (AG.day === hoje ? "HOJE · " : "") + d.toLocaleDateString("pt-BR", { weekday: "short", day: "2-digit", month: "short" }).replace(/\./g, "").toUpperCase();
  const its = AG.data.filter((o) => o.dia === AG.day);
  $("#agenda-sum").textContent = `${AG.data.filter((o) => o.dia === hoje).length} hoje`;
  $("#day-list").innerHTML = its.length ? its.map((o) => `
    <li class="ag-item ${o.tipo}${o.feito ? " done" : ""}" data-id="${escapeHtml(o.id)}">
      ${o.tipo === "tarefa" ? `<button type="button" class="ag-check" data-check aria-pressed="${o.feito}" aria-label="${o.feito ? "Desmarcar" : "Marcar como feita"}">${o.feito ? "✓" : ""}</button>` : `<span class="ag-dot" aria-hidden="true"></span>`}
      <button type="button" class="ag-main" data-edit>
        <b>${escapeHtml(o.titulo)}</b>
        <small>${o.hora ? escapeHtml(o.hora) : "dia todo"}${o.lembrete_min !== null && o.lembrete_min !== undefined ? " · 🔔" + (o.lembrete_min ? " " + o.lembrete_min + " min antes" : " na hora") : ""}${o.repetir === "diario" ? " · todo dia" : o.repetir === "semanal" ? " · toda semana" : ""}${o.notas ? " · " + escapeHtml(o.notas.slice(0, 40)) : ""}</small>
      </button>
    </li>`).join("") : '<li class="empty">Nada marcado. Use + EVENTO ou + TAREFA, ou peça à Íris.</li>';
}
function openForm(tipo, item) {
  AG.edit = item || null;
  AG.tipo = item ? item.tipo : tipo;
  $$("[data-ag-tipo]").forEach((b) => b.classList.toggle("is-active", b.dataset.agTipo === AG.tipo));
  $("#ag-titulo").value = item ? item.titulo : "";
  $("#ag-data").value = item ? item.data : AG.day;
  $("#ag-hora").value = item && item.hora ? item.hora : "";
  $("#ag-lembrete").value = item && item.lembrete_min !== null && item.lembrete_min !== undefined ? String(item.lembrete_min) : "";
  if (item && item.lembrete_min !== null && ![...$("#ag-lembrete").options].some((o) => o.value === String(item.lembrete_min))) {
    $("#ag-lembrete").append(new Option(item.lembrete_min + " min antes", String(item.lembrete_min)));
    $("#ag-lembrete").value = String(item.lembrete_min);
  }
  $("#ag-repetir").value = item ? item.repetir || "nao" : "nao";
  $("#ag-notas").value = item ? item.notas || "" : "";
  $("#ag-delete").hidden = !item;
  $("#ag-delete").textContent = "APAGAR"; AG.delArmed = 0;
  $("#ag-form").hidden = false;
  $("#day-list").hidden = true;
  $(".day-head").classList.add("is-editing");
  $(".agenda-body").classList.add("is-editing");
  setTimeout(() => $("#ag-titulo").focus({ preventScroll: true }), 50);
}
function closeForm() {
  $("#ag-form").hidden = true; $("#day-list").hidden = false; $(".day-head").classList.remove("is-editing"); $(".agenda-body").classList.remove("is-editing"); AG.edit = null;
}
async function saveForm(ev) {
  ev.preventDefault();
  const hora = $("#ag-hora").value || null;
  const lem = $("#ag-lembrete").value;
  if (!$("#ag-titulo").value.trim()) { say("#agenda-status", "Escreva um título", "error"); return; }
  if (lem !== "" && !hora) { say("#agenda-status", "Para ter alarme, escolha uma hora", "error"); return; }
  const body = { tipo: AG.tipo, titulo: $("#ag-titulo").value, data: $("#ag-data").value, hora, notas: $("#ag-notas").value,
    lembrete_min: lem === "" ? null : Number(lem), repetir: $("#ag-repetir").value };
  try {
    if (AG.edit) await api(`/api/agenda/${encodeURIComponent(AG.edit.id)}`, { method: "PUT", body });
    else await api("/api/agenda", { method: "POST", body });
    say("#agenda-status", AG.edit ? "Alterado" : (AG.tipo === "tarefa" ? "Tarefa criada" : "Evento criado") + (lem !== "" ? " · alarme marcado" : ""), "ok");
    AG.day = body.data;
    const d = fromIso(body.data); AG.month = new Date(d.getFullYear(), d.getMonth(), 1);
    closeForm(); loadAgenda();
    if (lem !== "") unlockSound();
  } catch (e) { say("#agenda-status", e.message, "error", 8000); }
}
async function deleteItem() {
  if (!AG.edit) return;
  if (Date.now() - AG.delArmed > 3000) { AG.delArmed = Date.now(); $("#ag-delete").textContent = "TOQUE DE NOVO P/ APAGAR"; return; }
  try {
    await api(`/api/agenda/${encodeURIComponent(AG.edit.id)}`, { method: "DELETE" });
    say("#agenda-status", "Apagado", "ok"); closeForm(); loadAgenda();
  } catch (e) { say("#agenda-status", e.message, "error"); }
}
async function toggleDone(li) {
  const o = AG.data.find((x) => x.id === li.dataset.id && x.dia === AG.day);
  if (!o) return;
  try {
    await api(`/api/agenda/${encodeURIComponent(o.id)}/feito`, { method: "POST", body: { feito: !o.feito, dia: AG.day } });
    loadAgenda();
  } catch (e) { say("#agenda-status", e.message, "error"); }
}
async function updateClockBadge() {
  try {
    const h = isoDay(new Date());
    const d = AG.data.length && !$("#agenda-modal").hidden ? { ocorrencias: AG.data } : await api(`/api/agenda?de=${h}&ate=${h}`);
    const n = (d.ocorrencias || []).filter((o) => o.dia === h && !o.feito).length;
    const b = $("#clock-badge");
    b.hidden = !n; b.textContent = n > 9 ? "9+" : String(n);
    $("#clock-btn").title = n ? `Agenda: ${n} item(ns) hoje` : "Abrir a agenda";
  } catch (e) { /* silencioso */ }
}

/* =====================================================================
   ÍRIS — chat, microfone do celular, tela Jarvis
   ===================================================================== */
const LU = { busy: false, rec: null, listening: false, state: null };
function openLuther() {
  $("#luther-drawer").hidden = false;
  loadLutherState();
  if (!$("#luther-log").children.length) loadHistory();
  setTimeout(() => $("#luther-input").focus({ preventScroll: true }), 80);
}
function closeLuther() { $("#luther-drawer").hidden = true; stopListening(true); }
async function loadLutherState() {
  try {
    LU.state = await api("/api/ia");
    $("#luther-sum").textContent = LU.state.configurada ? LU.state.modelo : "⚠ sem chave";
    if (!LU.state.configurada) showHint("⚠ Configure a chave da Anthropic no PC (LEIA-ME, parte ÍRIS). Sem ela a Íris não responde.", "error");
  } catch (e) { /* offline */ }
}
/* v10: a conversa é uma só (voz do PC, celular e chat) e fica guardada no PC. LIMPAR só esconde da tela
   o que veio antes (guarda a hora neste aparelho); a memória da Íris continua. */
const ORIGEM_ROTULO = { "voz-pc": "🎙 voz no PC", "voz-celular": "📱 voz no celular", painel: "" };
function limpoAte() { try { return Number(localStorage.getItem("rannov_luther_limpo_ate") || 0); } catch (e) { return 0; } }
async function loadHistory() {
  try {
    const d = await api("/api/ia/historico");
    $("#luther-log").innerHTML = "";
    const corte = limpoAte();
    const msgs = (d.mensagens || []).filter((m) => !m.t || m.t * 1000 > corte);
    msgs.forEach((m) => {
      const li = addMsg(m.role === "user" ? "user" : "bot", m.content);
      const rot = m.role === "user" && ORIGEM_ROTULO[m.origem];
      if (rot) { const t = document.createElement("small"); t.className = "orig"; t.textContent = rot; li.append(t); }
    });
    if (!msgs.length) addMsg("bot", "Oi! Eu sou a Íris. Posso marcar compromissos, ver como está o PC, mudar o volume, trocar a saída de som, abrir jogos, trazer janelas para a frente e mostrar a tela. Como posso ajudar?");
  } catch (e) { /* */ }
}
function addMsg(who, text, extra = "") {
  const li = document.createElement("li");
  li.className = "msg " + who + (extra ? " " + extra : "");
  li.textContent = text;
  $("#luther-log").append(li);
  li.scrollIntoView({ block: "end" });
  return li;
}
function showHint(text, st = "warning") {
  const h = $("#luther-hint");
  h.textContent = text; h.dataset.state = st; h.hidden = !text;
}
async function askLuther(text, origem = "painel") {
  text = String(text || "").trim();
  if (!text || LU.busy) return;
  LU.busy = true;
  L7.jarvis.localAsk = true;
  $("#luther-send").disabled = true;
  addMsg("user", text);
  const wait = addMsg("bot", "Pensando…", "pending");
  try {
    const r = await api("/api/ia/chat", { method: "POST", body: { texto: text, origem }, timeout: 90000 });
    wait.classList.remove("pending");
    wait.textContent = r.resposta;
    if (typeof setBrainBadge === "function" && r.cerebro) setBrainBadge(r.cerebro);   // v12: nuvem ou local
    if (r.ferramentas && r.ferramentas.length) {
      const t = document.createElement("small"); t.className = "tools"; t.textContent = "⚙ " + [...new Set(r.ferramentas)].join(", ");
      wait.append(t);
    }
    (r.pedidos_painel || []).forEach((p) => runPedido(p, true));
    if (localTTS()) speakLocal(r.resposta);
    if ((r.ferramentas || []).some((f) => f.startsWith("agenda") || f === "tarefa_concluir")) { updateClockBadge(); if (!$("#agenda-modal").hidden) loadAgenda(); }
    if ((r.ferramentas || []).some((f) => f.startsWith("volume") || f.startsWith("audio"))) { if (typeof loadAudio === "function") loadAudio(); }
    showHint("");
  } catch (e) {
    wait.classList.remove("pending"); wait.classList.add("error");
    wait.textContent = "✕ " + e.message;
    if (e.status === 503 && /chave/i.test(e.message)) showHint("Configure a chave da Anthropic no PC: siga o LEIA-ME, parte ÍRIS (comando com Get-Clipboard). Nunca cole a chave aqui no chat.", "error");
  } finally {
    LU.busy = false; $("#luther-send").disabled = false;
    setTimeout(() => { L7.jarvis.localAsk = false; }, 15000);
  }
}
const localTTS = () => localStorage.getItem("rannov_tts_local") === "1";
function speakLocal(text) {
  if (!("speechSynthesis" in window) || !text) return;
  try {
    speechSynthesis.cancel();
    const u = new SpeechSynthesisUtterance(text);
    u.lang = "pt-BR";
    const v = speechSynthesis.getVoices().find((x) => /^pt(-|_)BR/i.test(x.lang)) || speechSynthesis.getVoices().find((x) => /^pt/i.test(x.lang));
    if (v) u.voice = v;
    speechSynthesis.speak(u);
  } catch (e) { /* */ }
}

/* microfone do celular: Web Speech API (só em contexto seguro) ou ditado do teclado */
function speechSupported() {
  return window.isSecureContext && !!(window.SpeechRecognition || window.webkitSpeechRecognition);
}
function startListening() {
  unlockSound();
  if (LU.listening) { stopListening(false); return; }
  if (!speechSupported()) {
    showHint(onPC ? "Este navegador não oferece reconhecimento de voz aqui. Escreva a mensagem, ou ligue o \"Ei, Íris\" do PC em Configurações > ÍRIS."
      : "🎤 Pelo endereço da rede de casa (http) o iPhone não deixa sites usarem o microfone. Toque no campo de texto e use o MICROFONE DO TECLADO (ditado do iOS) — depois toque em enviar.", "warning");
    $("#luther-input").focus();
    return;
  }
  const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  const rec = new SR();
  rec.lang = "pt-BR"; rec.interimResults = true; rec.continuous = false; rec.maxAlternatives = 1;
  LU.rec = rec; LU.listening = true;
  $("#luther-mic").classList.add("is-on");
  api("/api/assistente/estado", { method: "POST", body: { estado: "ouvindo" } }).catch(() => {});
  showJarvisLocal("ouvindo", "", "", "voz-celular");
  let final = "", lastSent = 0;
  rec.onresult = (ev) => {
    let interim = "";
    for (let i = ev.resultIndex; i < ev.results.length; i++) {
      if (ev.results[i].isFinal) final += ev.results[i][0].transcript; else interim += ev.results[i][0].transcript;
    }
    const t = (final + " " + interim).trim();
    $("#luther-input").value = t;
    showJarvisLocal("ouvindo", t, "", "voz-celular");
    if (Date.now() - lastSent > 500) { lastSent = Date.now(); api("/api/assistente/estado", { method: "POST", body: { estado: "ouvindo", transcricao: t } }).catch(() => {}); }
  };
  rec.onerror = (ev) => {
    showHint(ev.error === "not-allowed" || ev.error === "service-not-allowed" ? "O navegador bloqueou o microfone. Use o microfone do teclado (ditado) no campo de texto." : "Não ouvi direito (" + ev.error + "). Tente de novo.", "warning");
  };
  rec.onend = () => {
    LU.listening = false; $("#luther-mic").classList.remove("is-on");
    const t = final.trim();
    if (t) { $("#luther-input").value = ""; askLuther(t, "voz-celular"); }
    else api("/api/assistente/estado", { method: "POST", body: { estado: "inativo" } }).catch(() => {});
  };
  try { rec.start(); } catch (e) { LU.listening = false; $("#luther-mic").classList.remove("is-on"); }
}
function stopListening(cancel) {
  if (!LU.rec) return;
  try { cancel ? LU.rec.abort() : LU.rec.stop(); } catch (e) { /* */ }
}

/* tela Jarvis */
const J_LABEL = { ouvindo: "OUVINDO…", pensando: "PENSANDO…", falando: "FALANDO", erro: "ERRO", inativo: "" };
const J_ORIGEM = { "voz-pc": "🎙 microfone do PC", "voz-celular": "📱 celular", painel: "💬 chat", teste: "teste" };
function showJarvisLocal(estado, user, reply, origem) {
  const j = $("#jarvis");
  j.dataset.state = estado;
  // v11: conversa por VOZ (microfone do PC ou do celular) = só o núcleo, sem texto nem botões
  if (origem !== undefined) j.classList.toggle("is-voz", String(origem || "").startsWith("voz"));
  if (irisModo()) j.classList.add("is-voz");             // v13.1: no modo Íris ela fica sozinha na tela
  $("#jarvis-state").textContent = J_LABEL[estado] || "";
  if (user !== undefined) $("#jarvis-user").textContent = user ? "“" + user + "”" : "";
  if (reply !== undefined) $("#jarvis-reply").textContent = reply || "";
  j.hidden = false;
  clearTimeout(L7.jarvis.hideTimer);
}
function hideJarvis(delay = 0) {
  clearTimeout(L7.jarvis.hideTimer);
  L7.jarvis.hideTimer = setTimeout(() => {
    const j = $("#jarvis");
    j.dataset.state = "inativo";
    if (irisModo() && !L7.jarvis.dismissed) j.classList.add("is-voz");   // modo Íris: só volta ao repouso, não some
    else j.hidden = true;
    levelPoll();
  }, delay);
}
function dismissJarvis() { L7.jarvis.dismissed = true; hideJarvis(0); }
/* v13.1 — MODO ÍRIS: ela toma a tela inteira e fica fixa (lembrado em localStorage "iris.modo").
   Sai pelo × ou pela tecla Esc. Um pedido que abre algo (agenda, tela) a esconde até a próxima conversa. */
function irisModo() { return document.body.classList.contains("iris-modo"); }
function setIrisModo(on, telaCheia) {
  document.body.classList.toggle("iris-modo", !!on);
  try { localStorage.setItem("iris.modo", on ? "1" : "0"); } catch (e) { /* */ }
  const j = $("#jarvis");
  const b = $("#luther-modo"); if (b) b.setAttribute("aria-pressed", on ? "true" : "false");
  if (on) {
    L7.jarvis.dismissed = false; clearTimeout(L7.jarvis.hideTimer);
    j.classList.add("is-voz");
    if (j.hidden) { j.dataset.state = "inativo"; j.hidden = false; }
    const raiz = document.documentElement;
    if (telaCheia && raiz.requestFullscreen && !document.fullscreenElement) raiz.requestFullscreen().catch(() => {});
  } else {
    if (document.fullscreenElement && document.exitFullscreen) document.exitFullscreen().catch(() => {});
    if (!["ouvindo", "pensando", "falando"].includes(j.dataset.state)) hideJarvis(0);
  }
}
/* v11: nível REAL do microfone do PC / da voz da Íris (só números) para o núcleo 3D reagir.
   Só pergunta com a tela aberta, no modo voz do PC, ouvindo ou falando (~6 vezes por segundo). */
const LV = { timer: 0, busy: false };
function levelPoll() {
  const j = $("#jarvis");
  const want = !j.hidden && !document.hidden && j.classList.contains("is-voz") && L7.jarvis.origem === "voz-pc"
    && ["ouvindo", "falando"].includes(j.dataset.state) && window.LutherCore && window.LutherCore.ok;
  if (!want) { clearTimeout(LV.timer); LV.timer = 0; return; }
  if (LV.timer) return;
  const tick = async () => {
    LV.timer = 0;
    if (!LV.busy) {
      LV.busy = true;
      try {
        const n = await api("/api/voz/nivel", { timeout: 2000 });
        const st = $("#jarvis").dataset.state;
        const v = st === "falando" ? (n.fala ?? n.mic) : (n.mic ?? n.fala);
        if (typeof v === "number") window.LutherCore.setLevel(v);
      } catch (e) { /* sem leitura: o núcleo simula */ }
      finally { LV.busy = false; }
    }
    const j2 = $("#jarvis");
    if (!j2.hidden && j2.classList.contains("is-voz")) LV.timer = setTimeout(tick, 160); else levelPoll();
  };
  LV.timer = setTimeout(tick, 0);
}
function handleAssistant(a) {
  // v11: contador de ações que deram certo -> onda de confirmação no núcleo
  if (typeof a.sucesso === "number") {
    if (L7.ev.sucesso !== undefined && a.sucesso > L7.ev.sucesso && window.LutherCore && window.LutherCore.ok && !$("#jarvis").hidden) window.LutherCore.success();
    L7.ev.sucesso = a.sucesso;
  }
  if (a.seq === undefined || a.seq === L7.ev.assistSeq) return;
  const first = L7.ev.assistSeq === -1;
  L7.ev.assistSeq = a.seq;
  if (first && a.estado !== "ouvindo" && a.estado !== "pensando") { L7.jarvis.last = a.estado; return; }      // não reabre uma resposta antiga ao abrir o painel
  const prev = L7.jarvis.last || "inativo";
  L7.jarvis.last = a.estado;
  const newTurn = (a.estado === "ouvindo" && prev !== "ouvindo") || (a.estado === "pensando" && !["ouvindo", "pensando"].includes(prev));
  if (newTurn) L7.jarvis.dismissed = false;
  if (a.estado === "inativo") { L7.jarvis.dismissed = false; if (!$("#jarvis").hidden) hideJarvis(1200); return; }
  if (L7.jarvis.dismissed) return;                 // fechou a tela nesta conversa: só volta na próxima
  if (a.origem === "painel" && L7.jarvis.localAsk && !$("#luther-drawer").hidden) return;   // quem digitou já vê a resposta no chat
  const reply = a.estado === "erro" ? "✕ " + (a.erro || "Falhou") : a.resposta;
  L7.jarvis.origem = a.origem || "";
  showJarvisLocal(a.estado, a.transcricao, reply, a.origem || "");
  levelPoll();
  const rotulo = a.estado === "ouvindo" && a.continuacao ? "PODE CONTINUAR…" : (J_LABEL[a.estado] || "");
  $("#jarvis-state").textContent = rotulo + (a.origem && J_ORIGEM[a.origem] ? "  ·  " + J_ORIGEM[a.origem] : "");
  $("#jarvis").classList.toggle("is-cont", !!(a.estado === "ouvindo" && a.continuacao));
  $("#jarvis-stop").hidden = !(a.estado === "falando" && a.origem === "voz-pc");
  scheduleEvents();
}

/* =====================================================================
   VER A TELA DO PC
   ===================================================================== */
const SC = { mon: "todos", url: null, auto: 0, busy: false, z: { s: 1, x: 0, y: 0 }, mons: null };
async function openScreen(mon) {
  if (mon) SC.mon = String(mon);
  $("#screen-modal").hidden = false;
  resetZoom();
  if (!SC.mons) {
    try {
      const d = await api("/api/tela/monitores");
      SC.mons = d.monitores || [];
      if (!d.suportado) { $("#screen-msg").textContent = "○ Ver a tela só funciona com o servidor no Windows."; $("#screen-msg").hidden = false; return; }
    } catch (e) { SC.mons = []; }
  }
  if (SC.mon !== "todos" && !SC.mons.some((m) => String(m.numero) === SC.mon)) SC.mon = "todos";
  renderMons();
  capture();
}
function renderMons() {
  const opts = [{ v: "todos", t: "TODOS" }].concat((SC.mons || []).map((m) => ({ v: String(m.numero), t: `${m.numero}${m.principal ? "★" : ""}` })));
  $("#screen-mons").innerHTML = (SC.mons || []).length > 1 ? opts.map((o) => `<button type="button" data-mon="${o.v}" class="${o.v === SC.mon ? "is-active" : ""}" aria-pressed="${o.v === SC.mon}">${o.t}</button>`).join("") : "";
}
function closeScreen() {
  $("#screen-modal").hidden = true;
  $("#screen-auto").checked = false; clearInterval(SC.auto); SC.auto = 0;
  if (SC.url) { URL.revokeObjectURL(SC.url); SC.url = null; }
  $("#screen-img").removeAttribute("src"); $("#screen-img").hidden = true;
}
async function capture() {
  if (SC.busy || $("#screen-modal").hidden) return;
  SC.busy = true;
  $("#screen-stage").classList.add("is-busy");
  const w = Math.min(2400, Math.max(800, Math.round(Math.max(screen.width, screen.height) * (window.devicePixelRatio || 1))));
  const ctrl = new AbortController(); const timer = setTimeout(() => ctrl.abort(), 15000);
  try {
    const r = await fetch(`/api/tela/captura?monitor=${encodeURIComponent(SC.mon)}&largura=${w}`, { headers: { "X-Rannov": "1" }, cache: "no-store", credentials: "same-origin", signal: ctrl.signal });
    if (r.status === 401) { location.assign("/login?motivo=sessao"); return; }
    if (!r.ok) { let m = "Falha (HTTP " + r.status + ")"; try { m = (await r.json()).erro || m; } catch (e) { /* */ } throw new Error(m); }
    const blob = await r.blob();
    const url = URL.createObjectURL(blob);
    const img = $("#screen-img");
    img.onload = () => { if (SC.url && SC.url !== url) URL.revokeObjectURL(SC.url); SC.url = url; };
    img.src = url; img.hidden = false;
    $("#screen-msg").hidden = true;
    stamp("#screen-upd");
  } catch (e) {
    $("#screen-msg").textContent = "✕ " + (e.name === "AbortError" ? "O PC demorou para responder" : e.message);
    $("#screen-msg").hidden = false;
  } finally { clearTimeout(timer); SC.busy = false; $("#screen-stage").classList.remove("is-busy"); }
}
function applyZoom() {
  const z = SC.z;
  $("#screen-img").style.transform = `translate(${z.x}px, ${z.y}px) scale(${z.s})`;
  $("#screen-stage").classList.toggle("is-zoomed", z.s > 1.01);
}
function resetZoom() { SC.z = { s: 1, x: 0, y: 0 }; applyZoom(); }
function setupZoom() {
  const st = $("#screen-stage");
  const pts = new Map();
  let base = null, lastTap = 0;
  const clampZ = () => { SC.z.s = Math.min(6, Math.max(1, SC.z.s)); if (SC.z.s === 1) { SC.z.x = 0; SC.z.y = 0; } };
  st.addEventListener("pointerdown", (e) => {
    st.setPointerCapture(e.pointerId);
    pts.set(e.pointerId, { x: e.clientX, y: e.clientY });
    if (pts.size === 1) {
      if (Date.now() - lastTap < 300) { resetZoom(); lastTap = 0; } else lastTap = Date.now();
    }
    base = null;
  });
  st.addEventListener("pointermove", (e) => {
    if (!pts.has(e.pointerId)) return;
    const prev = pts.get(e.pointerId);
    pts.set(e.pointerId, { x: e.clientX, y: e.clientY });
    if (pts.size === 2) {
      const [a, b] = [...pts.values()];
      const dist = Math.hypot(a.x - b.x, a.y - b.y);
      if (!base) base = { dist, s: SC.z.s };
      else { SC.z.s = base.s * dist / base.dist; clampZ(); applyZoom(); }
    } else if (pts.size === 1 && SC.z.s > 1) {
      SC.z.x += e.clientX - prev.x; SC.z.y += e.clientY - prev.y; applyZoom();
    }
  });
  const up = (e) => { pts.delete(e.pointerId); base = null; };
  st.addEventListener("pointerup", up); st.addEventListener("pointercancel", up);
  st.addEventListener("wheel", (e) => { e.preventDefault(); SC.z.s *= e.deltaY < 0 ? 1.15 : 1 / 1.15; clampZ(); applyZoom(); }, { passive: false });
  // gesto nativo do iOS (Safari): evita zoom da página inteira
  ["gesturestart", "gesturechange"].forEach((n) => st.addEventListener(n, (e) => e.preventDefault()));
}

/* =====================================================================
   CASA INTELIGENTE (Controle > CASA)
   ===================================================================== */
const CS = { data: null, busy: false };
const CASA_ICON = { luz: "💡", ar: "❄", tomada: "🔌", ir: "📡", outro: "◇" };
async function loadCasa(force = false) {
  if (CS.busy) return;
  CS.busy = true;
  try { CS.data = await api("/api/casa" + (force ? "?forcar=1" : ""), { timeout: 15000 }); stamp("#casa-upd"); renderCasa(); }
  catch (e) { $("#casa-summary").textContent = "✕ " + e.message; }
  finally { CS.busy = false; }
}
function renderCasa() {
  const d = CS.data || {};
  const p = $("#casa-panel"), list = $("#casa-list");
  if (!d.configurada) {
    p.dataset.state = "unavailable";
    $("#casa-summary").textContent = "○ NÃO CONFIGURADO";
    list.innerHTML = `<div class="casa-empty"><p>○ ${escapeHtml(d.motivo || "Casa inteligente não configurada.")}</p>
      <p class="set-note">Funciona com aparelhos da plataforma <b>Tuya / Smart Life</b> (ex.: Elgin Smart, Primebraz, Positivo pareado no Smart Life). Siga o LEIA-ME, parte CASA INTELIGENTE. Nenhum aparelho é inventado: só aparece o que o PC conseguir ler.</p></div>`;
    return;
  }
  const devs = d.dispositivos || [];
  const on = devs.filter((x) => x.online).length;
  p.dataset.state = on ? "normal" : "warning";
  $("#casa-summary").textContent = `${devs.length} aparelho(s) · ${on} respondendo · ${String(d.modo || "").toUpperCase()}`;
  list.innerHTML = devs.map((x) => {
    const e = x.estado || {};
    const st = !x.online ? `<em class="na">${escapeHtml(x.motivo || "sem resposta")}</em>`
      : [e.ligado === true ? "● LIGADO" : e.ligado === false ? "○ DESLIGADO" : "", e.brilho !== undefined ? `brilho ${e.brilho}%` : "",
        e.temperatura_alvo !== undefined ? `alvo ${e.temperatura_alvo} °C` : "", e.temperatura_ambiente !== undefined ? `ambiente ${e.temperatura_ambiente} °C` : "",
        e.modo ? "modo " + escapeHtml(e.modo) : ""].filter(Boolean).join(" · ") || "sem estado informado";
    const r = new Set(x.recursos || []);
    const dis = x.online ? "" : " disabled";
    let ctl = "";
    if (r.has("ligar")) ctl += `<button type="button" class="tune-btn${e.ligado ? " is-active" : ""}" data-casa="${e.ligado ? "desligar" : "ligar"}"${dis}>${e.ligado ? "DESLIGAR" : "LIGAR"}</button>`;
    if (r.has("brilho")) ctl += `<label class="casa-range">☀<input type="range" min="1" max="100" step="1" value="${e.brilho || 50}" data-casa-range="brilho" aria-label="Brilho"${dis}></label>`;
    if (r.has("cor")) ctl += `<span class="casa-colors">${["vermelho", "laranja", "amarelo", "verde", "ciano", "azul", "roxo", "rosa", "branco"].map((c) => `<button type="button" class="sw-${c}" data-casa="cor" data-valor="${c}" aria-label="${c}"${dis}></button>`).join("")}</span>`;
    if (r.has("temperatura")) ctl += `<span class="casa-temp"><button type="button" class="tune-btn" data-casa="temperatura" data-delta="-1"${dis}>−</button><b>${e.temperatura_alvo !== undefined ? e.temperatura_alvo + "°" : "--"}</b><button type="button" class="tune-btn" data-casa="temperatura" data-delta="1"${dis}>+</button></span>`;
    if (r.has("modo") && (x.modos || []).length) ctl += `<select class="mini-select" data-casa-sel="modo" aria-label="Modo"${dis}>${x.modos.map((m) => `<option value="${escapeHtml(m)}"${m === e.modo ? " selected" : ""}>${escapeHtml(m)}</option>`).join("")}</select>`;
    return `<div class="casa-dev${x.online ? "" : " off"}" data-casa-id="${escapeHtml(x.id)}"><span class="casa-ico">${CASA_ICON[x.tipo] || "◇"}</span>
      <div class="casa-txt"><b>${escapeHtml(x.nome)}</b><small>${st}</small></div><div class="casa-ctl">${ctl}</div></div>`;
  }).join("") || '<p class="empty">Nenhum aparelho importado.</p>';
}
async function casaCmd(id, acao, valor) {
  try {
    const r = await api("/api/casa/comando", { method: "POST", body: { id, acao, valor }, timeout: 15000 });
    say("#control-status", `${r.nome}: ${acao}${valor !== undefined ? " " + valor : ""}`, "ok");
    loadCasa(true);
  } catch (e) { say("#control-status", e.message, "error", 8000); }
}

/* =====================================================================
   CONFIGURAÇÕES > ÍRIS
   ===================================================================== */
function renderMemoria(m) {
  const conv = m.n_mensagens ? `${Math.floor(m.n_mensagens / 2)} troca(s) em ${m.n_dias} dia(s)${m.desde ? " · desde " + String(m.desde).slice(0, 10).split("-").reverse().join("/") : ""}` : "nenhuma ainda";
  $("#mem-summary").textContent = m.n_mensagens || m.n_fatos ? `● ${m.n_fatos} FATO(S) · ${m.n_dias} DIA(S)` : "○ VAZIA";
  $("#mem-conv").textContent = conv;
  $("#mem-nfatos").textContent = String(m.n_fatos);
  $("#mem-tok").textContent = `~${m.tokens_memoria} tokens (fatos e resumos) + a conversa recente`;
  const ul = $("#mem-fatos");
  ul.innerHTML = "";
  (m.fatos || []).slice().reverse().forEach((f) => {
    const li = document.createElement("li");
    const sp = document.createElement("span"); sp.textContent = f.texto; sp.title = "Guardado em " + (f.criado || "");
    const b = document.createElement("button"); b.type = "button"; b.className = "mini-btn"; b.dataset.fato = f.id;
    b.textContent = "✕"; b.title = "Esquecer este fato"; b.setAttribute("aria-label", "Esquecer: " + f.texto);
    li.append(sp, b); ul.append(li);
  });
  if (!(m.fatos || []).length) { const li = document.createElement("li"); li.className = "vazio"; li.textContent = "Nenhum fato guardado. Diga: \"Íris, lembra que…\""; ul.append(li); }
  $("#mem-apagar").disabled = !(m.n_mensagens || m.n_fatos || m.n_resumos);
}
async function loadMemoria() {
  try { renderMemoria(await api("/api/memoria")); } catch (e) { $("#mem-summary").textContent = "--"; }
}
async function memApagarFato(id, btn) {
  btn.disabled = true;
  try { renderMemoria(await api("/api/memoria/fato/apagar", { method: "POST", body: { id } })); say("#settings-status", "Fato esquecido.", "ok"); }
  catch (e) { btn.disabled = false; say("#settings-status", e.message, "error"); }
}
async function memApagarTudo() {
  try {
    const n = await api("/api/memoria/nonce", { method: "POST" });
    renderMemoria(await api("/api/memoria/apagar", { method: "POST", body: { nonce: n.nonce } }));
    try { localStorage.removeItem("rannov_luther_limpo_ate"); } catch (e) { /* */ }
    $("#luther-log").innerHTML = "";
    say("#settings-status", "Memória da Íris apagada.", "ok", 6000);
  } catch (e) { say("#settings-status", e.message, "error", 6000); }
}
async function loadLutherCfg() {
  loadMemoria();
  try {
    const [ia, v, c] = await Promise.all([api("/api/ia"), api("/api/voz"), api("/api/casa")]);
    $("#ia-summary").textContent = ia.configurada ? "● PRONTO" : "○ SEM CHAVE";
    $("#ia-key").textContent = ia.configurada ? (ia.origem_chave === "arquivo" ? "configurada (arquivo no PC)" : "configurada (variável do Windows)") : "não configurada — veja o LEIA-ME";
    $("#ia-key").classList.toggle("na", !ia.configurada);
    $("#ia-model").textContent = ia.modelo;
    $("#ia-usage").textContent = `${ia.usadas_hoje} de ${ia.limite_por_dia} (máx. ${ia.limite_por_minuto}/min)`;
    const on = v.habilitada;
    $("#voz-summary").textContent = { desligada: "○ DESLIGADA", aguardando: "● OUVINDO", ocupada: "● ATENDENDO", conversa: "● CONVERSANDO", iniciando: "… INICIANDO", indisponivel: "▲ FALTA INSTALAR", erro: "✕ ERRO" }[v.estado] || v.estado;
    $("#voz-on").hidden = on; $("#voz-off").hidden = !on;
    if (document.activeElement !== $("#voz-frases")) $("#voz-frases").value = (v.frases_ativacao || []).join(", ");
    $("#voz-falar").checked = !!v.falar_respostas_pc; $("#voz-alarmes").checked = !!v.falar_alarmes_pc;
    $("#voz-conversa").checked = !!v.modo_conversa;
    const enc = $("#voz-encerrar-cmd"); if (enc) enc.checked = v.encerrar_apos_comando !== false;
    renderTTS(v);
    renderFluida(v);
    const dep = v.dependencias || {};
    const fl = v.fluida || {};
    let note = v.motivo ? "▲ " + v.motivo + ". " : "";
    if (v.motor_escuta === "fluida" && fl.motor_em_uso === "classica" && fl.motivo) note += "▲ " + fl.motivo + " ";
    if (!dep.pronta) note += `Para usar: instalar ${(dep.faltam_pacotes || []).join(" e ") || "—"}${dep.modelo_ok ? "" : " e o modelo de voz em " + dep.modelo_pasta} (LEIA-ME, parte VOZ). `;
    note += v.microfone ? `Microfone: ${v.microfone}. ` : "";
    const tt = v.tts || {};
    note += `Voz no PC agora: ${tt.motor_ativo === "piper" ? "Piper (" + (tt.voz || "") + ")" : tt.motor_ativo === "windows" ? "voz do Windows" : "simulada (teste)"}${tt.aviso ? " — " + tt.aviso : ""}. `;
    note += "O som é analisado só no PC; só o texto do pedido vai para a Anthropic.";
    $("#voz-note").textContent = note;
    $("#casa-cfg").textContent = c.configurada ? `● ${(c.dispositivos || []).length} APARELHO(S)` : "○ NÃO CONFIGURADO";
    $("#casa-cfg-note").textContent = c.configurada ? `Tuya (${c.modo}). Controle em CONTROLE > CASA ou pedindo à Íris.` : (c.motivo || "Não configurado") + " Marcas Tuya/Smart Life.";
    $("#tts-local").checked = localTTS();
    renderSoundState();
  } catch (e) { say("#settings-status", e.message, "error"); }
}
const segs = (ms) => (ms == null ? "--" : (ms / 1000).toFixed(1).replace(".", ",") + " s");
function renderFluida(v) {
  const f = v.fluida || {};
  const em = f.motor_em_uso;
  const quer = v.motor_escuta || "fluida";
  let sum;
  if (!v.habilitada) sum = "○ DESLIGADA";
  else if (em === "fluida") sum = f.ativa ? "● FLUIDA ATIVA" : "… INICIANDO";
  else if (em === "classica") sum = quer === "fluida" ? "▲ USANDO A CLÁSSICA" : "● CLÁSSICA";
  else if (em === "simulado") sum = "● SIMULADA (TESTE)";
  else sum = v.estado === "iniciando" ? "… CARREGANDO" : "○ PARADA";
  $("#fl-summary").textContent = sum;
  $("#fl-summary").classList.toggle("is-warn", em === "classica" && quer === "fluida");
  $$("#fl-motor [data-escuta]").forEach((b) => { const on = b.dataset.escuta === quer; b.classList.toggle("is-active", on); b.setAttribute("aria-pressed", String(on)); });
  const disp = f.dispositivo === "cuda" ? "placa de vídeo" : f.dispositivo === "cpu" ? "processador" : "";
  $("#fl-stt").textContent = f.stt ? `Whisper ${String(f.stt).replace(/^whisper-/, "")} · ${disp} (${f.precisao})` : (quer === "fluida" ? "não carregado" : "vosk (clássica)");
  const u = f.ultima || {};
  $("#fl-lat").textContent = u.fim_fala_ate_som_ms != null ? `${segs(u.fim_fala_ate_som_ms)} (média ${segs(f.media_ms)})` : "ainda sem medida";
  $("#fl-lat-det").textContent = u.fim_fala_ate_som_ms != null
    ? `espera ${segs(u.fim_turno_ms)} · Whisper ${segs(u.stt_ms)} · IA ${segs(u.ia_1o_texto_ms)} · voz ${segs(u.tts_1o_som_ms)}` : "--";
  $("#fl-turnos").textContent = `${f.turnos || 0} fala(s) · ${f.interrupcoes || 0} interrupção(ões)`;
  $("#fl-barge").checked = !!v.interromper_falando;
  const sil = $("#fl-silencio");
  if (document.activeElement !== sil) sil.value = ((v.silencio_fim_ms || 1200) / 1000).toFixed(1);
  $("#fl-silencio-val").textContent = segs(Number(sil.value) * 1000);
  if (document.activeElement !== $("#fl-disp")) $("#fl-disp").value = v.dispositivo_stt || "auto";
  let note = "";
  if (quer === "fluida" && em === "classica" && f.motivo) note += "▲ " + f.motivo + " ";
  else if (quer === "fluida" && (f.falta || []).length) note += "▲ Falta para a escuta fluida: " + f.falta.join("; ") + " (LEIA-ME, parte ESCUTA FLUIDA). ";
  if (f.motivo_gpu && f.dispositivo === "cpu" && v.dispositivo_stt !== "cpu") note += "Placa de vídeo não usada: " + f.motivo_gpu + ". ";
  note += "Fale normalmente: a Íris espera você terminar (pausas e frases que acabam em \"e\", \"mas\", \"que\" ganham mais tempo). ";
  note += v.interromper_falando ? "Para interromper, fale por cima. Sem fone, se ele se interromper sozinho, abaixe o volume ou desligue a opção acima." : "Interromper falando está desligado: espere ele terminar ou toque em PARAR.";
  $("#fl-note").textContent = note;
}
function renderTTS(v) {
  const t = v.tts || {};
  const motor = v.motor_voz || "piper";
  $$("#tts-motor [data-motor]").forEach((b) => { const on = b.dataset.motor === motor; b.classList.toggle("is-active", on); b.setAttribute("aria-pressed", String(on)); });
  const sel = $("#tts-voz");
  const vozes = t.vozes_piper || [];
  if (document.activeElement !== sel) {
    sel.innerHTML = vozes.length ? vozes.map((n) => `<option value="${escapeHtml(n)}">${escapeHtml(n.replace(/^pt_BR-/, "").replace(/-/g, " "))}</option>`).join("") : '<option value="">nenhuma voz instalada</option>';
    sel.value = (t.motor_ativo === "piper" ? t.voz : (v.voz_piper || vozes[0])) || "";
  }
  sel.disabled = !vozes.length || motor !== "piper";
  const vel = $("#tts-vel");
  if (document.activeElement !== vel) vel.value = String(v.velocidade || 0.85);
  showVel(Number(vel.value));
  const ativo = t.motor_ativo === "piper" ? "PIPER" : t.motor_ativo === "windows" ? "WINDOWS" : "SIMULADO";
  $("#tts-summary").textContent = (t.motor_ativo === motor || (motor === "windows" && t.motor_ativo !== "piper") ? "● " : "▲ ") + ativo;
  $("#tts-info").textContent = `Falando com: ${ativo}${t.voz ? " · " + t.voz : ""}`;
  let note = t.aviso ? "▲ " + t.aviso + " " : "";
  if (!t.piper_instalado) note += "Para a voz nova: instale o Piper (LEIA-ME, parte VOZ PIPER). ";
  else if (!vozes.length) note += "Piper instalado, mas falta uma voz em piper\\vozes (LEIA-ME, parte VOZ PIPER). ";
  note += "Piper roda no PC, sem internet.";
  $("#tts-note").textContent = note;
}
function showVel(x) {
  const txt = x <= 0.75 ? "bem rápido" : x < 0.95 ? "um pouco rápido" : x <= 1.05 ? "normal" : "mais devagar";
  $("#tts-vel-val").textContent = `${x.toFixed(2).replace(".", ",")} · ${txt}`;
}
async function vozLigar() {
  try {
    const n = await api("/api/voz/nonce", { method: "POST" });
    await api("/api/voz/escuta", { method: "POST", body: { ligar: true, nonce: n.nonce } });
    say("#settings-status", "Escuta do PC ligada. Diga a frase de ativação perto do microfone do PC.", "ok", 7000);
  } catch (e) { say("#settings-status", e.message, "error"); }
  loadLutherCfg();
}
async function vozCfg(body, okText) {
  try { await api("/api/voz/config", { method: "PUT", body }); say("#settings-status", okText, "ok"); }
  catch (e) { say("#settings-status", e.message, "error", 8000); }
  loadLutherCfg();
}

/* =====================================================================
   LIGAÇÕES
   ===================================================================== */
function setupV7() {
  // som: qualquer toque libera o áudio (iOS)
  ["pointerdown", "touchend", "keydown"].forEach((n) => document.addEventListener(n, unlockSound, { passive: true }));
  document.addEventListener("click", (ev) => {
    if (ev.target.closest("[data-sound-unlock]")) { unlockSound(); setTimeout(() => beep(880, 0.12), 150); }
    if (ev.target.closest("[data-luther-open]")) openLuther();
    if (ev.target.closest("[data-screen-open]")) { openScreen(); }
  });
  renderSoundState();

  // agenda
  $("#clock-btn").addEventListener("click", () => openAgenda());
  $("#agenda-close").addEventListener("click", closeAgenda);
  $("#agenda-modal").addEventListener("click", (ev) => { if (ev.target.id === "agenda-modal") closeAgenda(); });
  $("#cal-prev").addEventListener("click", () => { AG.month = new Date(AG.month.getFullYear(), AG.month.getMonth() - 1, 1); loadAgenda(); });
  $("#cal-next").addEventListener("click", () => { AG.month = new Date(AG.month.getFullYear(), AG.month.getMonth() + 1, 1); loadAgenda(); });
  $("#cal-today").addEventListener("click", () => openAgenda());
  $("#cal-grid").addEventListener("click", (ev) => {
    const b = ev.target.closest("[data-day]"); if (!b) return;
    AG.day = b.dataset.day; closeForm();
    const d = fromIso(AG.day);
    if (d.getMonth() !== AG.month.getMonth()) { AG.month = new Date(d.getFullYear(), d.getMonth(), 1); loadAgenda(); } else { renderCalendar(); renderDay(); }
  });
  $("#day-add-ev").addEventListener("click", () => openForm("evento"));
  $("#day-add-task").addEventListener("click", () => openForm("tarefa"));
  $$("[data-ag-tipo]").forEach((b) => b.addEventListener("click", () => { AG.tipo = b.dataset.agTipo; $$("[data-ag-tipo]").forEach((x) => x.classList.toggle("is-active", x === b)); }));
  $("#ag-form").addEventListener("submit", saveForm);
  $("#ag-cancel").addEventListener("click", closeForm);
  $("#ag-delete").addEventListener("click", deleteItem);
  $("#day-list").addEventListener("click", (ev) => {
    const li = ev.target.closest("li[data-id]"); if (!li) return;
    if (ev.target.closest("[data-check]")) { toggleDone(li); return; }
    if (ev.target.closest("[data-edit]")) {
      const o = AG.data.find((x) => x.id === li.dataset.id);
      if (o) openForm(o.tipo, o);
    }
  });

  // alarme
  $("#alarm-dismiss").addEventListener("click", () => answerAlarm("dispensar"));
  $$("[data-snooze]").forEach((b) => b.addEventListener("click", () => answerAlarm("soneca", Number(b.dataset.snooze))));
  $("#alarm-sound").addEventListener("click", () => { unlockSound(); setTimeout(() => { if (L7.alarm.current) alarmSoundStart(); }, 200); });

  // Íris
  $("#luther-close").addEventListener("click", closeLuther);
  $("#luther-drawer").addEventListener("click", (ev) => { if (ev.target.id === "luther-drawer") closeLuther(); });
  $("#luther-form").addEventListener("submit", (ev) => { ev.preventDefault(); const t = $("#luther-input").value; $("#luther-input").value = ""; askLuther(t); });
  $("#luther-mic").addEventListener("click", startListening);
  $("#luther-clear").addEventListener("click", () => {
    // v10: só limpa a TELA. A memória da Íris não é apagada (isso fica em CONFIGURAÇÕES > ÍRIS > MEMÓRIA).
    try { localStorage.setItem("rannov_luther_limpo_ate", String(Date.now())); } catch (e) { /* */ }
    $("#luther-log").innerHTML = "";
    loadHistory();
    showHint("Tela limpa. A Íris continua lembrando da conversa (apagar a memória: CONFIGURAÇÕES > ÍRIS > MEMÓRIA).", "info");
  });
  $("#luther-quick").addEventListener("click", (ev) => { const b = ev.target.closest("[data-ask]"); if (b) askLuther(b.dataset.ask); });
  $("#jarvis-close").addEventListener("click", dismissJarvis);
  $("#jarvis-x").addEventListener("click", (ev) => { ev.stopPropagation(); if (irisModo()) setIrisModo(false); else dismissJarvis(); });
  const btModo = $("#luther-modo");
  if (btModo) btModo.addEventListener("click", () => { const on = !irisModo(); if (on) closeLuther(); setIrisModo(on, true); });
  if (localStorage.getItem("iris.modo") === "1") setIrisModo(true, false);
  // v11: no modo voz, tocar/clicar no fundo fecha (o núcleo não pega cliques)
  $("#jarvis").addEventListener("click", (ev) => {
    const j = $("#jarvis");
    if (irisModo()) return;                              // modo Íris: clicar no fundo não fecha
    if (j.classList.contains("is-voz") && (ev.target === j || ev.target.closest(".j-stage, .j-orb"))) dismissJarvis();
  });
  $("#jarvis-chat").addEventListener("click", () => { hideJarvis(0); openLuther(); });
  $("#jarvis-stop").addEventListener("click", () => { api("/api/voz/parar-fala", { method: "POST" }).catch(() => {}); if ("speechSynthesis" in window) speechSynthesis.cancel(); });

  // tela
  $("#screen-close").addEventListener("click", closeScreen);
  $("#screen-modal").addEventListener("click", (ev) => { if (ev.target.id === "screen-modal") closeScreen(); });
  $("#screen-reload").addEventListener("click", capture);
  $("#screen-mons").addEventListener("click", (ev) => { const b = ev.target.closest("[data-mon]"); if (!b) return; SC.mon = b.dataset.mon; renderMons(); resetZoom(); capture(); });
  $("#screen-auto").addEventListener("change", (ev) => { clearInterval(SC.auto); SC.auto = ev.target.checked ? setInterval(() => { if (!document.hidden) capture(); }, 3000) : 0; });
  setupZoom();

  // casa
  $("#casa-reload").addEventListener("click", () => loadCasa(true));
  $("#casa-list").addEventListener("click", (ev) => {
    const b = ev.target.closest("[data-casa]"); if (!b || b.disabled) return;
    const id = b.closest("[data-casa-id]").dataset.casaId;
    if (b.dataset.casa === "temperatura") {
      const dev = (CS.data.dispositivos || []).find((x) => x.id === id);
      const atual = dev && dev.estado && dev.estado.temperatura_alvo;
      if (typeof atual === "number") casaCmd(id, "temperatura", atual + Number(b.dataset.delta));
      return;
    }
    casaCmd(id, b.dataset.casa, b.dataset.valor);
  });
  $("#casa-list").addEventListener("change", (ev) => {
    const id = ev.target.closest("[data-casa-id]") && ev.target.closest("[data-casa-id]").dataset.casaId;
    if (!id) return;
    if (ev.target.dataset.casaRange) casaCmd(id, ev.target.dataset.casaRange, Number(ev.target.value));
    if (ev.target.dataset.casaSel) casaCmd(id, ev.target.dataset.casaSel, ev.target.value);
  });

  // configurações > ÍRIS
  SUBTAB_TITLE.luther = "Íris";
  SUBTAB_HINT.luther = "Assistente com IA (Anthropic). A chave fica só no PC. Nada destrutivo pode ser feito pela Íris.";
  setupHold($("#voz-on"), { ms: HOLD_MS, onDone: vozLigar, status: "#settings-status" });
  setupHold($("#mem-apagar"), { ms: HOLD_MS, onDone: memApagarTudo, status: "#settings-status" });
  $("#mem-fatos").addEventListener("click", (ev) => {
    const b = ev.target.closest("[data-fato]"); if (!b || b.disabled) return;
    memApagarFato(Number(b.dataset.fato), b);
  });
  $("#voz-off").addEventListener("click", async () => { try { await api("/api/voz/escuta", { method: "POST", body: { ligar: false } }); say("#settings-status", "Escuta do PC desligada", "ok"); } catch (e) { say("#settings-status", e.message, "error"); } loadLutherCfg(); });
  $("#voz-frases-form").addEventListener("submit", (ev) => { ev.preventDefault(); vozCfg({ frases_ativacao: $("#voz-frases").value.split(",").map((x) => x.trim()).filter(Boolean) }, "Frase de ativação salva"); });
  $("#voz-falar").addEventListener("change", (ev) => vozCfg({ falar_respostas_pc: ev.target.checked }, "Salvo"));
  $("#fl-motor").addEventListener("click", (ev) => { const b = ev.target.closest("[data-escuta]"); if (b) vozCfg({ motor_escuta: b.dataset.escuta }, b.dataset.escuta === "fluida" ? "Escuta fluida (reiniciando a escuta…)" : "Escuta clássica (reiniciando a escuta…)"); });
  $("#fl-barge").addEventListener("change", (ev) => vozCfg({ interromper_falando: ev.target.checked }, ev.target.checked ? "Interromper falando: ligado" : "Interromper falando: desligado"));
  $("#fl-silencio").addEventListener("input", (ev) => { $("#fl-silencio-val").textContent = segs(Number(ev.target.value) * 1000); });
  $("#fl-silencio").addEventListener("change", (ev) => vozCfg({ silencio_fim_ms: Math.round(Number(ev.target.value) * 1000) }, "Silêncio: " + segs(Number(ev.target.value) * 1000)));
  $("#fl-disp").addEventListener("change", (ev) => vozCfg({ dispositivo_stt: ev.target.value }, "Salvo (reiniciando a escuta…)"));
  $("#voz-conversa").addEventListener("change", (ev) => vozCfg({ modo_conversa: ev.target.checked }, ev.target.checked ? "Modo conversa ligado" : "Modo conversa desligado"));
  const encCmd = $("#voz-encerrar-cmd"); if (encCmd) encCmd.addEventListener("change", (ev) => vozCfg({ encerrar_apos_comando: ev.target.checked }, ev.target.checked ? "Encerrar após comando ligado" : "Encerrar após comando desligado"));
  $("#tts-motor").addEventListener("click", (ev) => { const b = ev.target.closest("[data-motor]"); if (b) vozCfg({ motor_voz: b.dataset.motor }, b.dataset.motor === "piper" ? "Voz: Piper" : "Voz: Windows"); });
  $("#tts-voz").addEventListener("change", (ev) => { if (ev.target.value) vozCfg({ voz_piper: ev.target.value }, "Voz trocada"); });
  $("#tts-vel").addEventListener("input", (ev) => showVel(Number(ev.target.value)));
  $("#tts-vel").addEventListener("change", (ev) => vozCfg({ velocidade: Number(ev.target.value) }, "Velocidade salva"));
  $("#tts-testar").addEventListener("click", async () => {
    const b = $("#tts-testar"); b.disabled = true;
    try { const r = await api("/api/voz/testar", { method: "POST" }); say("#settings-status", `Falando no PC com ${r.tts.motor_ativo === "piper" ? "Piper" : "a voz do Windows"}…`, "ok"); }
    catch (e) { say("#settings-status", e.message, "error"); }
    finally { setTimeout(() => { b.disabled = false; }, 2000); }
  });
  $("#voz-alarmes").addEventListener("change", (ev) => vozCfg({ falar_alarmes_pc: ev.target.checked }, "Salvo"));
  $("#tts-local").addEventListener("change", (ev) => { localStorage.setItem("rannov_tts_local", ev.target.checked ? "1" : "0"); if (ev.target.checked) speakLocal("Pronto. Vou ler as respostas aqui."); });
  $("#sound-unlock").addEventListener("click", () => { unlockSound(); setTimeout(() => beep(880, 0.15), 150); });
  $("#alarm-test").addEventListener("click", async () => { unlockSound(); try { await api("/api/alarmes/testar", { method: "POST" }); pollEvents(); } catch (e) { say("#settings-status", e.message, "error"); } });

  // ganchos nas funções do app.js
  const origSubtab = showSubtab;
  showSubtab = function (name) { origSubtab(name); if (name === "luther") loadLutherCfg(); };
  const origCtab = showControlTab;
  showControlTab = function (name) { origCtab(name); if (name === "casa") loadCasa(); };
  AUTO.push({ when: () => document.body.dataset.currentView === "control" && controlTab === "casa", every: 6000, run: () => loadCasa() });
  AUTO.push({ when: () => !$("#agenda-modal").hidden, every: 30000, run: () => loadAgenda() });

  document.addEventListener("keydown", (ev) => {
    if (ev.key !== "Escape") return;
    if (!$("#screen-modal").hidden) closeScreen();
    else if (!$("#luther-drawer").hidden) closeLuther();
    else if (!$("#agenda-modal").hidden) closeAgenda();
    else if (irisModo()) setIrisModo(false);
    else if (!$("#jarvis").hidden) dismissJarvis();
  });
  document.addEventListener("visibilitychange", () => { if (!document.hidden) pollEvents(); });

  pollEvents(); scheduleEvents();
  updateClockBadge();
  setInterval(updateClockBadge, 5 * 60 * 1000);
}
setupV7();
