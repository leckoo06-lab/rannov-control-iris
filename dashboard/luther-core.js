/* RANNOV CONTROL v11 — NÚCLEO GIROSCÓPICO 3D da Íris (tela "Jarvis").
 *
 * Three.js (licença MIT, cópia LOCAL em /assets/vendor/three — funciona sem internet, sem CDN).
 * Desenho: núcleo branco-ciano dentro de uma esfera de vidro azul, 4 anéis metálicos de vidro em órbitas
 * inclinadas (segmentos, pontos de luz e pulsos que correm), 2 anéis holográficos tracejados, halo externo,
 * base holográfica com anéis concêntricos girando, feixe vertical até o núcleo e partículas (orbitando e subindo).
 * "Bloom" sem pós-processamento: brilhos aditivos (sprites) — leve para iPhone.
 *
 * Estados (vêm do servidor, os mesmos da tela Jarvis): inativo | ouvindo | pensando | falando | erro,
 * + sucesso (onda de confirmação quando uma ação da Íris deu certo).
 * Nível de som: REAL quando o painel recebe /api/voz/nivel (microfone do PC / voz Piper saindo da caixa);
 * senão é SIMULADO (ex.: microfone do celular e voz do navegador não dão nível) — window.LutherCore.fonteNivel diz qual.
 *
 * Desempenho: resolução limitada (DPR ≤ 1,5; cai para 1 se ficar lento), só desenha com a tela Jarvis aberta e a
 * aba visível, respeita "reduzir movimento", não bloqueia cliques (pointer-events: none).
 * Sem WebGL: fica a bola antiga (CSS) — nada quebra.
 */
import * as THREE from "./vendor/three/three.module.min.js?v=0.187.0";

const PRESETS = {
  inativo:  { spin: 0.35, glow: 0.78, beat: 0.25, travel: 0.0, react: 0.0, hz: 0.55 },
  ouvindo:  { spin: 0.60, glow: 1.05, beat: 0.35, travel: 0.25, react: 1.0, hz: 0.9 },
  pensando: { spin: 1.55, glow: 0.98, beat: 0.45, travel: 1.0, react: 0.0, hz: 1.6 },
  falando:  { spin: 0.85, glow: 1.12, beat: 0.30, travel: 0.45, react: 1.0, hz: 1.0 },
  erro:     { spin: 0.25, glow: 0.90, beat: 0.70, travel: 0.0, react: 0.0, hz: 2.4 },
};

const COMMON = `
uniform float uTime; uniform float uGlow; uniform float uErr; uniform float uWave; uniform float uTravel; uniform float uLevel;
vec3 tint(vec3 c) { float l = max(c.r, max(c.g, c.b)); return mix(c, vec3(1.0, 0.34, 0.10) * l * 1.05, uErr); }
`;
const VS_STD = `
varying vec3 vN; varying vec3 vV; varying vec2 vUv; varying vec3 vP;
void main() {
  vUv = uv; vP = position;
  vec4 mv = modelViewMatrix * vec4(position, 1.0);
  vN = normalize(normalMatrix * normal); vV = normalize(-mv.xyz);
  gl_Position = projectionMatrix * mv;
}`;

function radialTexture(stops) {
  const c = document.createElement("canvas");
  c.width = c.height = 128;
  const g = c.getContext("2d");
  const gr = g.createRadialGradient(64, 64, 0, 64, 64, 64);
  stops.forEach(([p, col]) => gr.addColorStop(p, col));
  g.fillStyle = gr; g.fillRect(0, 0, 128, 128);
  const t = new THREE.CanvasTexture(c);
  t.colorSpace = THREE.SRGBColorSpace;
  return t;
}

function webglOk() {
  try {
    const c = document.createElement("canvas");
    const gl = window.WebGL2RenderingContext && c.getContext("webgl2");   // three.js r187 precisa de WebGL 2
    if (gl) { const x = gl.getExtension("WEBGL_lose_context"); if (x) x.loseContext(); }   // devolve o contexto de teste
    return !!gl;
  } catch (e) { return false; }
}

