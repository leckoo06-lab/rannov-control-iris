/* Íris holográfica — máquina de estados visual.
 * Recebe SÓ estados reais do painel (data-state do #jarvis): inativo, ouvindo, pensando, falando, erro.
 * Deriva dois a partir de fatos reais: "dormindo" (muito tempo inativa) e "fora" (servidor sem responder).
 * Cada estado define alvos (cor, brilho, atividade, expressões); a transição é sempre suave.
 */
import * as THREE from "three";

export const PERFIS = {
  //            cor principal        cor 2               brilho ativ  conv  anel  expressões
  inativo:  { c1: [0.25, 0.80, 1.0], c2: [0.50, 0.35, 1.0], brilho: 0.85, ativ: 0.30, conv: 0.0, anel: 1.0, exp: { abre: 1.0, sorri: 0.25, preoc: 0 } },
  ouvindo:  { c1: [0.30, 0.92, 1.0], c2: [0.45, 0.45, 1.0], brilho: 1.10, ativ: 0.55, conv: 0.0, anel: 1.6, exp: { abre: 1.18, sorri: 0.1, preoc: 0 } },
  pensando: { c1: [0.42, 0.62, 1.0], c2: [0.70, 0.40, 1.0], brilho: 1.00, ativ: 0.85, conv: 1.0, anel: -2.4, exp: { abre: 0.9, sorri: 0.0, preoc: 0.15 } },
  falando:  { c1: [0.28, 0.88, 1.0], c2: [0.55, 0.40, 1.0], brilho: 1.15, ativ: 0.60, conv: 0.0, anel: 1.3, exp: { abre: 1.05, sorri: 0.3, preoc: 0 } },
  erro:     { c1: [1.00, 0.45, 0.55], c2: [0.70, 0.30, 0.90], brilho: 0.80, ativ: 0.20, conv: 0.0, anel: 0.4, exp: { abre: 1.0, sorri: 0.0, preoc: 0.8 } },
  dormindo: { c1: [0.20, 0.55, 0.95], c2: [0.40, 0.30, 0.85], brilho: 0.45, ativ: 0.12, conv: 0.0, anel: 0.35, exp: { abre: 0.45, sorri: 0.2, preoc: 0 } },
  fora:     { c1: [0.55, 0.60, 0.75], c2: [0.45, 0.40, 0.65], brilho: 0.55, ativ: 0.10, conv: 0.0, anel: 0.2, exp: { abre: 0.8, sorri: 0.0, preoc: 0.4 } },
};
const DORMIR_S = 300;          // 5 min parada -> dormindo

export class Estados {
  constructor() {
    this.real = "inativo"; this.visual = "inativo"; this.desde = performance.now();
    this.fora = false;
    this.c1 = new THREE.Color(...PERFIS.inativo.c1); this.c2 = new THREE.Color(...PERFIS.inativo.c2);
    this.brilho = 0.85; this.ativ = 0.3; this.conv = 0; this.anel = 1;
  }
  definir(s) {
    if (!PERFIS[s] || s === "dormindo" || s === "fora") return;
    if (s !== this.real) { this.real = s; this.desde = performance.now(); }
  }
  definirFora(v) { this.fora = !!v; }
  atualizar(dt) {
    let v = this.real;
    if (this.fora) v = "fora";
    else if (v === "inativo" && (performance.now() - this.desde) / 1000 > DORMIR_S) v = "dormindo";
    this.visual = v;
    const p = PERFIS[v], k = 1 - Math.exp(-dt * (v === "dormindo" ? 0.6 : 4));
    this.c1.lerp(new THREE.Color(...p.c1), k); this.c2.lerp(new THREE.Color(...p.c2), k);
    this.brilho += (p.brilho - this.brilho) * k;
    this.ativ += (p.ativ - this.ativ) * k;
    this.conv += (p.conv - this.conv) * k;
    this.anel += (p.anel - this.anel) * (1 - Math.exp(-dt * 2));
    return p;
  }
}
