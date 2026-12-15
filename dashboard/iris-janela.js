/* v13.2 — janela própria da Íris.
 * Acompanha o estado REAL da assistente (/api/eventos). Quando você a chama pela voz no PC, pede ao
 * programa da janela (pywebview, iris-janela/janela.py) para aparecer por cima de tudo; some 2,5 s depois
 * que a conversa termina, ou ao clicar / Esc. Escondida, o holograma para de desenhar (não gasta a placa).
 */
(function () {
  "use strict";
  const j = document.getElementById("jarvis");
  const ATIVOS = ["ouvindo", "pensando", "falando"];
  let visivel = false, primeiro = true, dispensado = false, anterior = "inativo", tEsconder = 0, nivelT = 0;
  let esperaDesde = 0, mostradaEm = 0;
  const ESPERA_MAX = 12000;          // só esperando você continuar a conversa: sai da tela em 12 s (continua ouvindo)
  const TELA_MAX = 180000;           // trava de segurança: nunca mais de 3 min seguidos na tela
  // holograma mais leve na janela (o PC pode estar jogando): qualidade média
  try { if (!localStorage.getItem("iris.qualidade")) localStorage.setItem("iris.qualidade", "medio"); } catch (e) { /* */ }
  const pw = () => (window.pywebview && window.pywebview.api) || null;

  function mostrar() {
    clearTimeout(tEsconder); tEsconder = 0;
    if (visivel) return;
    visivel = true; j.hidden = false; mostradaEm = Date.now();
    const a = pw();
    if (a) Promise.resolve(a.mostrar()).then((ok) => {          // recusou (jogo em tela cheia nesse monitor)
      if (ok === false) { visivel = false; j.hidden = true; }
    }).catch(() => {});
    nivel();
  }
  function esconder() {
    clearTimeout(tEsconder); tEsconder = 0;
    if (!visivel) return;
    visivel = false; j.hidden = true; j.dataset.state = "inativo";
    const a = pw(); if (a) a.esconder();
  }

  function trata(a) {
    const est = a.estado || "inativo", origem = a.origem || "";
    if (primeiro) { primeiro = false; anterior = est; return; }          // não reabre uma conversa antiga
    if (ATIVOS.includes(est) && !ATIVOS.includes(anterior)) dispensado = false;   // conversa nova
    anterior = est;
    if (ATIVOS.includes(est) && origem === "voz-pc") {
      if (dispensado) return;
      // escondida, só aparece quando o pedido foi CONFIRMADO (pensando/falando). "ouvindo" sozinho pode ser o 1º
      // detector achando que ouviu "Íris" numa conversa qualquer — antes isso fazia a janela piscar à toa.
      if (!visivel && est === "ouvindo") return;
      const esperando = est === "ouvindo" && !!a.continuacao;      // ela já respondeu e só aguarda você
      if (!esperando) esperaDesde = 0;
      else if (!esperaDesde) esperaDesde = Date.now();
      if (esperando && Date.now() - esperaDesde > ESPERA_MAX) {    // ninguém falou: sai da tela (volta se você falar)
        if (visivel) { j.dataset.state = "inativo"; if (!tEsconder) tEsconder = setTimeout(esconder, 600); }
        return;
      }
      if (visivel && Date.now() - mostradaEm > TELA_MAX) { dispensado = true; esconder(); return; }
      j.dataset.state = est;
      mostrar();
    } else if (visivel) {
      // conversa acabou: some em 2,5 s (o relógio NÃO reinicia a cada consulta — antes ela nunca saía)
      j.dataset.state = est === "erro" ? "erro" : "inativo";
      if (!tEsconder) tEsconder = setTimeout(esconder, est === "erro" ? 4000 : 2500);
    }
  }

  async function laco() {
    try {
      const r = await fetch("/api/eventos", { cache: "no-store", credentials: "same-origin" });
      if (r.status === 401) { const a = pw(); if (a) a.relogar(); }
      else if (r.ok) trata((await r.json()).assistente || {});
    } catch (e) { /* servidor reiniciando: tenta de novo */ }
    setTimeout(laco, visivel ? 350 : 600);
  }

  // nível REAL da voz/microfone para a boca e o brilho
  async function nivel() {
    clearTimeout(nivelT);
    if (!visivel) return;
    const st = j.dataset.state;
    if (ATIVOS.includes(st) && window.LutherCore && window.LutherCore.ok) {
      try {
        const n = await (await fetch("/api/voz/nivel", { cache: "no-store", credentials: "same-origin" })).json();
        const v = st === "falando" ? (n.fala ?? n.mic) : (n.mic ?? n.fala);
        if (typeof v === "number") window.LutherCore.setLevel(v);
      } catch (e) { /* */ }
    }
    nivelT = setTimeout(nivel, 120);
  }

  function dispensar() { dispensado = true; esconder(); }
  document.getElementById("jarvis-x").addEventListener("click", (ev) => { ev.stopPropagation(); dispensar(); });
  j.addEventListener("click", dispensar);
  document.addEventListener("keydown", (ev) => { if (ev.key === "Escape") dispensar(); });
  laco();
})();