class Core {
  constructor(host, overlay) {
    this.host = host; this.overlay = overlay;
    this.state = "inativo";
    this.cur = Object.assign({}, PRESETS.inativo);
    this.err = 0; this.wave = -1; this.level = 0; this.levelT = 0; this.levelSmooth = 0;
    this.fonteNivel = "simulado";
    this.running = false; this.raf = 0; this.last = 0; this.t = 0;
    this.reduce = window.matchMedia && matchMedia("(prefers-reduced-motion: reduce)").matches;
    const mobile = /iPhone|iPad|Android|Mobile/i.test(navigator.userAgent) || Math.min(screen.width, screen.height) < 600;
    this.dprMax = Math.min(window.devicePixelRatio || 1, mobile ? 1.35 : 1.5);
    this.slow = 0;

    const r = this.renderer = new THREE.WebGLRenderer({ antialias: this.dprMax < 1.4, alpha: false, powerPreference: "high-performance" });
    r.setPixelRatio(this.dprMax);
    r.setClearColor(0x01040a, 1);
    r.outputColorSpace = THREE.SRGBColorSpace;
    const cv = r.domElement;
    cv.className = "j-canvas"; cv.setAttribute("aria-hidden", "true");
    cv.addEventListener("webglcontextlost", (e) => { e.preventDefault(); this.fail(); }, false);
    host.append(cv);

    this.scene = new THREE.Scene();
    this.camera = new THREE.PerspectiveCamera(32, 1, 0.1, 100);
    this.U = { uTime: { value: 0 }, uGlow: { value: 0.8 }, uErr: { value: 0 }, uWave: { value: 0 }, uTravel: { value: 0 }, uLevel: { value: 0 } };
    this.build(mobile);
    this.resize();
    this.ro = new ResizeObserver(() => this.resize());
    this.ro.observe(host);
    document.addEventListener("visibilitychange", () => this.sync());
    new MutationObserver(() => this.sync()).observe(overlay, { attributes: true, attributeFilter: ["hidden"] });
    if (window.matchMedia) matchMedia("(prefers-reduced-motion: reduce)").addEventListener?.("change", (e) => { this.reduce = e.matches; });
    this.sync();
  }

  mat(fs, opts = {}, extra = {}) {
    return new THREE.ShaderMaterial(Object.assign({
      uniforms: Object.assign({}, this.U, extra), vertexShader: opts.vs || VS_STD, fragmentShader: COMMON + fs,
      transparent: !!opts.transparent, depthWrite: opts.depthWrite !== undefined ? opts.depthWrite : !opts.transparent,
      blending: opts.additive ? THREE.AdditiveBlending : THREE.NormalBlending, side: opts.side || THREE.FrontSide,
    }, opts.more || {}));
  }

