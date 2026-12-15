/* Íris holográfica — energia em volta do rosto:
 *   Filamentos  : "cabelo" de luz que sobe e escorre como chama (fitas animadas na placa de vídeo)
 *   Partículas  : poeira de luz orbitando; converge e se espalha ao pensar
 *   Anéis       : órbitas inclinadas girando (velocidade e direção mudam com o estado)
 *   Base        : plataforma luminosa de onde a projeção sai + feixe de luz
 * Tudo é animado no shader (CPU quase parada): só os uniforms mudam a cada quadro.
 */
import * as THREE from "three";
import { U } from "./materiais.js";

export const E = {                  // uniforms próprios da energia
  uAtiv: { value: 0.3 },            // atividade dos filamentos (0 calmo .. 1 agitado)
  uConv: { value: 0 },              // partículas convergindo (pensando)
  uEscala: { value: 0.12 },         // tamanho da cabeça (metros do modelo)
};

const NOISE = /* glsl */`
float h1(float n) { return fract(sin(n) * 43758.5453); }
float ruido(float x) { float i = floor(x), f = fract(x); return mix(h1(i), h1(i + 1.0), f * f * (3.0 - 2.0 * f)); }`;

// ------------------------------------------------------------ filamentos
export function criarFilamentos(qtd, centro, escala) {
  const SEG = 56;
  const base = new THREE.BufferGeometry();
  const t = [], lado = [], idx = [];
  for (let i = 0; i <= SEG; i++) { t.push(i / SEG, i / SEG); lado.push(-1, 1); }
  for (let i = 0; i < SEG; i++) { const a = i * 2; idx.push(a, a + 1, a + 2, a + 1, a + 3, a + 2); }
  const geo = new THREE.InstancedBufferGeometry();
  geo.setIndex(idx);
  geo.setAttribute("position", new THREE.Float32BufferAttribute(new Array((SEG + 1) * 2 * 3).fill(0), 3));
  geo.setAttribute("aT", new THREE.Float32BufferAttribute(t, 1));
  geo.setAttribute("aLado", new THREE.Float32BufferAttribute(lado, 1));
  // 3 tipos de fio: 0 = penteado (nasce na linha do cabelo, passa por cima da cabeça e solta para trás/cima),
  // 1 = mechas que emolduram o rosto e descem até abaixo do queixo, 2 = chamas longas que sobem girando
  const seeds = new Float32Array(qtd * 4), tipo = new Float32Array(qtd);
  const sorteio = () => Math.random();
  for (let i = 0; i < qtd; i++) {
    const r = i / qtd, tp = r < 0.42 ? 0 : r < 0.78 ? 1 : 2;
    tipo[i] = tp;
    let ang, el;
    if (tp === 0) { ang = (sorteio() - 0.5) * 3.4; el = 0.32 + sorteio() * 0.5 + Math.abs(ang) * 0.08; }
    else if (tp === 1) { ang = (sorteio() < 0.5 ? -1 : 1) * (1.05 + sorteio() * 0.75); el = 0.05 + sorteio() * 0.55; }
    else { ang = (sorteio() - 0.5) * 4.0; el = 0.85 + sorteio() * 0.6; }
    seeds.set([ang, el, 0.75 + sorteio() * 0.6, sorteio() * 100], i * 4);
  }
  geo.setAttribute("aSeed", new THREE.InstancedBufferAttribute(seeds, 4));
  geo.setAttribute("aTipo", new THREE.InstancedBufferAttribute(tipo, 1));
  geo.instanceCount = qtd;
  base.dispose();

  const mat = new THREE.ShaderMaterial({
    uniforms: { ...U, ...E, uCentro: { value: centro.clone() } },
    transparent: true, depthWrite: false, blending: THREE.AdditiveBlending, side: THREE.DoubleSide,
    vertexShader: /* glsl */`
      ${NOISE}
      attribute float aT; attribute float aLado; attribute vec4 aSeed; attribute float aTipo;
      uniform float uTime, uAtiv, uNivel, uEscala, uForma; uniform vec3 uCentro;
      varying float vT; varying float vSeed; varying float vTipo;
      vec3 esfera(float ang, float el, float r) { return uCentro + vec3(sin(ang) * cos(el), sin(el), cos(ang) * cos(el)) * r * uEscala; }
      vec3 curva(float t) {
        float ang = aSeed.x, el = aSeed.y, L = aSeed.z * (1.0 + 0.3 * uAtiv), w = uTime * (0.3 + uAtiv * 0.8) + aSeed.w;
        float onda = (ruido(t * 3.0 + w) - 0.5), onda2 = (ruido(t * 2.4 - w * 1.2 + 9.0) - 0.5);
        vec3 p;
        if (aTipo < 0.5) {                 // penteado: abraça o crânio e solta atrás como chama
          float e = el + t * 1.9 * L;
          float r = 1.0 + 0.12 * sin(t * 3.14) + pow(max(0.0, t - 0.5), 2.0) * 2.2 * L;
          p = esfera(ang * (1.0 - t * 0.35), min(e, 2.6), r);
          p.y += pow(max(0.0, t - 0.5), 2.0) * uEscala * 1.6 * L;
          p.x += onda * uEscala * 0.35 * t; p.z += onda2 * uEscala * 0.25 * t;
        } else if (aTipo < 1.5) {          // mechas: descem emoldurando o rosto
          float e = el - t * 1.75 * L;
          float r = 1.06 + 0.25 * t + 0.1 * sin(t * 6.0 + w);
          p = esfera(ang + sign(ang) * t * 0.25, max(e, -1.35), r);
          p.y -= max(0.0, t - 0.65) * uEscala * 1.3 * L;
          p.x += onda * uEscala * 0.3 * t; p.z += onda2 * uEscala * 0.2 * t - t * uEscala * 0.15;
        } else {                           // chama longa: sobe girando
          p = esfera(ang, el, 1.03);
          float sobe = t * uEscala * 3.0 * L;
          p.y += sobe;
          p.x += (sin(t * 4.5 + w + ang) * 0.45 + onda * 0.5) * uEscala * t * L;
          p.z += (cos(t * 3.8 + w * 0.8 + ang) * 0.35 - 0.4) * uEscala * t * L;
        }
        p += (ruido(t * 9.0 + w * 3.0) - 0.5) * uNivel * uEscala * 0.12 * t;   // treme com a voz
        return p;
      }
      void main() {
        vT = aT; vSeed = aSeed.w; vTipo = aTipo;
        vec3 p = curva(aT), q = curva(min(1.0, aT + 0.02));
        vec4 wp = modelMatrix * vec4(p, 1.0), wq = modelMatrix * vec4(q, 1.0);
        vec3 tan = normalize(wq.xyz - wp.xyz + 1e-5);
        vec3 lado = normalize(cross(tan, normalize(cameraPosition - wp.xyz)));
        float larg = uEscala * (aTipo > 1.5 ? 0.018 : 0.011) * (1.0 - aT * 0.8) * (0.6 + 0.4 * sin(aSeed.w));
        wp.xyz += lado * aLado * larg;
        gl_Position = projectionMatrix * viewMatrix * wp;
      }`,
    fragmentShader: /* glsl */`
      uniform float uTime, uBrilho, uAtiv, uForma, uFalha; uniform vec3 uCor, uCor2;
      varying float vT; varying float vSeed; varying float vTipo;
      void main() {
        float corpo = smoothstep(0.0, 0.18, vT) * pow(1.0 - vT, 1.1);
        float pulso = 0.55 + 0.45 * sin(vT * 22.0 - uTime * (2.5 + uAtiv * 5.0) + vSeed);
        vec3 cor = mix(uCor, uCor2, clamp(vT * 1.1 + 0.15 * sin(vSeed), 0.0, 1.0));
        float a = corpo * pulso * (0.38 + 0.4 * uAtiv) * uBrilho * smoothstep(0.0, 0.6, uForma) * (vTipo > 1.5 ? 0.8 : vTipo < 0.5 ? 0.55 : 1.0);
        gl_FragColor = vec4(cor * 1.4, a);
      }`,
  });
  const m = new THREE.Mesh(geo, mat);
  m.frustumCulled = false; m.renderOrder = 4;
  return m;
}

