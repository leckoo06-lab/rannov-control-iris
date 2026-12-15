/* RANNOV CONTROL v13 — ÍRIS HOLOGRÁFICA (entidade 3D em tempo real, Three.js r187 local).
 *
 * Módulos:  materiais.js (shaders do rosto)  rosto.js (modelo 3D + expressões)  energia.js (filamentos,
 *           partículas, anéis, base)  estados.js (máquina de estados)  este arquivo (cena, câmera, brilho, laço).
 * Entrada:  iniciarHolograma(host, overlay) -> api { setState, setLevel, success, ... } ou lança erro
 *           (quem chama — iris-face.js — cai para o rosto 2D).
 * Desempenho: pausa com a tela fechada / aba escondida; 30 qps parada e 60 qps ativa; 3 níveis de qualidade
 *           (localStorage "iris.qualidade" = alto|medio|baixo|auto), auto-reduz se a placa não acompanhar.
 * Rosto (v13.1): sem cabeça humana — só olhos de luz e boca de onda, desenhados no shader (olhos.js).
 */
import * as THREE from "three";
import { EffectComposer } from "../vendor/three/r187/addons/postprocessing/EffectComposer.js";
import { RenderPass } from "../vendor/three/r187/addons/postprocessing/RenderPass.js";
import { UnrealBloomPass } from "../vendor/three/r187/addons/postprocessing/UnrealBloomPass.js";
import { OutputPass } from "../vendor/three/r187/addons/postprocessing/OutputPass.js";
import { U } from "./materiais.js";
import { criarOlhos } from "./olhos.js";
import { E, criarFilamentos, criarParticulas, criarAneis, criarBase } from "./energia.js";
import { Estados } from "./estados.js";

const NIVEIS = {
  alto:  { dpr: 1.5, bloom: true,  fil: 160, part: 1400 },
  medio: { dpr: 1.0, bloom: true,  fil: 110, part: 800 },
  baixo: { dpr: 0.75, bloom: false, fil: 60, part: 350 },
};

function nivelInicial() {
  const q = (localStorage.getItem("iris.qualidade") || "auto").toLowerCase();
  if (NIVEIS[q]) return q;
  const movel = /iphone|ipad|android/i.test(navigator.userAgent) || (navigator.maxTouchPoints > 1 && /mac/i.test(navigator.platform));
  return movel ? "medio" : "alto";
}