  build(mobile) {
    const S = this.scene;
    this.coreY = 0.35;
    this.baseY = -2.45;
    const root = this.root = new THREE.Group();
    S.add(root);
    const orb = this.orb = new THREE.Group();
    orb.position.y = this.coreY;
    root.add(orb);

    // ---- fundo: névoa azul bem fraca atrás de tudo
    const haze = new THREE.Sprite(new THREE.SpriteMaterial({ map: radialTexture([[0, "rgba(30,90,200,0.55)"], [0.45, "rgba(10,40,110,0.22)"], [1, "rgba(0,0,0,0)"]]),
      blending: THREE.AdditiveBlending, depthWrite: false, transparent: true }));
    haze.scale.set(11, 11, 1); haze.position.set(0, -0.4, -3); root.add(haze);
    this.haze = haze;

    // ---- núcleo: ponto branco quente + brilhos (bloom falso)
    const glowTex = radialTexture([[0, "rgba(255,255,255,1)"], [0.18, "rgba(200,245,255,0.85)"], [0.45, "rgba(80,190,255,0.28)"], [1, "rgba(0,0,0,0)"]]);
    const softTex = radialTexture([[0, "rgba(120,210,255,0.9)"], [0.35, "rgba(40,120,255,0.35)"], [1, "rgba(0,0,0,0)"]]);
    this.coreMesh = new THREE.Mesh(new THREE.SphereGeometry(0.2, 32, 16), this.mat(`
      varying vec3 vN; varying vec3 vV; varying vec2 vUv; varying vec3 vP;
      void main() { float ndv = max(dot(vN, vV), 0.0); vec3 c = mix(vec3(0.35, 0.85, 1.0), vec3(1.0), pow(ndv, 0.6)); gl_FragColor = vec4(tint(c) * (0.7 + 0.5 * uGlow), 1.0); }`));
    orb.add(this.coreMesh);
    const spr = (tex, s, op) => { const m = new THREE.Sprite(new THREE.SpriteMaterial({ map: tex, blending: THREE.AdditiveBlending, depthWrite: false, transparent: true, opacity: op })); m.scale.set(s, s, 1); m.userData = { s, op }; orb.add(m); return m; };
    this.glows = [spr(glowTex, 1.45, 1.0), spr(glowTex, 2.8, 0.62), spr(softTex, 5.4, 0.36)];

    // ---- esfera de vidro azul
    this.glass = new THREE.Mesh(new THREE.SphereGeometry(1.0, 64, 32), this.mat(`
      varying vec3 vN; varying vec3 vV; varying vec2 vUv; varying vec3 vP;
      void main() {
        float ndv = max(dot(vN, vV), 0.0); float fr = pow(1.0 - ndv, 2.4);
        float bands = 0.5 + 0.5 * sin(vP.y * 9.0 + uTime * 1.2 + sin(vP.x * 5.0 + uTime * 0.7) * 1.6);
        vec3 L = normalize(vec3(-0.45, 0.75, 0.55));
        float spec = pow(max(dot(reflect(-L, vN), vV), 0.0), 70.0);
        float spec2 = pow(max(dot(reflect(-normalize(vec3(0.6, -0.3, 0.7)), vN), vV), 0.0), 25.0);
        vec3 col = vec3(0.02, 0.09, 0.30) * 0.5 + vec3(0.25, 0.75, 1.0) * fr * 1.35 + vec3(0.3, 0.8, 1.0) * bands * 0.05 * uGlow;
        col = tint(col) * (0.55 + 0.5 * uGlow) + vec3(1.0) * spec * 0.9 + vec3(0.5, 0.85, 1.0) * spec2 * 0.25;
        float a = clamp(0.10 + fr * 0.8 + spec + uWave * 0.25, 0.0, 1.0);
        gl_FragColor = vec4(col, a);
      }`, { transparent: true }));
    this.glass.renderOrder = 2;
    orb.add(this.glass);

    // ---- anéis giroscópicos (metal/vidro), cada um com seu eixo
    const ringFS = `
      uniform float uSeg; uniform float uDots; uniform float uIdx; uniform float uDir;
      varying vec3 vN; varying vec3 vV; varying vec2 vUv; varying vec3 vP;
      void main() {
        float u = vUv.x; float v = vUv.y;
        float ndv = max(dot(vN, vV), 0.0); float fr = pow(1.0 - ndv, 3.0);
        vec3 L1 = normalize(vec3(0.4, 0.8, 0.5)); vec3 L2 = normalize(vec3(-0.6, -0.25, 0.75));
        float s1 = pow(max(dot(vN, normalize(L1 + vV)), 0.0), 90.0);
        float s2 = pow(max(dot(vN, normalize(L2 + vV)), 0.0), 28.0);
        float dif = max(dot(vN, L1), 0.0) * 0.55 + 0.25;
        vec3 col = vec3(0.04, 0.15, 0.40) * dif + vec3(0.22, 0.70, 1.0) * fr * 1.2;
        float seg = fract(u * uSeg);
        float gap = smoothstep(0.0, 0.025, seg) * smoothstep(1.0, 0.975, seg);
        col *= mix(0.25, 1.0, gap);
        float stripe = smoothstep(0.04, 0.0, abs(v - 0.25)) * step(0.3, fract(u * uSeg * 3.0));
        float stripe2 = smoothstep(0.025, 0.0, abs(v - 0.75));
        float eq = smoothstep(0.07, 0.0, min(v, 1.0 - v));
        float dots = pow(max(0.0, cos(u * 6.28318 * uDots)), 90.0) * eq;
        float p1 = fract(u - uTime * 0.22 * uDir + uIdx * 0.37);
        float p2 = fract(u + 0.5 - uTime * 0.22 * uDir + uIdx * 0.37);
        float pulse = (exp(-pow((p1 - 0.5) * 22.0, 2.0)) + exp(-pow((p2 - 0.5) * 22.0, 2.0))) * uTravel;
        vec3 cy = vec3(0.35, 0.88, 1.0);
        vec3 em = cy * stripe * (0.55 + 0.5 * uLevel) + cy * stripe2 * 0.25 + vec3(0.85, 0.97, 1.0) * dots * 1.6
                + cy * pulse * (0.6 + stripe * 2.0 + eq) * 1.3 + cy * uWave * 0.9 * (0.3 + stripe);
        col = tint(col) + tint(em) * uGlow + vec3(1.0) * s1 * 1.1 + vec3(0.45, 0.8, 1.0) * s2 * 0.35;
        gl_FragColor = vec4(col, 1.0);
      }`;
    const rings = [
      { R: 1.36, t: 0.075, seg: 24, dots: 6, tilt: [1.25, 0.0, 0.35], prec: 0.17, spin: 0.55 },
      { R: 1.62, t: 0.058, seg: 36, dots: 9, tilt: [0.35, 0.65, -0.95], prec: -0.12, spin: -0.42 },
      { R: 1.88, t: 0.068, seg: 48, dots: 12, tilt: [-0.55, 0.2, 1.3], prec: 0.09, spin: 0.32 },
      { R: 2.16, t: 0.044, seg: 64, dots: 16, tilt: [1.45, 0.15, -0.2], prec: -0.07, spin: -0.24 },
    ];
    this.rings = rings.map((c, i) => {
      const g = new THREE.Group(); g.rotation.set(c.tilt[0], c.tilt[1], c.tilt[2]);
      const m = new THREE.Mesh(new THREE.TorusGeometry(c.R, c.t, mobile ? 14 : 20, mobile ? 180 : 256),
        this.mat(ringFS, {}, { uSeg: { value: c.seg }, uDots: { value: c.dots }, uIdx: { value: i }, uDir: { value: c.spin > 0 ? 1 : -1 } }));
      g.add(m); orb.add(g);
      return { g, m, c, wob: Math.random() * 6 };
    });

    // ---- anéis holográficos finos (tracejados, aditivos)
    const holoFS = `
      uniform float uN; uniform float uA;
      varying vec3 vN; varying vec3 vV; varying vec2 vUv; varying vec3 vP;
      void main() {
        float ang = atan(vP.y, vP.x) / 6.28318 + 0.5;
        float dash = step(0.45, fract(ang * uN));
        float tick = step(0.92, fract(ang * uN * 0.25));
        vec3 c = vec3(0.35, 0.85, 1.0) * (dash * 0.7 + tick * 1.2);
        gl_FragColor = vec4(tint(c) * uGlow * uA * (1.0 + uWave), 1.0);
      }`;
    const holo = (rin, rout, n, a, tilt) => {
      const g = new THREE.Group(); g.rotation.set(tilt[0], tilt[1], tilt[2]);
      const m = new THREE.Mesh(new THREE.RingGeometry(rin, rout, 256, 1), this.mat(holoFS, { transparent: true, additive: true, side: THREE.DoubleSide }, { uN: { value: n }, uA: { value: a } }));
      g.add(m); orb.add(g); return { g, m };
    };
    this.holos = [holo(2.42, 2.46, 90, 0.55, [1.1, -0.4, 0.5]), holo(1.12, 1.135, 60, 0.6, [-0.3, 0.9, 0.2])];

    // ---- halo externo (sempre de frente para a câmera)
    this.halo = new THREE.Mesh(new THREE.RingGeometry(2.55, 3.15, 128, 1), this.mat(`
      varying vec3 vN; varying vec3 vV; varying vec2 vUv; varying vec3 vP;
      void main() {
        float r = length(vP.xy); float ang = atan(vP.y, vP.x);
        float soft = exp(-pow((r - 2.82) * 7.0, 2.0)) * 0.10;
        float line = smoothstep(0.012, 0.0, abs(r - 2.92)) * step(0.35, fract(ang * 24.0 / 6.28318 + uTime * 0.01)) * 0.35;
        vec3 c = vec3(0.3, 0.7, 1.0) * (soft + line) * (0.6 + 0.4 * uGlow + uWave);
        gl_FragColor = vec4(tint(c), 1.0);
      }`, { transparent: true, additive: true, side: THREE.DoubleSide }));
    orb.add(this.halo);

    // ---- base holográfica (metal escuro + anéis concêntricos com marcações)
    const base = this.base = new THREE.Group();
    base.position.y = this.baseY;
    root.add(base);
    const body = new THREE.Mesh(new THREE.CylinderGeometry(1.55, 1.95, 0.3, 96, 1, false), this.mat(`
      varying vec3 vN; varying vec3 vV; varying vec2 vUv; varying vec3 vP;
      void main() {
        float ndv = max(dot(vN, vV), 0.0); float fr = pow(1.0 - ndv, 2.5);
        float side = 1.0 - abs(vN.y);
        float line = smoothstep(0.02, 0.0, abs(vP.y - 0.11)) * side;
        float grooves = 0.85 + 0.15 * step(0.5, fract(vUv.x * 120.0));
        vec3 c = vec3(0.03, 0.05, 0.09) * grooves + vec3(0.15, 0.45, 0.8) * fr * 0.5;
        c += tint(vec3(0.3, 0.85, 1.0)) * line * 0.9 * uGlow;
        gl_FragColor = vec4(c, 1.0);
      }`));
    base.add(body);
    const top = new THREE.Mesh(new THREE.CircleGeometry(1.55, 128), this.mat(`
      varying vec3 vN; varying vec3 vV; varying vec2 vUv; varying vec3 vP;
      float ringAt(float r, float c, float w) { return smoothstep(w, 0.0, abs(r - c)); }
      void main() {
        float r = length(vP.xy) / 1.55; float ang = atan(vP.y, vP.x) / 6.28318 + 0.5;
        float a1 = fract(ang + uTime * 0.03); float a2 = fract(ang - uTime * 0.045); float a3 = fract(ang + uTime * 0.02);
        float g = 0.0;
        g += ringAt(r, 0.30, 0.012) * 0.9;
        g += ringAt(r, 0.52, 0.010) * step(0.25, fract(a1 * 12.0)) * 0.9;
        g += ringAt(r, 0.74, 0.008) * 0.8;
        g += ringAt(r, 0.93, 0.010) * 0.9;
        float ticks = step(0.8, fract(a2 * 72.0)) * step(0.80, r) * step(r, 0.90);
        float ticks2 = step(0.7, fract(a3 * 36.0)) * step(0.58, r) * step(r, 0.68);
        float groove = 0.5 + 0.5 * step(0.5, fract(r * 22.0));
        float center = exp(-r * r * 30.0);
        vec3 metal = vec3(0.025, 0.04, 0.075) * groove;
        vec3 c = metal + tint(vec3(0.3, 0.85, 1.0)) * (g + ticks * 0.6 + ticks2 * 0.45) * uGlow + tint(vec3(0.6, 0.9, 1.0)) * center * (0.8 + uLevel * 0.6);
        gl_FragColor = vec4(c + vec3(0.2, 0.7, 1.0) * uWave * 0.3 * (1.0 - r), 1.0);
      }`));
    top.rotation.x = -Math.PI / 2; top.position.y = 0.151; base.add(top);
    this.baseRings = [
      holo(1.72, 1.745, 120, 0.7, [-Math.PI / 2, 0, 0]),
      holo(1.98, 2.0, 48, 0.45, [-Math.PI / 2, 0, 0]),
    ];
    this.baseRings.forEach((h, i) => { orb.remove(h.g); base.add(h.g); h.g.position.y = 0.2 + i * 0.07; });
    // brilho no chão em volta da base
    const floor = new THREE.Sprite(new THREE.SpriteMaterial({ map: softTex, blending: THREE.AdditiveBlending, depthWrite: false, transparent: true, opacity: 0.35 }));
    floor.scale.set(5.5, 1.3, 1); floor.position.y = 0.15; base.add(floor);
    this.floor = floor;

    // ---- feixe vertical da base até o núcleo
    const H = this.coreY - (this.baseY + 0.15);
    const beamFS = `
      uniform float uA;
      varying vec3 vN; varying vec3 vV; varying vec2 vUv; varying vec3 vP;
      void main() {
        float ndv = abs(dot(vN, vV));
        float y = vUv.y;
        float stripes = 0.8 + 0.2 * sin(y * 40.0 - uTime * 4.0);
        float a = pow(ndv, 1.6) * (0.3 + 0.7 * (1.0 - y)) * stripes * smoothstep(1.0, 0.85, y);
        gl_FragColor = vec4(tint(vec3(0.3, 0.8, 1.0)) * a * uA * uGlow * (1.0 + uLevel * 0.5 + uWave), 1.0);
      }`;
    const beam = (rt, rb, a) => {
      const m = new THREE.Mesh(new THREE.CylinderGeometry(rt, rb, H, 48, 1, true), this.mat(beamFS, { transparent: true, additive: true, side: THREE.DoubleSide }, { uA: { value: a } }));
      m.position.y = this.baseY + 0.15 + H / 2; root.add(m); return m;
    };
    this.beams = [beam(0.2, 0.55, 0.55), beam(0.05, 0.13, 1.0)];

    // ---- partículas (orbitando o núcleo e subindo da base)
    const N = mobile ? 170 : 280;
    const seeds = new Float32Array(N * 4);
    for (let i = 0; i < N * 4; i++) seeds[i] = Math.random();
    const pg = new THREE.BufferGeometry();
    pg.setAttribute("position", new THREE.BufferAttribute(new Float32Array(N * 3), 3));
    pg.setAttribute("aSeed", new THREE.BufferAttribute(seeds, 4));
    this.pU = { uPix: { value: 1 }, uSpeed: { value: 1 }, uBaseY: { value: this.baseY + 0.2 - this.coreY }, uCoreY: { value: 0.0 } };
    const pts = new THREE.Points(pg, new THREE.ShaderMaterial({
      uniforms: Object.assign({}, this.U, this.pU),
      vertexShader: `
        attribute vec4 aSeed; uniform float uTime; uniform float uPix; uniform float uSpeed; uniform float uBaseY; uniform float uCoreY;
        varying float vA;
        void main() {
          vec3 p;
          if (aSeed.w < 0.62) {
            float r = 1.25 + aSeed.x * 2.1;
            float ang = aSeed.y * 6.28318 + uTime * uSpeed * (0.10 + 0.22 * aSeed.z) / (0.5 + r * 0.4);
            float incl = (aSeed.z - 0.5) * 2.2;
            p = vec3(cos(ang) * r, sin(ang) * r * sin(incl) * 0.55 + (aSeed.w - 0.31) * 0.9, sin(ang) * r * cos(incl));
            vA = 0.3 + 0.7 * aSeed.z;
          } else {
            float t = fract(aSeed.y + uTime * uSpeed * (0.04 + 0.07 * aSeed.z));
            float rr = 0.12 + aSeed.x * 1.2 * (1.0 - t * 0.75);
            float ang = aSeed.z * 6.28318 + t * 2.5;
            p = vec3(cos(ang) * rr, mix(uBaseY, uCoreY, t), sin(ang) * rr);
            vA = smoothstep(0.0, 0.12, t) * smoothstep(1.0, 0.65, t);
          }
          vec4 mv = modelViewMatrix * vec4(p, 1.0);
          gl_PointSize = (1.0 + aSeed.x * 2.4) * uPix * (7.0 / -mv.z);
          gl_Position = projectionMatrix * mv;
        }`,
      fragmentShader: COMMON + `
        varying float vA;
        void main() { float d = length(gl_PointCoord - 0.5); float a = smoothstep(0.5, 0.0, d); gl_FragColor = vec4(tint(vec3(0.55, 0.9, 1.0)) * a * vA * (0.6 + 0.5 * uGlow), 1.0); }`,
      transparent: true, depthWrite: false, blending: THREE.AdditiveBlending,
    }));
    pts.frustumCulled = false;
    orb.add(pts);
    this.points = pts;

    // ---- onda de confirmação (sucesso)
    this.waveMesh = new THREE.Mesh(new THREE.SphereGeometry(1, 48, 24), this.mat(`
      uniform float uP;
      varying vec3 vN; varying vec3 vV; varying vec2 vUv; varying vec3 vP;
      void main() { float fr = pow(1.0 - max(dot(vN, vV), 0.0), 2.0); float a = fr * (1.0 - uP) * 0.9; gl_FragColor = vec4(vec3(0.45, 0.9, 1.0) * a, 1.0); }`,
      { transparent: true, additive: true }, { uP: { value: 0 } }));
    this.waveMesh.visible = false;
    orb.add(this.waveMesh);
  }

