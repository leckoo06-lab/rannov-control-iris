/* RANNOV CONTROL — v12.2: NAVEGAR para escolher pasta, aba CASA (conectores Tuya na rede de casa) e aba MINHAS IAs.
 * Usa as funções globais do app.js / v12.js ($, $$, api, say, call, esc, setupHold, HOLD_MS, showSubtab, ST).
 * Nada sensível fica no navegador: a chave local do aparelho só é enviada ao salvar e nunca volta. */
"use strict";

const V122 = { nav: null, editando: null };
const usd = (v) => (v == null ? "—" : "US$ " + (v < 0.01 && v > 0 ? v.toFixed(4) : v.toFixed(2)).replace(".", ","));
const iaNum = (n) => Number(n || 0).toLocaleString("pt-BR");
const hora = (q) => { try { const d = new Date(q); return d.toLocaleString("pt-BR", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" }); } catch (e) { return q; } };

/* ---------------------------------------------------------------- pastas: navegar */
async function navIr(caminho) {
  const q = caminho ? `?caminho=${encodeURIComponent(caminho)}` : "";
  const d = await call(() => api("/api/arquivos/navegar" + q, { timeout: 15000 }));
  if (!d) return;
  V122.nav = d;
  $("#ar-nav-path").textContent = d.caminho || "Este PC";
  $("#ar-nav-up").disabled = !d.caminho;
  $("#ar-nav-chips").innerHTML = d.caminho ? "" : [...(d.unidades || []), ...(d.atalhos || [])].map((u) => `<button type="button" class="mini-btn" data-nav="${esc(u.caminho)}">${esc(u.nome)}</button>`).join("");
  $("#ar-nav-list").innerHTML = d.caminho ? ((d.pastas || []).map((p) => `<li><button type="button" class="nav-item${p.pode_liberar ? "" : " bloq"}" data-nav="${esc(p.caminho)}" title="${esc(p.motivo || "")}">📁 ${esc(p.nome)}</button></li>`).join("") || '<li class="empty">Sem subpastas.</li>') + (d.cortado ? '<li class="empty">Lista cortada (pasta muito grande).</li>' : "") : "";
  const usar = $("#ar-nav-usar");
  usar.disabled = !d.caminho || !d.pode_liberar;
  $("#ar-nav-msg").textContent = !d.caminho ? "Escolha um disco ou atalho." : d.liberada ? "Esta pasta já está liberada." : d.pode_liberar ? "Pode liberar esta pasta." : "Não pode liberar: " + d.motivo;
}
function setupNavegar() {
  $("#ar-nav").addEventListener("click", () => {
    const box = $("#ar-nav-box"), abrir = box.hidden;
    box.hidden = !abrir; $("#ar-nav").setAttribute("aria-expanded", abrir ? "true" : "false");
    if (abrir) navIr($("#ar-caminho").value.trim() || null);
  });
  $("#ar-nav-box").addEventListener("click", (ev) => { const b = ev.target.closest("[data-nav]"); if (b) navIr(b.dataset.nav); });
  $("#ar-nav-up").addEventListener("click", () => navIr(V122.nav && V122.nav.acima ? V122.nav.acima : null));
  $("#ar-nav-usar").addEventListener("click", () => {
    if (!V122.nav || !V122.nav.caminho) return;
    $("#ar-caminho").value = V122.nav.caminho;
    $("#ar-nav-box").hidden = true; $("#ar-nav").setAttribute("aria-expanded", "false");
    $("#ar-add").focus();
    say(ST, "Pasta escolhida. Agora SEGURE o botão para liberar.", "ok");
  });
}

/* ---------------------------------------------------------------- CASA: conectores */
function renderConectores(d) {
  if (!d) return;
  $("#cs-lib").textContent = d.tinytuya ? `instalado (${d.tinytuya})` : "NÃO instalado (veja o LEIA-ME: pip install tinytuya)";
  $("#cs-lib").classList.toggle("na", !d.tinytuya);
  $("#cs-ligada").checked = d.habilitada;
  $("#cs-n").textContent = String(d.aparelhos.length);
  $("#cs-summary").textContent = !d.habilitada ? "DESLIGADA" : d.aparelhos.length ? `${d.aparelhos.length} APARELHO(S)` : "SEM APARELHOS";
  $("#cs-varrer").disabled = !d.tinytuya;
  $("#cs-lista-n").textContent = String(d.aparelhos.length);
  $("#cs-lista").innerHTML = d.aparelhos.length ? d.aparelhos.map((a) => `<li data-cs-item="${esc(a.id)}"><span><b>${esc(a.nome)}</b><small>${esc(a.tipo)} · ${esc(a.ip || "sem IP")} · v${esc(a.versao)}${a.tem_chave ? "" : " · SEM CHAVE"} · <em class="cs-st" data-cs-st="${esc(a.id)}">não testado</em></small></span>
    <span class="cs-btns"><button type="button" class="mini-btn" data-cs-testar="${esc(a.id)}">TESTAR</button><button type="button" class="mini-btn" data-cs-cmd="ligar" data-id="${esc(a.id)}">LIGAR</button><button type="button" class="mini-btn" data-cs-cmd="desligar" data-id="${esc(a.id)}">DESLIGAR</button><button type="button" class="mini-btn" data-cs-editar="${esc(a.id)}">EDITAR</button><button type="button" class="hold mini-btn" data-cs-del="${esc(a.id)}" title="Segure para remover"><i class="fill" aria-hidden="true"></i><span>REMOVER</span></button></span></li>`).join("") : '<li class="empty">Nenhum aparelho. Procure na rede ou adicione à mão.</li>';
  V122.aparelhos = d.aparelhos;
  $$("[data-cs-del]").forEach((b) => setupHold(b, { ms: HOLD_MS, status: ST, onDone: async () => {
    const r = await call(async () => { const n = await api("/api/casa/aparelhos/nonce", { method: "POST" }); return api("/api/casa/aparelhos/remover", { method: "POST", body: { id: b.dataset.csDel, nonce: n.nonce } }); }, "Aparelho removido");
    if (r) renderConectores(r);
  } }));
}
async function loadConectores() { renderConectores(await call(() => api("/api/casa/conectores"))); }
function csMarcar(id, online, txt) {
  const e = document.querySelector(`[data-cs-st="${CSS.escape(id)}"]`);
  if (e) { e.textContent = txt; e.classList.toggle("ok", !!online); e.classList.toggle("off", !online); }
}
function csPreencher(a) {
  V122.editando = a ? a.id : null;
  $("#cs-form-modo").textContent = a && a.ja ? "EDITANDO" : "NOVO";
  $("#cs-nome").value = (a && a.nome) || ""; $("#cs-id").value = (a && a.id) || ""; $("#cs-ip").value = (a && a.ip) || "";
  $("#cs-versao").value = (a && a.versao) || "3.3"; if (a && a.tipo) $("#cs-tipo").value = a.tipo; $("#cs-chave").value = "";
  $("#cs-id").readOnly = !!(a && a.ja);
}
function setupCasa() {
  $("#cs-ligada").addEventListener("change", async (ev) => { const r = await call(() => api("/api/casa/conectores", { method: "PUT", body: { habilitada: ev.target.checked } }), ev.target.checked ? "Casa ligada" : "Casa desligada"); if (r) renderConectores(r); else ev.target.checked = !ev.target.checked; });
  $("#cs-varrer").addEventListener("click", async (ev) => {
    const b = ev.currentTarget; b.disabled = true; b.textContent = "PROCURANDO…";
    const r = await call(() => api("/api/casa/varrer", { method: "POST", timeout: 45000 }));
    b.disabled = false; b.textContent = "PROCURAR NA REDE";
    if (!r) return;
    V122.achados = r.encontrados;
    $("#cs-achados").innerHTML = r.encontrados.length ? r.encontrados.map((a, i) => `<li><span><b>${esc(a.nome || "Aparelho Tuya")}</b><small>${esc(a.ip)} · v${esc(a.versao)} · ${esc(a.id)}</small></span>${a.ja_adicionado ? '<em class="cs-st ok">já cadastrado</em>' : `<button type="button" class="mini-btn" data-cs-achado="${i}">ADICIONAR</button>`}</li>`).join("") : '<li class="empty">Nada achado. O aparelho está ligado e na mesma rede? O firewall do Windows liberou o Python?</li>';
    say(ST, `${r.encontrados.length} aparelho(s) achado(s)` + (r.ip_atualizado.length ? ` · IP atualizado: ${r.ip_atualizado.map((x) => x.nome).join(", ")}` : ""), "ok");
    if (r.ip_atualizado.length) loadConectores();
  });
  $("#cs-achados").addEventListener("click", (ev) => { const b = ev.target.closest("[data-cs-achado]"); if (!b) return; const a = V122.achados[Number(b.dataset.csAchado)]; csPreencher({ id: a.id, ip: a.ip, versao: a.versao }); $("#cs-nome").focus(); });
  $("#cs-limpar").addEventListener("click", () => csPreencher(null));
  $("#cs-form").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const body = { id: $("#cs-id").value.trim(), nome: $("#cs-nome").value.trim(), ip: $("#cs-ip").value.trim(), versao: $("#cs-versao").value, tipo: $("#cs-tipo").value };
    const ch = $("#cs-chave").value; if (ch) body.chave = ch;
    const r = await call(() => api("/api/casa/aparelhos", { method: "POST", body }), "Aparelho salvo");
    $("#cs-chave").value = "";
    if (r) { csPreencher(null); renderConectores(r.conectores); }
  });
  $("#cs-lista").addEventListener("click", async (ev) => {
    const t = ev.target.closest("[data-cs-testar]"), c = ev.target.closest("[data-cs-cmd]"), e = ev.target.closest("[data-cs-editar]");
    if (t) {
      t.disabled = true; csMarcar(t.dataset.csTestar, false, "testando…");
      const r = await call(() => api("/api/casa/testar", { method: "POST", body: { id: t.dataset.csTestar }, timeout: 20000 }));
      t.disabled = false;
      if (r) csMarcar(r.id, r.online, r.online ? `respondeu em ${r.ms} ms${r.estado && r.estado.ligado != null ? (r.estado.ligado ? " · ligado" : " · desligado") : ""}` : `sem resposta (${r.motivo})`);
      else csMarcar(t.dataset.csTestar, false, "erro");
    } else if (c) {
      c.disabled = true;
      const r = await call(() => api("/api/casa/comando", { method: "POST", body: { id: c.dataset.id, acao: c.dataset.csCmd }, timeout: 20000 }));
      c.disabled = false;
      if (r) csMarcar(c.dataset.id, true, c.dataset.csCmd === "ligar" ? "ligou" : "desligou");
      else csMarcar(c.dataset.id, false, "sem resposta");
    } else if (e) {
      const a = (V122.aparelhos || []).find((x) => x.id === e.dataset.csEditar);
      if (a) { csPreencher(Object.assign({ ja: true }, a)); $("#cs-form-card").scrollIntoView({ block: "start", behavior: "smooth" }); }
    }
  });
}

/* ---------------------------------------------------------------- MINHAS IAs */
function renderIas(d) {
  if (!d) return;
  const t = d.totais, cols = ["hoje", "7_dias", "mes"];
  const linha = (rot, f) => `<tr><th>${rot}</th>${cols.map((c) => `<td>${f(t[c])}</td>`).join("")}</tr>`;
  $("#ia-totais").innerHTML = linha("Pedidos", (x) => iaNum(x.pedidos) + (x.falhas ? ` <small>(${x.falhas} falhas)</small>` : "")) +
    linha("Tokens entrada", (x) => iaNum(x.tokens_entrada)) + linha("· do cache", (x) => iaNum(x.tokens_cache)) +
    linha("Tokens saída", (x) => iaNum(x.tokens_saida)) + linha("Buscas web", (x) => iaNum(x.buscas)) +
    linha("Custo (ESTIMATIVA)", (x) => usd(x.custo_usd) + (x.sem_preco ? " <small>+?</small>" : ""));
  $("#ias-summary").textContent = `HOJE ${usd(t.hoje.custo_usd)} (ESTIM.)`;
  $("#ia-precos").textContent = `Preços: ${d.precos.fonte}. ${d.precos.observacao}`;
  $("#ia-saldo-txt").textContent = d.saldo.texto;
  $("#ia-saldo-link").href = d.saldo.link;
  $("#ia-saldo").textContent = "SALDO: INDISPONÍVEL";
  const o = d.orcamento;
  $("#ia-gasto").textContent = `${usd(o.gasto_estimado_mes_usd)} (estimativa)` + (o.mensal_usd ? ` de ${usd(o.mensal_usd)} · ${String(o.percentual).replace(".", ",")}%` : "");
  if (document.activeElement !== $("#ia-orc")) $("#ia-orc").value = o.mensal_usd || "";
  const bar = $("#ia-barra"); bar.style.width = o.mensal_usd ? Math.min(100, o.percentual) + "%" : "0"; bar.classList.toggle("alto", (o.percentual || 0) >= 80);
  const m = d.modelos, c = m.cerebro || {};
  $("#ia-cerebro").textContent = c.ativo ? `AGORA: ${String(c.ativo).toUpperCase()}` : (c.modo || "--").toUpperCase();
  $("#ia-modelos").innerHTML = [["CLAUDE (NUVEM)", m.nuvem], ["ESPECIALISTA", m.especialista], ["OLLAMA (NO PC)", m.local], ["MODO DO CÉREBRO", c.modo ? `${c.modo}${c.motivo ? " · " + c.motivo : ""}` : null]]
    .map(([k, v]) => `<div><dt>${k}</dt><dd>${esc(v || "—")}</dd></div>`).join("");
  $("#ia-recentes-n").textContent = String(d.recentes.length);
  $("#ia-recentes").innerHTML = d.recentes.length ? d.recentes.map((e) => `<li class="${e.status === "ok" ? "" : "falhou"}"><span><b>${esc(e.quem)}${e.modelo ? ` · ${esc(e.modelo)}` : ""}</b><small>${esc(hora(e.quando))} · ${esc(e.o_que || "")} · ${e.status === "ok" ? "terminou ✓" : "falhou: " + esc(e.resultado)}${e.tokens_entrada || e.tokens_saida ? ` · ${iaNum(e.tokens_entrada)} entrada (${iaNum(e.tokens_cache)} cache) / ${iaNum(e.tokens_saida)} saída` : ""}${e.buscas ? ` · ${e.buscas} busca(s)` : ""}${e.custo_usd != null && (e.tokens_entrada || e.buscas) ? ` · ${e.custo_usd === 0 ? "grátis (no PC)" : "≈ " + usd(e.custo_usd)}` : ""}</small></span></li>`).join("") : '<li class="empty">Nenhum pedido registrado ainda.</li>';
}
async function loadIas() { renderIas(await call(() => api("/api/ias", { timeout: 20000 }))); }
function setupIas() {
  $("#ia-reload").addEventListener("click", loadIas);
  $("#ia-orc").addEventListener("change", async (ev) => { const v = ev.target.value === "" ? null : Number(ev.target.value); if (await call(() => api("/api/ias/orcamento", { method: "PUT", body: { valor: v } }), v ? "Orçamento salvo" : "Orçamento retirado")) loadIas(); });
}

function setupV122() {
  SUBTAB_TITLE.casa = "Conectores da casa";
  SUBTAB_HINT.casa = "Lâmpadas, tomadas e interruptores Tuya pela rede de casa. As chaves ficam só no PC; cada mudança vai para o registro.";
  SUBTAB_TITLE.ias = "Minhas IAs";
  SUBTAB_HINT.ias = "Quem fez cada pedido (Claude, Ollama, tarefas), tokens e custo ESTIMADO, lidos do registro do PC.";
  const orig = showSubtab;
  showSubtab = function (name) { orig(name); if (name === "casa") loadConectores(); if (name === "ias") loadIas(); };
  AUTO.push({ when: () => document.body.dataset.currentView === "settings" && currentSubtab === "ias", every: 30000, run: loadIas });
  setupNavegar(); setupCasa(); setupIas();
}
setupV122();
