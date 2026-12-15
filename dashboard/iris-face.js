/* RANNOV CONTROL v12.6 — ROSTO da Íris: robozinha fofa e gentil.
 *
 * Canvas 2D puro. Cabeça arredondada em tons pastel, olhos grandes e brilhantes, bochechas rosadas, sorrisinho
 * e uma anteninha com coração. Nada escuro ou sério.
 *   inativo  -> sorriso calmo, pisca devagar, balança de leve
 *   ouvindo  -> olhos maiores, cabeça inclinada, coração da antena brilha
 *   pensando -> olha para cima, três bolinhas flutuando
 *   falando  -> boquinha abre com o nível REAL da voz (/api/voz/nivel), olhos sorrindo
 *   erro     -> carinha preocupada (sem vermelho agressivo)
 *   sucesso  -> olhos "^^" e brilhinhos
 * Mesma API de antes (window.LutherCore: ok, setLevel, success, setState, fonteNivel) — o luther.js não muda.
 * Leve: só desenha com a tela aberta e a aba visível; respeita "reduzir movimento". Núcleo antigo: ?nucleo=antigo.
 */
(function () {
  "use strict";

  // cor de destaque por estado (olhos, antena, brilho) — tons suaves
  const CORES = { inativo: [120, 200, 255], ouvindo: [90, 215, 255], pensando: [185, 150, 255], falando: [255, 140, 200], erro: [255, 160, 120] };

  function arred(c, x, y, w, h, r) {
    r = Math.min(r, w / 2, h / 2);
    c.beginPath();
    c.moveTo(x + r, y); c.arcTo(x + w, y, x + w, y + h, r); c.arcTo(x + w, y + h, x, y + h, r);
    c.arcTo(x, y + h, x, y, r); c.arcTo(x, y, x + w, y, r); c.closePath();
  }

  function coracao(c, x, y, s) {
    c.beginPath();
    c.moveTo(x, y + s * 0.35);
    c.bezierCurveTo(x - s * 1.1, y - s * 0.35, x - s * 0.45, y - s * 1.05, x, y - s * 0.45);
    c.bezierCurveTo(x + s * 0.45, y - s * 1.05, x + s * 1.1, y - s * 0.35, x, y + s * 0.35);
    c.closePath();
  }

  class Rosto {
    constructor(host, overlay) {
      this.host = host; this.overlay = overlay;
      this.cv = document.createElement("canvas");
      this.cv.className = "j-canvas iris-face";
      host.appendChild(this.cv);
      this.ctx = this.cv.getContext("2d");
      this.state = "inativo"; this.level = 0; this.levelT = 0; this.levelSmooth = 0; this.fonteNivel = "simulado";
      this.t = 0; this.cor = CORES.inativo.slice(); this.onda = -1; this.ondas = 0;
      this.piscar = 0; this.proxPiscar = 2; this.olhar = [0, 0]; this.olharAlvo = [0, 0]; this.proxOlhar = 0;
      this.f = { abre: 1, feliz: 0, cima: 0, triste: 0, incl: 0, brilho: 0.6, pontos: 0 };
      this.reduce = window.matchMedia && matchMedia("(prefers-reduced-motion: reduce)").matches;
      this.dpr = Math.min(1.5, window.devicePixelRatio || 1);
      this.running = false; this.last = 0;
      new ResizeObserver(() => this.resize()).observe(host);
      document.addEventListener("visibilitychange", () => this.sync());
      new MutationObserver(() => this.sync()).observe(overlay, { attributes: true, attributeFilter: ["hidden"] });
      this.resize(); this.sync();
    }

    resize() {
      const w = Math.max(1, this.host.clientWidth), h = Math.max(1, this.host.clientHeight);
      this.cv.width = Math.round(w * this.dpr); this.cv.height = Math.round(h * this.dpr);
      this.w = this.cv.width; this.h = this.cv.height;
      this.esc = Math.min(this.w / 1.35, this.h / 1.55);
    }

    setState(s) { if (CORES[s]) this.state = s; }
    setLevel(v) { if (typeof v === "number" && isFinite(v)) { this.level = Math.max(0, Math.min(1, v)); this.levelT = performance.now(); } }
    success() { this.onda = 0; this.ondas++; }

    sync() {
      const vis = !this.overlay.hidden && !document.hidden;
      if (vis && !this.running) { this.running = true; this.last = performance.now(); this.resize(); requestAnimationFrame((t) => this.frame(t)); }
      else if (!vis) this.running = false;
    }

    olho(c, lado, rgb, abre, feliz) {
      const x = lado * 0.17 + this.olhar[0], y = -0.02 + this.olhar[1];
      const rx = 0.085, ry = 0.105;
      if (feliz > 0.5 || abre < 0.12) {                 // "^^" (feliz) ou piscando: um arquinho
        c.strokeStyle = "rgb(60,64,96)"; c.lineWidth = 0.022; c.lineCap = "round";
        c.beginPath();
        if (feliz > 0.5) c.arc(x, y + 0.03, rx * 0.8, Math.PI * 1.15, Math.PI * 1.85);
        else { c.moveTo(x - rx * 0.8, y); c.quadraticCurveTo(x, y + 0.025, x + rx * 0.8, y); }
        c.stroke();
        return;
      }
      const h = ry * abre;
      c.save();
      c.beginPath(); c.ellipse(x, y, rx, h, 0, 0, Math.PI * 2); c.clip();
      // olho escuro e brilhante com a cor do estado embaixo
      const g = c.createLinearGradient(0, y - h, 0, y + h);
      g.addColorStop(0, "rgb(40,44,74)"); g.addColorStop(0.6, "rgb(52,58,100)"); g.addColorStop(1, `rgb(${rgb})`);
      c.fillStyle = g; c.fillRect(x - rx, y - h, rx * 2, h * 2);
      // brilhos (o que deixa fofo)
      c.fillStyle = "rgba(255,255,255,0.95)";
      c.beginPath(); c.ellipse(x - rx * 0.32, y - ry * 0.38, rx * 0.34, ry * 0.3, -0.4, 0, Math.PI * 2); c.fill();
      c.beginPath(); c.arc(x + rx * 0.38, y + ry * 0.35, rx * 0.14, 0, Math.PI * 2); c.fill();
      c.restore();
      // cílios: dois traços delicados no canto de fora
      if (abre > 0.5) {
        c.strokeStyle = "rgb(60,64,96)"; c.lineWidth = 0.012; c.lineCap = "round"; c.beginPath();
        for (let k = 0; k < 2; k++) {
          const a = -Math.PI / 2 + lado * (0.75 + k * 0.32);
          const bx = x + Math.cos(a) * rx * 0.98, by = y + Math.sin(a) * h * 0.98;
          c.moveTo(bx, by); c.lineTo(bx + lado * 0.03, by - 0.025);
        }
        c.stroke();
      }
    }

    frame(now) {
      if (!this.running) return;
      requestAnimationFrame((t) => this.frame(t));
      const dt = Math.min(0.1, (now - this.last) / 1000); this.last = now;
      const mov = this.reduce ? 0.2 : 1;
      this.t += dt * mov;
      const t = this.t, st = this.state, k = 1 - Math.exp(-dt * 6);

      const alvo = CORES[st] || CORES.inativo;
      for (let i = 0; i < 3; i++) this.cor[i] += (alvo[i] - this.cor[i]) * k;

      const fresco = performance.now() - this.levelT < 600;
      this.fonteNivel = fresco ? "real" : "simulado";
      let lv = 0;
      if (fresco) lv = this.level;
      else if (st === "falando") lv = 0.3 + 0.4 * Math.abs(Math.sin(t * 8.3) * Math.sin(t * 3.1 + 1.1));
      this.levelSmooth += (lv - this.levelSmooth) * (1 - Math.exp(-dt * 16));
      const L = Math.max(0, this.levelSmooth);
      if (this.overlay.dataset.nivel !== this.fonteNivel) this.overlay.dataset.nivel = this.fonteNivel;

      this.proxPiscar -= dt;
      if (this.proxPiscar <= 0 && this.piscar <= 0) { this.piscar = 0.16; this.proxPiscar = 2.8 + Math.random() * 4; }
      let fecha = 0;
      if (this.piscar > 0) { this.piscar -= dt; fecha = Math.sin(Math.max(0, this.piscar) / 0.16 * Math.PI); }

      const sucesso = this.onda >= 0;
      const f = this.f, alvoF = {
        abre: (st === "ouvindo" ? 1.12 : 1) * (1 - fecha),
        feliz: sucesso ? 1 : 0,
        cima: st === "pensando" ? 1 : 0,
        triste: st === "erro" ? 1 : 0,
        incl: st === "ouvindo" ? -0.09 : st === "pensando" ? 0.07 : 0,
        brilho: st === "inativo" ? 0.55 : 1,
        pontos: st === "pensando" ? 1 : 0,
      };
      for (const n in alvoF) f[n] += (alvoF[n] - f[n]) * (n === "abre" && fecha > 0 ? 1 : k);

      this.proxOlhar -= dt;
      if (st === "pensando") this.olharAlvo = [0.02 * Math.sin(t * 0.8), -0.035];
      else if (st !== "inativo") this.olharAlvo = [0, 0];
      else if (this.proxOlhar <= 0) { this.olharAlvo = [(Math.random() - 0.5) * 0.05, (Math.random() - 0.5) * 0.02]; this.proxOlhar = 1.8 + Math.random() * 3; }
      for (let i = 0; i < 2; i++) this.olhar[i] += (this.olharAlvo[i] - this.olhar[i]) * (1 - Math.exp(-dt * 6));

      const c = this.ctx, W = this.w, H = this.h, E = this.esc, cx = W / 2, cy = H * 0.52;
      const [r, g, b] = this.cor.map(Math.round), rgb = `${r},${g},${b}`;
      c.setTransform(1, 0, 0, 1, 0, 0);
      c.globalAlpha = 1; c.shadowBlur = 0;
      c.clearRect(0, 0, W, H);

      // halo suave atrás
      const halo = c.createRadialGradient(cx, cy, E * 0.1, cx, cy, E * 0.85);
      halo.addColorStop(0, `rgba(${rgb},${0.22 * f.brilho})`); halo.addColorStop(1, `rgba(${rgb},0)`);
      c.fillStyle = halo; c.fillRect(0, 0, W, H);

      const sobe = this.reduce ? 0 : Math.sin(t * 1.1) * 0.012;
      c.translate(cx, cy + sobe * E); c.rotate(f.incl + (this.reduce ? 0 : Math.sin(t * 0.5) * 0.02)); c.scale(E, E);
      c.lineJoin = "round"; c.lineCap = "round";

      // antena com coração (balança)
      const ang = this.reduce ? 0 : Math.sin(t * 1.6) * 0.12;
      const ax = Math.sin(ang) * 0.16, ay = -0.5 - Math.cos(ang) * 0.16;
      c.strokeStyle = "rgb(205,212,235)"; c.lineWidth = 0.018;
      c.beginPath(); c.moveTo(0, -0.47); c.quadraticCurveTo(ax * 0.3, -0.56, ax, ay); c.stroke();
      c.shadowColor = `rgba(${rgb},0.9)`; c.shadowBlur = (st === "ouvindo" ? 22 : 10) * this.dpr;
      c.fillStyle = st === "inativo" ? "rgb(255,170,205)" : `rgb(${rgb})`;
      coracao(c, ax, ay, 0.05 + (st === "ouvindo" ? 0.006 * Math.sin(t * 6) : 0)); c.fill();
      c.shadowBlur = 0;

      // orelhinhas (fones redondos)
      [-1, 1].forEach((lado) => {
        c.fillStyle = "rgb(225,230,248)";
        arred(c, lado * 0.47 - 0.05, -0.12, 0.1, 0.2, 0.05); c.fill();
        c.fillStyle = `rgba(${rgb},${0.55 + 0.35 * f.brilho})`;
        arred(c, lado * 0.47 - 0.028, -0.08, 0.056, 0.12, 0.028); c.fill();
      });

      // cabeça: bolha arredondada branca-pérola
      c.shadowColor = "rgba(0,0,0,0.35)"; c.shadowBlur = 24 * this.dpr; c.shadowOffsetY = 6 * this.dpr;
      arred(c, -0.46, -0.47, 0.92, 0.84, 0.36);
      const pele = c.createLinearGradient(0, -0.47, 0, 0.37);
      pele.addColorStop(0, "rgb(252,252,255)"); pele.addColorStop(0.7, "rgb(236,238,250)"); pele.addColorStop(1, "rgb(218,222,242)");
      c.fillStyle = pele; c.fill();
      c.shadowBlur = 0; c.shadowOffsetY = 0;
      c.strokeStyle = `rgba(${rgb},0.55)`; c.lineWidth = 0.008; c.stroke();
      // reflexo no topo
      c.fillStyle = "rgba(255,255,255,0.8)";
      c.beginPath(); c.ellipse(-0.22, -0.38, 0.1, 0.035, -0.35, 0, Math.PI * 2); c.fill();

      // tela do rosto: vidro claro levemente lilás
      arred(c, -0.37, -0.25, 0.74, 0.5, 0.22);
      const tela = c.createLinearGradient(0, -0.25, 0, 0.25);
      tela.addColorStop(0, "rgb(248,246,255)"); tela.addColorStop(1, "rgb(236,232,252)");
      c.fillStyle = tela; c.fill();

      // franjinha estilizada (toque feminino): três ondas na testa
      c.fillStyle = "rgb(228,215,250)";
      c.beginPath(); c.moveTo(-0.37, -0.2);
      c.quadraticCurveTo(-0.3, -0.33, -0.12, -0.31); c.quadraticCurveTo(-0.16, -0.24, -0.06, -0.22);
      c.quadraticCurveTo(0.04, -0.33, 0.2, -0.3); c.quadraticCurveTo(0.33, -0.28, 0.37, -0.18);
      c.lineTo(0.37, -0.33); c.lineTo(-0.37, -0.33); c.closePath();
      c.save(); arred(c, -0.46, -0.47, 0.92, 0.84, 0.36); c.clip();
      c.fill(); c.restore();

      // sobrancelhas só quando preocupada
      if (f.triste > 0.05) {
        c.strokeStyle = `rgba(60,64,96,${f.triste})`; c.lineWidth = 0.014;
        [-1, 1].forEach((lado) => { c.beginPath(); c.moveTo(lado * 0.24, -0.13); c.lineTo(lado * 0.1, -0.16 + 0.03 * f.triste); c.stroke(); });
      }

      this.olho(c, -1, rgb, Math.max(0, f.abre), f.feliz);
      this.olho(c, 1, rgb, Math.max(0, f.abre), f.feliz);

      // bochechas rosadas
      [-1, 1].forEach((lado) => {
        const gb = c.createRadialGradient(lado * 0.26, 0.1, 0, lado * 0.26, 0.1, 0.07);
        gb.addColorStop(0, `rgba(255,140,175,${0.55 + (st === "falando" ? 0.2 : 0)})`); gb.addColorStop(1, "rgba(255,140,175,0)");
        c.fillStyle = gb; c.beginPath(); c.ellipse(lado * 0.26, 0.1, 0.075, 0.05, 0, 0, Math.PI * 2); c.fill();
      });

      // boquinha
      const my = 0.14;
      const abreBoca = st === "falando" ? Math.min(1, L * 1.5) : 0;
      if (abreBoca > 0.06) {
        const w = 0.05 + abreBoca * 0.02, h = 0.012 + abreBoca * 0.045;
        c.fillStyle = "rgb(90,62,110)";
        c.beginPath(); c.ellipse(0, my + h * 0.4, w, h, 0, 0, Math.PI * 2); c.fill();
        c.fillStyle = "rgb(255,150,185)";
        c.beginPath(); c.ellipse(0, my + h * 0.9, w * 0.55, h * 0.4, 0, 0, Math.PI * 2); c.fill();
      } else {
        const curva = 0.035 * (1 - f.triste * 2);
        c.strokeStyle = "rgb(60,64,96)"; c.lineWidth = 0.016;
        c.beginPath(); c.moveTo(-0.045, my); c.quadraticCurveTo(0, my + curva, 0.045, my); c.stroke();
      }

      // pensando: três bolinhas subindo
      if (f.pontos > 0.02) {
        for (let i = 0; i < 3; i++) {
          const fase = (t * 0.9 + i * 0.33) % 1;
          c.globalAlpha = f.pontos * Math.sin(fase * Math.PI);
          c.fillStyle = `rgb(${rgb})`;
          c.beginPath(); c.arc(0.36 + i * 0.07, -0.42 - fase * 0.08 - i * 0.03, 0.02 + i * 0.006, 0, Math.PI * 2); c.fill();
        }
        c.globalAlpha = 1;
      }

      // sucesso: brilhinhos em volta
      c.setTransform(1, 0, 0, 1, 0, 0);
      if (this.onda >= 0) {
        this.onda += dt / 1.3;
        if (this.onda >= 1) this.onda = -1;
        else {
          const a = Math.sin(this.onda * Math.PI);
          for (let i = 0; i < 6; i++) {
            const ang2 = i / 6 * Math.PI * 2 + 0.4, rr = E * (0.55 + this.onda * 0.2);
            const x = cx + Math.cos(ang2) * rr, y = cy + Math.sin(ang2) * rr * 0.85, s = E * 0.03 * a;
            c.globalAlpha = a; c.fillStyle = i % 2 ? "rgb(255,180,210)" : `rgb(${rgb})`;
            c.beginPath(); c.moveTo(x, y - s * 2); c.lineTo(x + s * 0.5, y - s * 0.5); c.lineTo(x + s * 2, y);
            c.lineTo(x + s * 0.5, y + s * 0.5); c.lineTo(x, y + s * 2); c.lineTo(x - s * 0.5, y + s * 0.5);
            c.lineTo(x - s * 2, y); c.lineTo(x - s * 0.5, y - s * 0.5); c.closePath(); c.fill();
          }
          c.globalAlpha = 1;
        }
      }
    }
  }

  // ---------------------------------------------------------------- ligação com a tela (mesma API do núcleo antigo)
  // v13: liga um rosto (holograma 3D ou 2D) na API que o luther.js usa
  function ligar(overlay, r) {
    const api = window.LutherCore = window.LutherCore || {};
    overlay.classList.add("has-core", "iris");
    api.ok = true;
    api.setState = (s) => r.setState(s);
    api.setLevel = (v) => r.setLevel(v);
    api.success = () => r.success();
    Object.defineProperty(api, "fonteNivel", { get: () => r.fonteNivel, configurable: true });
    Object.defineProperty(api, "rodando", { get: () => (r.rodando !== undefined ? r.rodando : r.running), configurable: true });
    Object.defineProperty(api, "ondas", { get: () => r.ondas, configurable: true });
    Object.defineProperty(api, "reduzido", { get: () => (r.reduzido !== undefined ? r.reduzido : r.reduce), configurable: true });
    api.estado = () => (typeof r.estado === "function" ? r.estado() : r.state);
    if (r.qualidade) api.qualidade = r.qualidade;          // LutherCore.qualidade("alto"|"medio"|"baixo"|"auto")
    const seguir = () => r.setState(overlay.dataset.state || "inativo");
    new MutationObserver(seguir).observe(overlay, { attributes: true, attributeFilter: ["data-state"] });
    seguir();
    document.dispatchEvent(new CustomEvent("luther-core-pronto"));
  }

  function rosto2d(overlay, host) {
    try { ligar(overlay, new Rosto(host, overlay)); } catch (e) { overlay.classList.add("no-core"); }
  }

  function iniciar() {
    const q = new URLSearchParams(location.search);
    if (q.get("nucleo") === "antigo") {
      const s = document.createElement("script"); s.type = "module"; s.src = "/assets/luther-core.js?v=12.3"; document.head.appendChild(s);
      return;
    }
    const overlay = document.getElementById("jarvis"), host = document.getElementById("jarvis-stage");
    const api = window.LutherCore = window.LutherCore || {};
    api.ok = false;
    if (!overlay || !host) return;
    // v13: Íris HOLOGRÁFICA (3D) quando o aparelho tem WebGL 2; ?rosto=2d ou localStorage iris.rosto=2d volta ao 2D
    const quer2d = q.get("rosto") === "2d" || localStorage.getItem("iris.rosto") === "2d";
    const temGL = !!(window.WebGL2RenderingContext && document.createElement("canvas").getContext("webgl2"));
    if (quer2d || !temGL) { rosto2d(overlay, host); return; }
    import("/assets/iris-holo/iris-holo.min.js?v=13.1")
      .then((m) => m.iniciarHolograma(host, overlay))
      .then((r) => ligar(overlay, r))
      .catch((e) => { console.warn("Íris 3D indisponível, usando o rosto 2D:", e); host.querySelectorAll("canvas.iris-holo").forEach((c) => c.remove()); rosto2d(overlay, host); });
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", iniciar); else iniciar();
})();
