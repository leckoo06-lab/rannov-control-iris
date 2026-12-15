/* Íris holográfica — o "rosto" SEM cabeça humana (v13.1): dois olhos de luz e uma boca de onda sonora.
 *
 *   Olhos : desenhados no shader (amêndoa com delineado e cílios de luz, íris ciano com fibras, pupila,
 *           brilhos). Piscam, olham, abrem mais (atenção), "sorriem" (pálpebra de baixo sobe) e se preocupam.
 *   Boca  : uma linha de luz. Calada = sorriso discreto; falando = onda que vibra com o volume REAL da voz.
 *   Aura  : um contorno de rosto quase invisível, só para ancorar os olhos.
 * Sem modelo 3D para baixar: tudo é calculado na placa de vídeo.
 */
import * as THREE from "three";
import { U } from "./materiais.js";

const ESC = 0.12;            // "raio" da cabeça invisível (mesma escala da energia, anéis e base)

const OLHO_FRAG = /* glsl */`
uniform float uTime, uBrilho, uFalha, uForma, uLado, uAbre, uSorri, uPreoc;
uniform vec2 uOlhar; uniform vec3 uCor, uCor2;
varying vec2 vUv;
float h(vec2 p){ return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453); }
float rn(vec2 p){ vec2 i = floor(p), f = fract(p); f = f*f*(3.0-2.0*f);
  return mix(mix(h(i), h(i+vec2(1,0)), f.x), mix(h(i+vec2(0,1)), h(i+vec2(1,1)), f.x), f.y); }
void main() {
  vec2 p = (vUv * 2.0 - 1.0) * vec2(1.0, 0.62);
  p.x *= uLado;                                   // +x = canto de fora (espelhado no olho esquerdo)
  float x = clamp(p.x / 0.86, -1.0, 1.0);
  float inclina = 0.07 * (x + 1.0) * 0.5;         // canto de fora levemente puxado para cima (olhar felino)
  float ab = max(uAbre, 0.0);
  float sup = 0.30 * pow(max(0.0, 1.0 - x*x), 0.75) * ab + inclina;
  float inf = -0.21 * pow(max(0.0, 1.0 - x*x), 0.95) * ab * (1.0 - uSorri * 0.65) + inclina * 0.6 + uSorri * 0.05 * ab;
  float px = fwidth(p.y) * 1.2;
  float dentro = smoothstep(-px, px, sup - p.y) * smoothstep(-px, px, p.y - inf) * step(abs(p.x), 0.86);

  // íris
  vec2 c = vec2(uOlhar.x * 0.28 * uLado, uOlhar.y * 0.12 + 0.01);
  vec2 d = p - c;
  float r = length(d) / 0.235;
  float ang = atan(d.y, d.x);
  float fibras = 0.55 + 0.45 * rn(vec2(ang * 7.0, r * 3.0 - uTime * 0.05)) * (0.6 + 0.4 * rn(vec2(ang * 23.0, r * 9.0)));
  vec3 corIris = mix(vec3(0.75, 0.98, 1.0), uCor, smoothstep(0.15, 0.75, r)) * (0.45 + 0.4 * fibras);
  corIris = mix(corIris, mix(uCor, uCor2, 0.5) * 0.5, smoothstep(0.82, 1.0, r));            // aro escuro
  float iris = 1.0 - smoothstep(0.97, 1.02, r);
  float pupila = 1.0 - smoothstep(0.30, 0.36, r);
  float anelPupila = smoothstep(0.30, 0.36, r) * (1.0 - smoothstep(0.36, 0.48, r));
  vec3 cor = vec3(0.02, 0.06, 0.16) + uCor * 0.06;                                          // "branco" do olho: azul escuro
  cor = mix(cor, corIris, iris);
  cor = mix(cor, vec3(0.0, 0.02, 0.06), pupila * 0.9);
  cor += uCor * anelPupila * 1.2;
  // brilhos
  float b1 = 1.0 - smoothstep(0.035, 0.05, length(p - c - vec2(-0.075, 0.07)));
  float b2 = 1.0 - smoothstep(0.012, 0.022, length(p - c - vec2(0.07, -0.06)));
  cor += vec3(1.0) * (b1 * 0.9 + b2 * 0.6);
  // sombra da pálpebra de cima sobre o olho
  cor *= 0.55 + 0.45 * smoothstep(0.0, 0.12, sup - p.y);
  float aOlho = dentro * (0.55 + iris * 0.6 + b1);

  // delineado: linha da pálpebra de cima que continua num "rabinho" no canto de fora
  float dSup = abs(p.y - sup);
  float lid = (1.0 - smoothstep(0.010, 0.030, dSup)) * step(abs(p.x), 0.86);
  float xa = p.x - 0.86;
  float rabo = (1.0 - smoothstep(0.008, 0.024, abs(p.y - (sup + 0.0) - xa * 0.55))) * step(0.0, xa) * (1.0 - smoothstep(0.0, 0.2, xa));
  float dInf = abs(p.y - inf);
  float lidInf = (1.0 - smoothstep(0.006, 0.018, dInf)) * step(abs(p.x), 0.8) * 0.45;
  // cílios: traços curtos na metade de fora, saindo da pálpebra
  float cil = 0.0;
  if (p.x > 0.05 && ab > 0.25) {
    float k = fract((p.x + 0.02) * 9.0);
    float alt = p.y - sup;
    float incl = alt * 0.7;
    cil = (1.0 - smoothstep(0.03, 0.09, abs(fract((p.x - incl) * 9.0) - 0.5))) * step(0.0, alt) * (1.0 - smoothstep(0.0, 0.07 + p.x * 0.05, alt));
  }
  // sobrancelha: arco fino e suave (sobe no meio quando preocupada)
  float sx = p.x;
  float sy = 0.43 + 0.05 * (1.0 - sx*sx) - uPreoc * 0.09 * (sx + 0.2) + 0.035 * (ab - 1.0);
  float sob = (1.0 - smoothstep(0.008, 0.03, abs(p.y - sy))) * smoothstep(0.95, 0.6, abs(sx + 0.05)) * 0.55;
  vec3 corLinha = mix(uCor, vec3(0.85, 0.97, 1.0), 0.35);
  float aLinhas = lid * 1.1 + rabo * 0.9 + lidInf + cil * 0.55 + sob * 0.6;
  cor = cor * aOlho + corLinha * aLinhas * 0.8;
  float a = clamp(aOlho + aLinhas, 0.0, 1.5);
  float falha = 1.0 - uFalha * step(0.7, h(vec2(floor(vUv.y * 40.0), floor(uTime * 18.0)))) * 0.9;
  gl_FragColor = vec4(cor, a * uBrilho * falha * smoothstep(0.2, 0.9, uForma));
}`;

