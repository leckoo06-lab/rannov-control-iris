// Página de teste: troca de estado pelos botões; nível de fala sintético SÓ aqui (no painel vem o som real).
import { iniciarHolograma } from "./iris-holo.min.js";
const q = new URLSearchParams(location.search);
const ov = document.getElementById("jarvis");
try {
  const api = await iniciarHolograma(document.getElementById("jarvis-stage"), ov);
  window.iris = api;
  api.setState(q.get("estado") || "inativo");
  if (q.get("q")) api.qualidade(q.get("q"));
  for (const s of ["inativo", "ouvindo", "pensando", "falando", "erro"]) {
    const b = document.createElement("button"); b.textContent = s; b.onclick = () => api.setState(s);
    document.getElementById("barra").appendChild(b);
  }
  const bs = document.createElement("button"); bs.textContent = "sucesso"; bs.onclick = () => api.success();
  document.getElementById("barra").appendChild(bs);
  setInterval(() => { if (api.estado() === "falando") api.setLevel(Math.abs(Math.sin(performance.now() / 90)) * Math.abs(Math.sin(performance.now() / 410)) * 0.9); }, 50);
  console.log("IRIS-OK expressoes=" + api.expressoes().length);
} catch (e) { console.log("IRIS-ERRO " + (e && e.stack || e)); }
// depuração: ?dbg=normal pinta a cabeça com cores de normal; mostra caixa e números no título
if (q.get("dbg") && window.iris) {
  const d = window.iris._debug;
  const THREE_ = d.rosto.grupo.constructor;
  d.rosto.grupo.traverse((o) => { if (o.isMesh && q.get("dbg") === "normal") { o.material = new (o.material.constructor === Object ? Object : o.material.constructor)(); } });
  console.log("IRIS-DBG base=" + d.rosto.base.toFixed(3) + " altura=" + d.rosto.altura.toFixed(3) + " centro=" + d.rosto.centro.toArray().map((v) => v.toFixed(3)) +
    " cam=" + d.camera.position.toArray().map((v) => v.toFixed(3)) + " malhas=" + d.rosto.malhas.map((m) => m.name + ":" + m.userData.parte + "@" + m.position.toArray().map((v) => v.toFixed(2)) + "s" + m.scale.x.toFixed(3)).join(" | "));
}