// ------------------------------------------------------------ partículas
export function criarParticulas(qtd, centro, escala) {
  const geo = new THREE.BufferGeometry();
  const pos = new Float32Array(qtd * 3), dado = new Float32Array(qtd * 4);
  for (let i = 0; i < qtd; i++) {
    dado.set([Math.random() * Math.PI * 2, 1.2 + Math.random() * 2.6, (Math.random() - 0.5) * 2.6, Math.random()], i * 4);
  }
  geo.setAttribute("position", new THREE.BufferAttribute(pos, 3));
  geo.setAttribute("aDado", new THREE.BufferAttribute(dado, 4));
  const mat = new THREE.ShaderMaterial({
    uniforms: { ...U, ...E, uCentro: { value: centro.clone() }, uPx: { value: 1 } },
    transparent: true, depthWrite: false, blending: THREE.AdditiveBlending,
    vertexShader: /* glsl */`
      attribute vec4 aDado; uniform float uTime, uConv, uEscala, uAtiv, uPx, uForma; uniform vec3 uCentro;
      varying float vA; varying float vR;
      void main() {
        float ang = aDado.x + uTime * (0.10 + 0.25 / aDado.y) * (1.0 + uAtiv);
        float r = aDado.y * uEscala * (1.0 - uConv * 0.45 * (0.5 + 0.5 * sin(uTime * 2.0 + aDado.w * 6.28)));
        r *= mix(0.15, 1.0, uForma);
        vec3 p = uCentro + vec3(cos(ang) * r, aDado.z * uEscala + sin(uTime * 0.6 + aDado.w * 9.0) * uEscala * 0.12, sin(ang) * r * 0.8);
        vec4 mv = viewMatrix * modelMatrix * vec4(p, 1.0);
        gl_Position = projectionMatrix * mv;
        gl_PointSize = uPx * (1.5 + 3.5 * aDado.w) * (0.6 / -mv.z);
        vA = 0.35 + 0.65 * fract(aDado.w * 13.0 + uTime * 0.3); vR = aDado.w;
      }`,
    fragmentShader: /* glsl */`
      uniform float uBrilho; uniform vec3 uCor, uCor2; varying float vA; varying float vR;
      void main() {
        float d = length(gl_PointCoord - 0.5);
        float a = smoothstep(0.5, 0.0, d);
        gl_FragColor = vec4(mix(uCor, uCor2, step(0.78, vR)) * 1.3, a * vA * 0.5 * uBrilho);
      }`,
  });
  const p = new THREE.Points(geo, mat);
  p.frustumCulled = false; p.renderOrder = 5;
  return p;
}