const BOCA_FRAG = /* glsl */`
uniform float uTime, uBrilho, uForma, uNivel, uSorri, uPreoc, uFala;
uniform vec3 uCor, uCor2;
varying vec2 vUv;
void main() {
  vec2 p = vUv * 2.0 - 1.0;                       // x -1..1, y -1..1 (placa achatada)
  float env = pow(max(0.0, 1.0 - p.x * p.x), 1.3);
  float curva = (0.18 * uSorri - 0.14 * uPreoc) * (p.x * p.x - 0.35);       // sorriso / preocupação
  float onda = 0.0;
  onda += sin(p.x * 9.0 + uTime * 13.0) * 0.55;
  onda += sin(p.x * 17.0 - uTime * 19.0) * 0.3;
  onda += sin(p.x * 31.0 + uTime * 27.0) * 0.15;
  float amp = uNivel * uFala * 0.62 * env;
  float y = curva + onda * amp;
  float d = abs(p.y - y);
  float esp = 0.035 + amp * 0.05;
  float nucleo = 1.0 - smoothstep(esp * 0.4, esp, d);
  float brilho = exp(-d * d / (esp * esp * 9.0)) * 0.55;
  float compr = smoothstep(1.0, 0.55 - uFala * 0.25, abs(p.x)) ;            // falando a linha fica mais comprida
  vec3 cor = mix(uCor, vec3(0.9, 0.98, 1.0), nucleo * 0.6) + uCor2 * amp * 0.8;
  gl_FragColor = vec4(cor, (nucleo + brilho) * compr * uBrilho * (0.55 + 0.45 * (1.0 - uFala) + uNivel * 0.6) * smoothstep(0.4, 1.0, uForma));
}`;

const AURA_FRAG = /* glsl */`
uniform float uTime, uBrilho, uForma; uniform vec3 uCor, uCor2; varying vec2 vUv;
void main() {
  vec2 p = vUv * 2.0 - 1.0;
  p.y += 0.12 * (1.0 - p.x * p.x) * step(p.y, 0.0) * -0.0;
  float yy = p.y < 0.0 ? p.y / (1.0 - 0.28 * (1.0 + p.y)) : p.y;          // queixo mais fino
  float r = length(vec2(p.x * 1.0, yy * 0.78));
  float contorno = (1.0 - smoothstep(0.0, 0.05, abs(r - 0.8))) * 0.10 * (0.6 + 0.4 * sin(atan(p.y, p.x) * 3.0 + uTime * 0.4));
  float vel = (1.0 - smoothstep(0.0, 0.8, r)) * 0.07;
  gl_FragColor = vec4(mix(uCor2, uCor, 0.6), (contorno + vel) * uBrilho * uForma);
}`;

