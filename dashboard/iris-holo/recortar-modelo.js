// Gera iris-cabeca.glb: só cabeça e pescoço do avatar MPFB (CC0), sem roupas, cabelo, ossos nem texturas.
const {NodeIO}=require('@gltf-transform/core');const {ALL_EXTENSIONS}=require('@gltf-transform/extensions');
const {prune,dedup,weld,quantize,meshopt,reorder,sparse,simplify}=require('@gltf-transform/functions');const {MeshoptEncoder,MeshoptDecoder}=require('meshoptimizer');
const CORTE=1.40;
(async()=>{await MeshoptEncoder.ready;await MeshoptDecoder.ready;
const io=new NodeIO().registerExtensions(ALL_EXTENSIONS).registerDependencies({'meshopt.encoder':MeshoptEncoder,'meshopt.decoder':MeshoptDecoder});
const d=await io.read(process.argv[2]);const r=d.getRoot();
for(const n of r.listNodes()){const m=n.getMesh();if(!m)continue;const nome=m.getName();
  if(/casualsuit|ponytail|tongue/.test(nome)){n.dispose();m.dispose();continue;}
  n.setSkin(null); require('./podar.js')(m);
  for(const p of m.listPrimitives()){
    for(const s of ['JOINTS_0','WEIGHTS_0','TEXCOORD_0','TEXCOORD_1','TANGENT'])if(p.getAttribute(s)){const a=p.getAttribute(s);p.setAttribute(s,null);}
    p.setMaterial(null);
    if(nome==='base'){ // remove triângulos abaixo do pescoço
      const pos=p.getAttribute('POSITION'),idx=p.getIndices(),arr=idx.getArray(),v=[0,0,0],out=[];
      for(let i=0;i<arr.length;i+=3){let ok=true;for(let k=0;k<3;k++){pos.getElement(arr[i+k],v);if(v[1]<CORTE){ok=false;break;}}if(ok)out.push(arr[i],arr[i+1],arr[i+2]);}
      idx.setArray(new Uint32Array(out));
    }
  }
}
for(const s of r.listSkins())s.dispose();
for(const t of r.listTextures())t.dispose();for(const m of r.listMaterials())m.dispose();
await d.transform(prune({keepAttributes:false}),dedup(),reorder({encoder:MeshoptEncoder}),quantize(),sparse({ratio:1/3}));
await io.write(process.argv[3],d);
for(const m of r.listMeshes()){const p=m.listPrimitives()[0];console.log(m.getName(),p.getAttribute('POSITION').getCount(),'verts',p.listTargets().length,'alvos');}
})();