export async function iniciarHolograma(host, overlay) {
  const canvas = document.createElement("canvas");
  canvas.className = "j-canvas iris-holo";
  const renderer = new THREE.WebGLRenderer({ canvas, antialias: false, alpha: false, powerPreference: "high-performance" });
  renderer.setClearColor(0x000000, 1);
  renderer.outputColorSpace = THREE.SRGBColorSpace;
  const cena = new THREE.Scene();
  const camera = new THREE.PerspectiveCamera(26, 1, 0.01, 20);

  const rosto = criarOlhos();
  const esc = rosto.raio;                                    // raio da cabeça
  E.uEscala.value = esc;
  cena.add(rosto.grupo);
  const centroMundo = rosto.centro.clone();

  let nivel = nivelInicial(), conf = NIVEIS[nivel];
  let filamentos, particulas;
  function montarEnergia() {
    if (filamentos) { rosto.grupo.remove(filamentos); filamentos.geometry.dispose(); filamentos.material.dispose(); }
    if (particulas) { cena.remove(particulas); particulas.geometry.dispose(); particulas.material.dispose(); }
    // filamentos presos à cabeça (acompanham o movimento): coordenadas locais do grupo
    const local = centroMundo.clone().sub(rosto.pivo);
    filamentos = criarFilamentos(conf.fil, local, esc);
    rosto.grupo.add(filamentos);
    particulas = criarParticulas(conf.part, centroMundo, esc);
    cena.add(particulas);
  }
  montarEnergia();
  const aneis = criarAneis(centroMundo, esc);
  cena.add(aneis);
  const base = criarBase(-esc * 3.1, esc);
  base.position.x = centroMundo.x; base.position.z = centroMundo.z;
  cena.add(base);

  // câmera: de frente, um pouco abaixo dos olhos (dá presença), enquadrando cabeça + chama + base
  const alvoCam = new THREE.Vector3(centroMundo.x, centroMundo.y - esc * 0.35, centroMundo.z);
  function enquadrar(w, h) {
    camera.aspect = w / h;
    const altCena = esc * 5.8, largCena = esc * 4.8;
    const fov = THREE.MathUtils.degToRad(camera.fov);
    const distV = altCena / 2 / Math.tan(fov / 2), distH = largCena / 2 / Math.tan(fov / 2) / camera.aspect;
    camera.position.set(alvoCam.x, alvoCam.y + esc * 0.15, alvoCam.z + Math.max(distV, distH));
    camera.lookAt(alvoCam);
    camera.updateProjectionMatrix();
  }

  const composer = new EffectComposer(renderer);
  composer.addPass(new RenderPass(cena, camera));
  const bloom = new UnrealBloomPass(new THREE.Vector2(256, 256), 0.8, 0.4, 0.3);
  composer.addPass(bloom);
  composer.addPass(new OutputPass());

  function tamanho() {
    const w = Math.max(1, host.clientWidth), h = Math.max(1, host.clientHeight);
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, conf.dpr));
    renderer.setSize(w, h, false);
    composer.setPixelRatio(Math.min(window.devicePixelRatio || 1, conf.dpr));
    composer.setSize(w, h);
    bloom.enabled = conf.bloom;
    particulas.material.uniforms.uPx.value = renderer.getPixelRatio() * h / 300;
    enquadrar(w, h);
  }

  host.appendChild(canvas);
  const est = new Estados();
  let nivelVoz = 0, nivelT = 0, nivelSuave = 0, fonteNivel = "simulado", ondas = 0, sucesso = -1;
  const reduzir = window.matchMedia && matchMedia("(prefers-reduced-motion: reduce)").matches;

  // movimento de cabeça orgânico: soma de senos com frequências "irracionais" (não repete)
  const cab = { yaw: 0, pitch: 0, roll: 0 };
  let formaInicio = 0, tempo = 0, rodando = false, ultimo = 0, proxQuadro = 0, olharProx = 0, falhaT = 0;
  const qps = []; let rebaixado = false;

  function quadro(agora) {
    if (!rodando) return;
    requestAnimationFrame(quadro);
    const ativo = est.visual !== "inativo" && est.visual !== "dormindo";
    const intervalo = 1000 / (ativo ? 60 : 30);
    if (agora < proxQuadro) return;
    proxQuadro = agora + intervalo - 2;
    const dt = Math.min(0.1, (agora - ultimo) / 1000 || 0.016); ultimo = agora;
    tempo += dt * (reduzir ? 0.3 : 1);

    // qualidade automática: se ficar abaixo de ~70% do alvo por 4 s, desce um nível (uma vez)
    qps.push(dt); if (qps.length > 120) qps.shift();
    if (!rebaixado && qps.length === 120 && localStorage.getItem("iris.qualidade") !== nivel) {
      const media = qps.reduce((a, b) => a + b) / qps.length;
      if (media > (intervalo / 1000) * 1.45 && nivel !== "baixo") {
        nivel = nivel === "alto" ? "medio" : "baixo"; conf = NIVEIS[nivel]; rebaixado = true;
        montarEnergia(); tamanho();
      }
    }

    const perfil = est.atualizar(dt);
    const st = est.visual;

    // nível de som: real (< 0,6 s) ou nenhum (sem animação falsa de boca)
    const fresco = performance.now() - nivelT < 600;
    fonteNivel = fresco ? "real" : "simulado";
    const alvoNivel = fresco ? nivelVoz : 0;
    nivelSuave += (alvoNivel - nivelSuave) * (1 - Math.exp(-dt * 22));
    const L = Math.max(0, nivelSuave);
    if (overlay.dataset.nivel !== fonteNivel) overlay.dataset.nivel = fonteNivel;

    // ---- expressões (olhos + boca de onda)
    for (const n in perfil.exp) rosto.definir(n, perfil.exp[n]);
    if (sucesso >= 0) {
      sucesso += dt / 1.6;
      const s = Math.sin(Math.min(1, sucesso) * Math.PI);
      rosto.definir("sorri", (perfil.exp.sorri || 0) + 0.6 * s);
      if (sucesso >= 1) sucesso = -1;
    }
    // olhar: atenção em você ao ouvir/falar; para cima ao pensar; passeia quando parada
    olharProx -= dt;
    if (st === "ouvindo" || st === "falando") { if (olharProx <= 0) { rosto.olhar((Math.random() - 0.5) * 0.12, (Math.random() - 0.5) * 0.08); olharProx = 0.6 + Math.random() * 1.4; } }
    else if (st === "pensando") { if (olharProx <= 0) { rosto.olhar((Math.random() < 0.5 ? -1 : 1) * (0.25 + Math.random() * 0.3), 0.35 + Math.random() * 0.2); olharProx = 0.8 + Math.random() * 1.2; } }
    else if (olharProx <= 0) { rosto.olhar((Math.random() - 0.5) * 0.6, (Math.random() - 0.5) * 0.3); olharProx = 1.2 + Math.random() * 3.5; }
    rosto.atualizar(dt, L, st === "falando");

    // ---- cabeça
    const m = reduzir ? 0.2 : 1;
    const alvoYaw = (Math.sin(tempo * 0.31) * 0.06 + Math.sin(tempo * 0.53 + 1.7) * 0.035) * m + rosto.olharAtual.x * 0.12;
    const alvoPitch = (Math.sin(tempo * 0.41 + 0.4) * 0.025) * m + (st === "pensando" ? -0.06 : st === "ouvindo" ? 0.03 : 0) + (st === "falando" ? L * 0.04 : 0);
    const alvoRoll = (Math.sin(tempo * 0.27 + 2.1) * 0.025) * m + (st === "ouvindo" ? 0.07 : st === "pensando" ? -0.05 : 0);
    const kc = 1 - Math.exp(-dt * 3);
    cab.yaw += (alvoYaw - cab.yaw) * kc; cab.pitch += (alvoPitch - cab.pitch) * kc; cab.roll += (alvoRoll - cab.roll) * kc;
    rosto.grupo.rotation.set(-cab.pitch, cab.yaw * 0.7, cab.roll * 0.6);
    rosto.grupo.position.y = rosto.pivo.y + Math.sin(tempo * 0.9) * esc * 0.015 * m;   // "respiração"

    // ---- energia e luz
    const respira = 1 + Math.sin(tempo * 1.1) * 0.06;
    U.uTime.value = tempo;
    U.uCor.value.copy(est.c1); U.uCor2.value.copy(est.c2);
    U.uBrilho.value = est.brilho * respira * (1 + L * 0.15);
    U.uNivel.value = L;
    E.uAtiv.value = est.ativ + L * 0.4;
    E.uConv.value = est.conv;
    if (st === "erro" || st === "fora") { falhaT += dt; U.uFalha.value = 0.35 + 0.35 * Math.max(0, Math.sin(falhaT * 7.0)); }
    else U.uFalha.value *= Math.exp(-dt * 5);
    // materialização: forma ao abrir
    U.uForma.value = Math.min(1, (performance.now() - formaInicio) / 1600);
    for (const p of aneis.children) p.userData.anel.rotation.z += dt * p.userData.vel * est.anel;
    aneis.rotation.y += dt * 0.05 * est.anel;
    bloom.strength = 0.65 + L * 0.2 + (st === "pensando" ? 0.15 : 0);

    composer.render(dt);
  }

  function sync() {
    const vis = !overlay.hidden && !document.hidden;
    if (vis && !rodando) {
      rodando = true; ultimo = performance.now(); tamanho();
      U.uForma.value = 0; formaInicio = performance.now();  // materializa a cada abertura
      requestAnimationFrame(quadro);
    } else if (!vis) rodando = false;
  }
  new ResizeObserver(() => { if (rodando) tamanho(); }).observe(host);
  document.addEventListener("visibilitychange", sync);
  new MutationObserver(sync).observe(overlay, { attributes: true, attributeFilter: ["hidden"] });
  tamanho(); sync();

  return {
    setState: (s) => est.definir(s),
    setLevel: (v) => { if (typeof v === "number" && isFinite(v)) { nivelVoz = Math.max(0, Math.min(1, v)); nivelT = performance.now(); } },
    success: () => { sucesso = 0; ondas++; },
    definirFora: (v) => est.definirFora(v),
    qualidade: (q) => {
      if (q === "auto") localStorage.removeItem("iris.qualidade"); else if (NIVEIS[q]) localStorage.setItem("iris.qualidade", q);
      nivel = nivelInicial(); conf = NIVEIS[nivel]; montarEnergia(); tamanho();
    },
    get fonteNivel() { return fonteNivel; },
    get rodando() { return rodando; },
    get ondas() { return ondas; },
    get reduzido() { return reduzir; },
    get nivel() { return nivel; },
    estado: () => est.visual,
    expressoes: () => [...rosto.nomes],
    _debug: { cena, rosto, camera, U, E },
  };
}