  resize() {
    const w = Math.max(1, this.host.clientWidth), h = Math.max(1, this.host.clientHeight);
    this.renderer.setSize(w, h, false);
    const cam = this.camera;
    cam.aspect = w / h;
    const tanH = Math.tan(THREE.MathUtils.degToRad(cam.fov / 2));
    const halfH = 2.95, halfW = 2.75, cy = -0.12;
    const dist = Math.max(halfH / tanH, halfW / (tanH * cam.aspect)) * 1.04;
    cam.position.set(0, cy + dist * 0.085, dist);
    cam.lookAt(0, cy, 0);
    cam.updateProjectionMatrix();
    this.pU.uPix.value = this.renderer.getPixelRatio() * Math.min(w, h) / 420;
  }

  setState(s) { if (PRESETS[s]) this.state = s; }
  setLevel(v) { if (typeof v === "number" && isFinite(v)) { this.level = Math.max(0, Math.min(1, v)); this.levelT = performance.now(); } }
  success() { this.wave = 0; this.ondas = (this.ondas || 0) + 1; }

  sync() {
    const vis = !this.overlay.hidden && !document.hidden && !this.dead;
    if (vis && !this.running) { this.running = true; this.last = performance.now(); this.resize(); this.raf = requestAnimationFrame((t) => this.frame(t)); }
    else if (!vis && this.running) { this.running = false; cancelAnimationFrame(this.raf); }
  }

