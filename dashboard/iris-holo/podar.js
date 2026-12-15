// Mantém só as expressões usadas pela Íris (o resto pesa e não serve).
const USADAS = new Set(("eyeBlinkLeft eyeBlinkRight eyeLookUpLeft eyeLookUpRight eyeLookDownLeft eyeLookDownRight eyeLookInLeft eyeLookInRight " +
 "eyeLookOutLeft eyeLookOutRight eyeWideLeft eyeWideRight eyeSquintLeft eyeSquintRight browDownLeft browDownRight browInnerUp " +
 "browOuterUpLeft browOuterUpRight mouthSmileLeft mouthSmileRight mouthFrownLeft mouthFrownRight mouthPressLeft mouthPressRight " +
 "mouthClose jawOpen cheekSquintLeft cheekSquintRight mouthPucker mouthFunnel viseme_sil viseme_PP viseme_FF viseme_TH viseme_DD " +
 "viseme_kk viseme_CH viseme_SS viseme_nn viseme_RR viseme_aa viseme_E viseme_I viseme_O viseme_U").split(" "));
module.exports = function podar(mesh) {
  const nm = mesh.getName();
  const ok = (n) => USADAS.has(n) && (/lash/.test(nm) ? /^eye/.test(n) : /brow/.test(nm) ? /^(brow|eye(Blink|Wide|Squint))/.test(n) : /teeth/.test(nm) ? /^(jaw|viseme|mouthClose)/.test(n) : true);
  const nomes = (mesh.getExtras() || {}).targetNames || [];
  if (!nomes.length) return;
  const manter = [];
  for (const p of mesh.listPrimitives()) {
    const alvos = p.listTargets();
    alvos.forEach((t, i) => { if (!ok(nomes[i])) p.removeTarget(t); });
  }
  nomes.forEach((n) => { if (ok(n)) manter.push(n); });
  mesh.setWeights(new Array(manter.length).fill(0));
  mesh.setExtras({ ...(mesh.getExtras() || {}), targetNames: manter });
};
