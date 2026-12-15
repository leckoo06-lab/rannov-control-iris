@echo off
rem Gera iris-holo.min.js (um arquivo só, minificado) a partir dos módulos desta pasta.
rem Rodar depois de mexer em qualquer .js daqui:  build.cmd   (precisa do Node/npx)
cd /d %~dp0
npx --yes esbuild@0.28.2 index.js --bundle --format=esm --minify --target=es2020 --alias:three=../vendor/three/r187/three.module.js --outfile=iris-holo.min.js