  fail() {
    this.dead = true; this.running = false; cancelAnimationFrame(this.raf);
    this.overlay.classList.remove("has-core");
    window.LutherCore.ok = false;
  }

  frame(now) {
    if (!this.running) return;
    this.raf = requestAnimationFrame((t) => this.frame(t));
    let dt = Math.min(0.1, (now - this.last) / 1000);
    this.last = now;
    // adapta a resolução se ficar lento (celular antigo)
    this.slow = this.slow * 0.97 + (dt > 0.034 ? 1 : 0) * 0.03;
    if (this.slow > 0.6 && this.renderer.getPixelRatio() > 1) { this.renderer.setPixelRatio(1); this.resize(); this.slow = 0; }
    const motion = this.reduce ? 0.15 : 1;
    this.t += dt * motion;
    const t = this.t;
    const P = PRESETS[this.state] || PRESETS.inativo;
    const k = 1 - Math.exp(-dt * 3.0);
    for (const key in P) this.cur[key] += (P[key] - this.cur[key]) * k;
    const C = this.cur;
    this.err += ((this.state === "erro" ? 1 : 0) - this.err) * (1 - Math.exp(-dt * 5));

    // nível: real (recebido há < 0,6 s) ou simulado
    const fresh = performance.now() - this.levelT < 600;
    this.fonteNivel = fresh ? "real" : "simulado";
    let lv;
    if (fresh) lv = this.level;
    else if (this.state === "falando") lv = 0.35 + 0.35 * Math.abs(Math.sin(t * 7.3) * Math.sin(t * 2.3 + 1.1)) + 0.1 * Math.sin(t * 13.0);
    else if (this.state === "ouvindo") lv = 0.12 + 0.08 * Math.sin(t * 3.1);
    else lv = 0;
    this.levelSmooth += (lv * C.react - this.levelSmooth) * (1 - Math.exp(-dt * 14));
    const L = Math.max(0, this.levelSmooth);
    if (this.overlay.dataset.nivel !== this.fonteNivel) this.overlay.dataset.nivel = this.fonteNivel;

    const beat = this.reduce ? 0 : C.beat * (0.5 + 0.5 * Math.sin(t * C.hz * 6.2832));
    const errBlink = this.err * (0.5 + 0.5 * Math.sin(now / 1000 * 9.0));
    const glow = C.glow + beat * 0.18 + L * 0.55 - errBlink * 0.15;

    // onda de sucesso
    let waveV = 0;
    if (this.wave >= 0) {
      this.wave += dt / 1.15;
      const p = this.wave;
      if (p >= 1) { this.wave = -1; this.waveMesh.visible = false; }
      else {
        this.waveMesh.visible = true;
        const s = 1.0 + p * 2.4; this.waveMesh.scale.set(s, s, s);
        this.waveMesh.material.uniforms.uP.value = p;
        waveV = Math.sin(p * Math.PI) * 0.9;
      }
    }

    const U = this.U;
    U.uTime.value = t; U.uGlow.value = glow; U.uErr.value = this.err; U.uWave.value = waveV;
    U.uTravel.value = this.reduce ? 0 : C.travel; U.uLevel.value = L;
    this.pU.uSpeed.value = (0.6 + C.spin * 0.8) * (this.reduce ? 0.2 : 1);

    // núcleo e brilhos
    const cs = 1 + beat * 0.12 + L * 0.45 + waveV * 0.25;
    this.coreMesh.scale.setScalar(cs);
    this.glows.forEach((g, i) => {
      const s = g.userData.s * (1 + (beat * 0.1 + L * (0.35 - i * 0.08)) + waveV * 0.2);
      g.scale.set(s, s, 1);
      g.material.opacity = g.userData.op * Math.min(1.4, glow);
      g.material.color.setRGB(1, 1 - this.err * 0.55, 1 - this.err * 0.8);
    });
    this.haze.material.color.setRGB(1, 1 - this.err * 0.6, 1 - this.err * 0.85);
    this.floor.material.color.copy(this.haze.material.color);

    // giroscópio: cada anel gira no próprio eixo e o eixo precessa devagar
    const sp = C.spin * motion;
    this.rings.forEach((r, i) => {
      r.m.rotation.z += r.c.spin * sp * dt * 1.6;
      r.g.rotateOnWorldAxis(Y_AXIS, r.c.prec * sp * dt * 2.2);
      r.g.rotation.x += Math.sin(t * 0.3 + r.wob) * 0.0009 * motion;
    });
    this.holos.forEach((h, i) => { h.m.rotation.z += (i ? -0.25 : 0.18) * sp * dt; h.g.rotateOnWorldAxis(Y_AXIS, (i ? 0.05 : -0.04) * sp * dt); });
    this.baseRings.forEach((h, i) => { h.m.rotation.z += (i ? -0.12 : 0.09) * motion * dt; });
    this.glass.rotation.y += 0.05 * motion * dt;
    this.halo.quaternion.copy(this.camera.quaternion);
    this.orb.position.y = this.coreY + (this.reduce ? 0 : Math.sin(t * 0.8) * 0.04);

    this.renderer.render(this.scene, this.camera);
  }
}
const Y_AXIS = new THREE.Vector3(0, 1, 0);

