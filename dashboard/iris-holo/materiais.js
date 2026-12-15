/* Íris holográfica — materiais (shaders) do rosto, olhos e detalhes.
 * Todos aceitam morph targets (expressões, boca, piscar) via os trechos padrão do three.js.
 * "U" são os uniforms compartilhados: hora, cores, brilho, falha (instabilidade) e materialização.
 */
import * as THREE from "three";

export const U = {
  uTime: { value: 0 },
  uCor: { value: new THREE.Color(0.25, 0.85, 1.0) },      // ciano
  uCor2: { value: new THREE.Color(0.55, 0.35, 1.0) },     // violeta
  uBrilho: { value: 1 },
  uFalha: { value: 0 },          // 0..1 instabilidade (erro / fora do ar)
  uForma: { value: 1 },          // 0..1 materialização (0 = só partículas, 1 = rosto inteiro)
  uCorteY: { value: 0 },         // altura do pescoço (some em partículas abaixo disso)
  uNivel: { value: 0 },          // nível da voz / microfone
};

const VERT = /* glsl */`
#include <common>
#include <morphtarget_pars_vertex>
varying vec3 vN; varying vec3 vV; varying vec3 vW; varying vec3 vON;
void main() {
  #include <beginnormal_vertex>
  #include <morphinstance_vertex>
  #include <morphnormal_vertex>
  #include <begin_vertex>
  #include <morphtarget_vertex>
  vec4 w = modelMatrix * vec4(transformed, 1.0);
  vW = w.xyz;
  vON = normalize(objectNormal);
  vN = normalize(mat3(modelMatrix) * objectNormal);
  vV = normalize(cameraPosition - w.xyz);
  gl_Position = projectionMatrix * viewMatrix * w;
}`;

const COMUM = /* glsl */`
uniform float uTime, uBrilho, uFalha, uForma, uCorteY, uNivel;
uniform vec3 uCor, uCor2;
varying vec3 vN; varying vec3 vV; varying vec3 vW; varying vec3 vON;
float hash(vec2 p) { return fract(sin(dot(p, vec2(12.9898, 78.233))) * 43758.5453); }
// some no pescoço e na materialização em "pó de luz"
float dissolver() {
  float h = hash(floor(vW.xy * 420.0) + floor(vW.z * 300.0));
  float pesc = smoothstep(uCorteY + 0.05, uCorteY + 0.2, vW.y);
  float alt = (vW.y - uCorteY) / 0.4;                         // materializa de baixo para cima
  float forma = smoothstep(alt - 0.15, alt + 0.05, uForma * 1.2);
  float m = pesc * forma;
  return m * step(h, m * 1.35);
}
float falha() {
  if (uFalha <= 0.0) return 1.0;
  float linha = hash(vec2(floor(vW.y * 70.0), floor(uTime * 18.0)));
  return 1.0 - uFalha * step(0.72, linha) * 0.9;
}`;

// pele de luz: luz de cima-frente modela as feições (testa, maçãs, nariz acesos; olhos e laterais mais escuros),
// borda acesa (fresnel), linhas finas de varredura e uma faixa de luz que sobe devagar
const FRAG_ROSTO = /* glsl */`
${COMUM}
void main() {
  vec3 n = normalize(vN), v = normalize(vV);
  float ndv = clamp(dot(n, v), 0.0, 1.0);
  float borda = pow(1.0 - ndv, 2.6);
  vec3 luz = normalize(vec3(0.25, 0.75, 0.62));
  float dif = clamp(dot(n, luz), 0.0, 1.0);
  float esp = pow(clamp(dot(reflect(-luz, n), v), 0.0, 1.0), 18.0);
  float corpo = 0.03 + 0.24 * pow(dif, 1.8) + esp * 0.16;
  float scan = 0.88 + 0.12 * sin(gl_FragCoord.y * 1.6 - uTime * 4.0);
  float faixa = smoothstep(0.03, 0.0, abs(fract(vW.y * 2.4 - uTime * 0.16) - 0.5)) * 0.6;
  vec3 fundo = vec3(0.08, 0.22, 1.0) * 0.55 + uCor2 * 0.25;                       // azul profundo nas sombras
  vec3 cor = mix(fundo, uCor * vec3(0.75, 0.95, 1.0), pow(dif, 1.4));
  cor = mix(cor, uCor2, borda * 0.35);
  cor = mix(cor, vec3(0.8, 0.95, 1.0), esp * 0.35);
  float a = (corpo + borda * 1.35 + faixa * 0.2) * scan * uBrilho * dissolver() * falha();
  gl_FragColor = vec4(cor * (0.95 + faixa), a);
}`;

// olhos: íris ciano bem definida que aponta para onde o olho olha; o branco do olho quase some
const FRAG_OLHO = /* glsl */`
${COMUM}
uniform float uAbertura;
void main() {
  float frente = clamp(dot(normalize(vON), vec3(0.0, 0.0, 1.0)), 0.0, 1.0);
  float iris = smoothstep(0.905, 0.935, frente);
  float aro = smoothstep(0.90, 0.915, frente) * (1.0 - smoothstep(0.93, 0.95, frente));
  float pupila = smoothstep(0.982, 0.99, frente);
  float brilhoPonto = smoothstep(0.996, 0.999, dot(normalize(vN), normalize(vV + vec3(0.25, 0.3, 0.0))));
  vec3 cor = uCor * (0.18 + iris * 1.9 + aro * 1.4) + vec3(0.9, 0.98, 1.0) * (iris * 0.35 + brilhoPonto * 2.0);
  cor *= 1.0 - pupila * 0.7;
  float a = (0.06 + iris * 1.0 + aro * 0.6 + brilhoPonto) * (0.7 + uBrilho * 0.4) * dissolver() * falha();
  gl_FragColor = vec4(cor, a);
}`;

// detalhes (sobrancelha, cílios, dentes): traço de luz simples
const FRAG_DETALHE = /* glsl */`
${COMUM}
uniform float uForca;
void main() {
  float a = uForca * uBrilho * dissolver() * falha();
  gl_FragColor = vec4(mix(uCor, uCor2, 0.25) * 1.2, a);
}`;

function mat(frag, extra = {}) {
  return new THREE.ShaderMaterial({
    uniforms: { ...U, ...extra },
    vertexShader: VERT, fragmentShader: frag,
    transparent: true, depthWrite: false, depthTest: true,
    blending: THREE.AdditiveBlending, side: THREE.FrontSide,
  });
}

export const materialRosto = () => mat(FRAG_ROSTO);
export const materialOlho = () => mat(FRAG_OLHO, { uAbertura: { value: 1 } });
export const materialDetalhe = (forca) => mat(FRAG_DETALHE, { uForca: { value: forca } });
// passa só profundidade: o lado de trás da cabeça e o interior da boca não "vazam" pela frente
// (empurrado um tiquinho para trás: evita "briga" de profundidade com o próprio rosto -> manchas)
export const materialProfundidade = () => new THREE.MeshBasicMaterial({ colorWrite: false, depthWrite: true,
  polygonOffset: true, polygonOffsetFactor: 1, polygonOffsetUnits: 4 });