const VERT = /* glsl */`varying vec2 vUv; void main(){ vUv = uv; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0); }`;

function placa(w, h, frag, extra) {
  const m = new THREE.ShaderMaterial({
    uniforms: { ...U, ...extra }, vertexShader: VERT, fragmentShader: frag,
    transparent: true, depthWrite: false, blending: THREE.AdditiveBlending,
  });
  m.extensions = { derivatives: true };
  const mesh = new THREE.Mesh(new THREE.PlaneGeometry(w, h), m);
  mesh.frustumCulled = false;
  return mesh;
}

export function criarOlhos() {
  return new Olhos();
}

class Olhos {
  constructor() {
    this.raio = ESC;
    this.centro = new THREE.Vector3(0, 0, 0);
    this.pivo = new THREE.Vector3(0, -ESC * 1.6, 0);
    this.grupo = new THREE.Group();
    this.grupo.position.copy(this.pivo);
    const rostoG = new THREE.Group();
    rostoG.position.set(0, -this.pivo.y, 0);
    this.grupo.add(rostoG);
    this.rostoG = rostoG;
    this.expr = { abre: 1, sorri: 0.15, preoc: 0 };            // valores atuais
    this.alvo = { abre: 1, sorri: 0.15, preoc: 0 };
    const extraOlho = () => ({ uLado: { value: 1 }, uAbre: { value: 1 }, uSorri: { value: 0 }, uPreoc: { value: 0 }, uOlhar: { value: new THREE.Vector2() } });
    this.olhoD = placa(ESC * 0.95, ESC * 0.95 * 0.62 * 1.25, OLHO_FRAG, extraOlho());
    this.olhoE = placa(ESC * 0.95, ESC * 0.95 * 0.62 * 1.25, OLHO_FRAG, extraOlho());
    this.olhoE.material.uniforms.uLado.value = -1;
    this.olhoD.position.set(ESC * 0.47, 0, ESC * 0.05);
    this.olhoE.position.set(-ESC * 0.47, 0, ESC * 0.05);
    this.olhoD.rotation.y = 0.12; this.olhoE.rotation.y = -0.12;      // leve curvatura do "rosto"
    this.boca = placa(ESC * 0.62, ESC * 0.2, BOCA_FRAG, { uSorri: { value: 0.2 }, uPreoc: { value: 0 }, uFala: { value: 0 } });
    this.boca.position.set(0, -ESC * 0.78, ESC * 0.02);
    this.aura = placa(ESC * 2.3, ESC * 2.6, AURA_FRAG, {});
    this.aura.position.set(0, -ESC * 0.25, -ESC * 0.1);
    this.aura.renderOrder = 1; this.olhoD.renderOrder = this.olhoE.renderOrder = 3; this.boca.renderOrder = 3;
    rostoG.add(this.aura, this.olhoE, this.olhoD, this.boca);
    this.olharAtual = new THREE.Vector2(); this.olharAlvo = new THREE.Vector2();
    this.piscando = 0; this.proxPiscar = 2.5; this.fala = 0;
    this.nomes = new Set(["abre", "sorri", "preoc"]);
  }

  definir(n, v) { if (n in this.alvo) this.alvo[n] = v; }
  olhar(x, y) { this.olharAlvo.set(x, y); }
  piscar() { if (this.piscando <= 0) this.piscando = 0.16; }

  atualizar(dt, L, falando) {
    this.proxPiscar -= dt;
    if (this.proxPiscar <= 0) { this.piscar(); this.proxPiscar = Math.random() < 0.18 ? 0.3 : 2.2 + Math.random() * 4.6; }
    let pisca = 0;
    if (this.piscando > 0) { this.piscando -= dt; pisca = Math.sin(Math.max(0, this.piscando) / 0.16 * Math.PI); }
    const k = 1 - Math.exp(-dt * 8);
    for (const n in this.alvo) this.expr[n] += (this.alvo[n] - this.expr[n]) * k;
    this.olharAtual.lerp(this.olharAlvo, 1 - Math.exp(-dt * 14));
    this.fala += ((falando ? 1 : 0) - this.fala) * (1 - Math.exp(-dt * 6));
    for (const o of [this.olhoD, this.olhoE]) {
      const u = o.material.uniforms;
      u.uAbre.value = this.expr.abre * (1 - pisca);
      u.uSorri.value = this.expr.sorri;
      u.uPreoc.value = this.expr.preoc;
      u.uOlhar.value.copy(this.olharAtual);
    }
    const ub = this.boca.material.uniforms;
    ub.uSorri.value = this.expr.sorri; ub.uPreoc.value = this.expr.preoc; ub.uFala.value = this.fala;
  }
}