// ------------------------------------------------------------------ ligação com a tela Jarvis (luther.js)
(function init() {
  const overlay = document.getElementById("jarvis");
  const host = document.getElementById("jarvis-stage");
  const api = window.LutherCore = window.LutherCore || {};
  api.ok = false;
  if (!overlay || !host) return;
  if (new URLSearchParams(location.search).get("nucleo") === "css" || !webglOk()) {
    overlay.classList.add("no-core");
    return;
  }
  let core;
  try { core = new Core(host, overlay); }
  catch (e) { overlay.classList.add("no-core"); return; }
  overlay.classList.add("has-core");
  api.ok = true;
  api.setState = (s) => core.setState(s);
  api.setLevel = (v) => core.setLevel(v);
  api.success = () => core.success();
  Object.defineProperty(api, "fonteNivel", { get: () => core.fonteNivel, configurable: true });
  Object.defineProperty(api, "rodando", { get: () => core.running, configurable: true });
  api.estado = () => core.state;
  Object.defineProperty(api, "ondas", { get: () => core.ondas || 0, configurable: true });
  Object.defineProperty(api, "reduzido", { get: () => core.reduce, configurable: true });
  Object.defineProperty(api, "dpr", { get: () => core.renderer.getPixelRatio(), configurable: true });
  // estado atual da tela (o luther.js muda data-state)
  const seguir = () => core.setState(overlay.dataset.state || "inativo");
  new MutationObserver(seguir).observe(overlay, { attributes: true, attributeFilter: ["data-state"] });
  seguir();
  document.dispatchEvent(new CustomEvent("luther-core-pronto"));
})();