// ------------------------------------------------------------ anéis orbitais
export function criarAneis(centro, escala) {
  const grupo = new THREE.Group();
  grupo.position.copy(centro);
  const defs = [            // raio (x cabeça), inclinação, velocidade, traços
    [2.3, 0.28, 0.22, 3.0], [2.9, -0.18, -0.14, 5.0], [3.6, 0.12, 0.09, 2.0], [1.9, -0.36, 0.3, 7.0],
  ];
  for (const [r, inc, vel, tracos] of defs) {
    const geo = new THREE.TorusGeometry(r * escala, escala * 0.008, 6, 260);
    const mat = new THREE.ShaderMaterial({
      uniforms: { ...U, ...E, uTracos: { value: tracos }, uFase: { value: Math.random() * 6 } },
      transparent: true, depthWrite: false, blending: THREE.AdditiveBlending,
      vertexShader: /* glsl */`varying vec2 vUv; void main(){ vUv = uv; gl_Position = projectionMatrix * modelViewMatrix * vec4(position,1.0); }`,
      fragmentShader: /* glsl */`
        uniform float uTime, uBrilho, uTracos, uFase, uForma; uniform vec3 uCor, uCor2; varying vec2 vUv;
        void main() {
          float x = fract(vUv.x * uTracos + uFase);
          float arco = smoothstep(0.0, 0.08, x) * smoothstep(0.75, 0.45, x);
          float brilho = pow(smoothstep(0.62, 0.45, x) * smoothstep(0.38, 0.45, x), 2.0) * 1.6;
          vec3 cor = mix(uCor, uCor2, 0.5 + 0.5 * sin(vUv.x * 6.28 * 2.0 + uTime * 0.2));
          gl_FragColor = vec4(cor * (1.0 + brilho), (arco * 0.5 + brilho) * 0.55 * uBrilho * uForma);
        }`,
    });
    const anel = new THREE.Mesh(geo, mat);
    const pivo = new THREE.Group();
    anel.rotation.x = Math.PI / 2 - 0.32;        // inclinado para a câmera: vira elipse, não risco
    pivo.rotation.z = inc; pivo.add(anel);
    pivo.userData.vel = vel; pivo.userData.anel = anel;
    grupo.add(pivo);
  }
  grupo.renderOrder = 6;
  return grupo;
}

