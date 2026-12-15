/* Íris holográfica — rosto: carrega a cabeça 3D (MPFB, CC0, recortada em iris-cabeca.glb),
 * aplica os materiais de luz e controla as expressões (morph targets no padrão ARKit + visemas).
 *
 *   rosto.definir("mouthSmileLeft", 0.3)   -> valor alvo (suavizado a cada quadro)
 *   rosto.olhar(x, y)                      -> direção do olhar (-1..1)
 *   rosto.piscar()                         -> pisca agora
 */
import * as THREE from "three";
import { GLTFLoader } from "../vendor/three/r187/addons/loaders/GLTFLoader.js";
import { materialRosto, materialOlho, materialDetalhe, materialProfundidade, U } from "./materiais.js";

const URL_MODELO = "/assets/iris-holo/iris-cabeca.glb?v=1";

export async function carregarRosto() {
  const loader = new GLTFLoader();
  const gltf = await loader.loadAsync(URL_MODELO);
  return new Rosto(gltf.scene);
}

class Rosto {
  constructor(cena) {
    this.grupo = new THREE.Group();          // gira a cabeça inteira (pivô no pescoço)
    this.malhas = [];
    this.alvo = {}; this.atual = {};
    const caixa = new THREE.Box3();
    cena.updateMatrixWorld(true);
    cena.traverse((o) => {
      if (!o.isMesh) return;
      const nome = (o.name || "") + " " + (o.parent ? o.parent.name : "");
      const m = /high-poly/i.test(nome) ? "olho" : /brow/i.test(nome) ? "sobrancelha" : /lash/i.test(nome) ? "cilios"
        : /teeth/i.test(nome) ? "dentes" : "rosto";
      o.userData.parte = m;
      o.matrixWorld.decompose(o.position, o.quaternion, o.scale);   // guarda a posição de mundo antes de trocar de pai
      if (m === "rosto") caixa.expandByObject(o);
      this.malhas.push(o);
    });
    // centraliza: o centro da cabeça vira a origem do grupo
    const rosto = this.malhas.find((o) => o.userData.parte === "rosto");
    const bb = new THREE.Box3().setFromObject(rosto);
    this.base = bb.min.y;                                   // altura do corte no pescoço
    const topo = bb.max.y;
    this.altura = topo - this.base;                         // cabeça + pescoço
    this.raio = 0.118 * (this.altura / 0.417);              // raio da cabeça (cabeça ≈ 56% da altura do recorte)
    this.centro = new THREE.Vector3((bb.min.x + bb.max.x) / 2, topo - this.raio, (bb.min.z + bb.max.z) / 2 + this.raio * 0.15);
    this.pivo = new THREE.Vector3(this.centro.x, topo - this.raio * 2.25, this.centro.z - this.raio * 0.2);   // no pescoço
    const desloca = new THREE.Group();
    desloca.position.copy(this.pivo).multiplyScalar(-1);
    this.grupo.position.copy(this.pivo);
    this.grupo.add(desloca);
    for (const o of this.malhas) {
      const parte = o.userData.parte;
      o.material = parte === "rosto" ? materialRosto() : parte === "olho" ? materialOlho()
        : materialDetalhe(parte === "dentes" ? 0.12 : parte === "cilios" ? 1.1 : 0.35);
      o.frustumCulled = false;
      o.renderOrder = parte === "rosto" ? 2 : 3;
      desloca.add(o);                                       // mantém a posição de mundo original (sem pai antes)
      if (parte === "rosto") {                              // passe de profundidade com as MESMAS expressões
        const prof = new THREE.Mesh(o.geometry, materialProfundidade());
        prof.position.copy(o.position); prof.quaternion.copy(o.quaternion); prof.scale.copy(o.scale);
        prof.morphTargetInfluences = o.morphTargetInfluences;
        prof.morphTargetDictionary = o.morphTargetDictionary;
        prof.renderOrder = 1; prof.frustumCulled = false;
        desloca.add(prof);
      }
    }
    U.uCorteY.value = this.base;
    this.nomes = new Set();
    for (const o of this.malhas) for (const n in (o.morphTargetDictionary || {})) this.nomes.add(n);
    this.olharAtual = new THREE.Vector2(); this.olharAlvo = new THREE.Vector2();
    this.piscando = 0; this.proxPiscar = 2.5;
  }

  tem(nome) { return this.nomes.has(nome); }
  definir(nome, v) { this.alvo[nome] = v; }
  zerar(prefixo) { for (const n in this.alvo) if (!prefixo || n.startsWith(prefixo)) this.alvo[n] = 0; }
  olhar(x, y) { this.olharAlvo.set(x, y); }
  piscar() { if (this.piscando <= 0) this.piscando = 0.17; }

  atualizar(dt, veloc = 12) {
    // piscar natural: intervalo variável, às vezes duplo
    this.proxPiscar -= dt;
    if (this.proxPiscar <= 0) {
      this.piscar();
      this.proxPiscar = Math.random() < 0.18 ? 0.32 : 2.2 + Math.random() * 4.6;
    }
    let pisca = 0;
    if (this.piscando > 0) { this.piscando -= dt; pisca = Math.sin(Math.max(0, this.piscando) / 0.17 * Math.PI); }

    // olhar (suave, com pequenas sacadas)
    this.olharAtual.lerp(this.olharAlvo, 1 - Math.exp(-dt * 14));
    const ox = this.olharAtual.x, oy = this.olharAtual.y;
    const g = {
      eyeLookOutLeft: Math.max(0, ox), eyeLookInRight: Math.max(0, ox),
      eyeLookInLeft: Math.max(0, -ox), eyeLookOutRight: Math.max(0, -ox),
      eyeLookUpLeft: Math.max(0, oy), eyeLookUpRight: Math.max(0, oy),
      eyeLookDownLeft: Math.max(0, -oy), eyeLookDownRight: Math.max(0, -oy),
    };

    const k = 1 - Math.exp(-dt * veloc);
    for (const n in this.alvo) {
      const a = this.atual[n] || 0;
      this.atual[n] = a + (this.alvo[n] - a) * k;
    }
    for (const o of this.malhas) {
      const dic = o.morphTargetDictionary, inf = o.morphTargetInfluences;
      if (!dic || !inf) continue;
      for (const n in this.atual) { const i = dic[n]; if (i !== undefined) inf[i] = this.atual[n]; }
      for (const n in g) { const i = dic[n]; if (i !== undefined) inf[i] = Math.min(1, g[n] * 0.9); }
      const piscaBase = (this.atual.eyeBlinkLeft || 0);
      for (const n of ["eyeBlinkLeft", "eyeBlinkRight"]) {
        const i = dic[n]; if (i !== undefined) inf[i] = Math.min(1, Math.max(piscaBase, pisca));
      }
    }
  }
}