// ------------------------------------------------------------ base / plataforma
export function criarBase(y, escala) {
  const grupo = new THREE.Group();
  grupo.position.y = y;
  const disco = new THREE.Mesh(new THREE.CircleGeometry(escala * 3.2, 96), new THREE.ShaderMaterial({
    uniforms: { ...U, ...E }, transparent: true, depthWrite: false, blending: THREE.AdditiveBlending,
    vertexShader: /* glsl */`varying vec2 vP; void main(){ vP = position.xy; gl_Position = projectionMatrix * modelViewMatrix * vec4(position,1.0); }`,
    fragmentShader: /* glsl */`
      uniform float uTime, uBrilho, uNivel, uEscala; uniform vec3 uCor, uCor2; varying vec2 vP;
      void main() {
        float r = length(vP) / (uEscala * 3.2);
        float a = atan(vP.y, vP.x);
        float aneis = 0.0;
        for (int i = 0; i < 5; i++) { float ri = 0.18 + float(i) * 0.19; aneis += smoothstep(0.012, 0.0, abs(r - ri)) * (0.5 + 0.5 * sin(a * float(3 + i * 2) + uTime * (i % 2 == 0 ? 0.6 : -0.4))); }
        float onda = smoothstep(0.03, 0.0, abs(r - fract(uTime * 0.35 + uNivel * 0.2))) * (1.0 - r);
        float centro = exp(-r * r * 30.0) * (1.4 + uNivel);
        vec3 cor = mix(uCor, uCor2, smoothstep(0.3, 1.0, r) * 0.6);
        float alfa = (aneis * 0.6 + centro + onda * 0.6) * smoothstep(1.0, 0.85, r) * uBrilho;
        gl_FragColor = vec4(cor * 1.3, alfa);
      }`,
  }));
  disco.rotation.x = -Math.PI / 2;
  grupo.add(disco);
  // feixe de luz subindo da base até o pescoço
  const feixe = new THREE.Mesh(new THREE.CylinderGeometry(escala * 0.55, escala * 1.4, escala * 2.2, 48, 1, true), new THREE.ShaderMaterial({
    uniforms: { ...U, ...E }, transparent: true, depthWrite: false, blending: THREE.AdditiveBlending, side: THREE.DoubleSide,
    vertexShader: /* glsl */`varying vec2 vUv; varying vec3 vN; varying vec3 vV; void main(){ vUv = uv; vec4 w = modelMatrix * vec4(position,1.0); vN = normalize(mat3(modelMatrix) * normal); vV = normalize(cameraPosition - w.xyz); gl_Position = projectionMatrix * viewMatrix * w; }`,
    fragmentShader: /* glsl */`
      uniform float uTime, uBrilho, uNivel; uniform vec3 uCor; varying vec2 vUv; varying vec3 vN; varying vec3 vV;
      void main() {
        float lado = pow(abs(dot(normalize(vN), normalize(vV))), 1.5);
        float raios = 0.6 + 0.4 * sin(vUv.x * 80.0 + uTime * 1.5) * sin(vUv.x * 37.0 - uTime);
        float a = smoothstep(0.0, 0.25, 1.0 - vUv.y) * smoothstep(1.0, 0.0, 1.0 - vUv.y) * lado * raios * 0.12 * (1.0 + uNivel) * uBrilho;
        gl_FragColor = vec4(uCor * 1.2, a);
      }`,
  }));
  feixe.position.y = escala * 1.1;
  grupo.add(feixe);
  return grupo;
}
