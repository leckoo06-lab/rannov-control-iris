// v13.7 — Celular como mouse do PC. Fala com /ws/mouse (server/celular.py → SendInput).
(() => {
  const $ = (s) => document.querySelector(s);
  const estado = $('#estado'), pad = $('#pad'), vel = $('#vel');
  let ws = null, aberto = false;
  vel.value = localStorage.getItem('mouse_vel') || '2.5';
  vel.addEventListener('input', () => localStorage.setItem('mouse_vel', vel.value));

  function conectar() {
    ws = new WebSocket((location.protocol === 'https:' ? 'wss://' : 'ws://') + location.host + '/ws/mouse');
    ws.onopen = () => { aberto = true; estado.textContent = 'CONECTADO'; estado.classList.add('ok'); };
    ws.onclose = (e) => {
      aberto = false; estado.classList.remove('ok');
      if (e.code === 4401) { estado.textContent = 'ENTRE NO PAINEL'; setTimeout(() => location.href = '/login', 1200); return; }
      estado.textContent = 'RECONECTANDO…'; setTimeout(conectar, 1200);
    };
  }
  const env = (o) => { if (aberto && ws.readyState === 1) ws.send(JSON.stringify(o)); };
  conectar();
  document.addEventListener('visibilitychange', () => { if (!document.hidden && !aberto) conectar(); });

  // --- movimento acumulado e enviado a cada quadro (fica liso mesmo com muitos toques)
  let accX = 0, accY = 0, rolX = 0, rolY = 0;
  function quadro() {
    if (accX || accY) { env({ m: [accX, accY] }); accX = accY = 0; }
    if (rolX || rolY) { env({ r: [rolX, rolY] }); rolX = rolY = 0; }
    requestAnimationFrame(quadro);
  }
  requestAnimationFrame(quadro);

  const toques = new Map();
  let inicio = 0, maxDedos = 0, moveu = 0, segurando = false, timerSegurar = null, ult = null;

  const acel = (d) => { const v = parseFloat(vel.value); const a = Math.abs(d); return d * v * (a > 6 ? 1 + (a - 6) * 0.12 : 1); };
  const centro = () => { let x = 0, y = 0; toques.forEach((t) => { x += t.x; y += t.y; }); return { x: x / toques.size, y: y / toques.size }; };

  pad.addEventListener('pointerdown', (e) => {
    e.preventDefault();
    pad.setPointerCapture(e.pointerId);
    toques.set(e.pointerId, { x: e.clientX, y: e.clientY });
    if (toques.size === 1) {
      inicio = performance.now(); maxDedos = 1; moveu = 0;
      clearTimeout(timerSegurar);
      timerSegurar = setTimeout(() => {      // segurar parado = começa a arrastar
        if (moveu < 8 && toques.size === 1) { segurando = true; env({ d: 'esq' }); pad.classList.add('arrastando'); navigator.vibrate?.(30); }
      }, 450);
    }
    maxDedos = Math.max(maxDedos, toques.size);
    ult = centro();
    pad.classList.add('ativo');
  });

  pad.addEventListener('pointermove', (e) => {
    if (!toques.has(e.pointerId)) return;
    e.preventDefault();
    toques.set(e.pointerId, { x: e.clientX, y: e.clientY });
    const c = centro();
    const dx = c.x - ult.x, dy = c.y - ult.y;
    ult = c;
    moveu += Math.abs(dx) + Math.abs(dy);
    if (toques.size >= 2) { rolX += dx; rolY += dy; }
    else { accX += acel(dx); accY += acel(dy); }
  });

  function fim(e) {
    if (!toques.has(e.pointerId)) return;
    toques.delete(e.pointerId);
    if (toques.size) { ult = centro(); return; }
    clearTimeout(timerSegurar);
    pad.classList.remove('ativo');
    const rapido = performance.now() - inicio < 260 && moveu < 10;
    if (segurando) { env({ u: 'esq' }); segurando = false; pad.classList.remove('arrastando'); }
    else if (rapido) env({ c: maxDedos >= 2 ? 'dir' : 'esq' });
  }
  pad.addEventListener('pointerup', fim);
  pad.addEventListener('pointercancel', fim);

  // --- botões
  document.querySelectorAll('[data-c]').forEach((b) => {
    b.addEventListener('pointerdown', (e) => { e.preventDefault(); b.classList.add('apertado'); env({ d: b.dataset.c }); });
    const solta = () => { if (b.classList.contains('apertado')) { b.classList.remove('apertado'); env({ u: b.dataset.c }); } };
    b.addEventListener('pointerup', solta); b.addEventListener('pointerleave', solta); b.addEventListener('pointercancel', solta);
  });
  document.querySelectorAll('[data-k]').forEach((b) => b.addEventListener('click', () => env({ k: b.dataset.k })));

  // --- teclado: o que você digita vai direto para o PC
  const texto = $('#texto');
  $('#teclado-btn').addEventListener('click', () => {
    const t = $('#teclado'); t.hidden = !t.hidden; if (!t.hidden) texto.focus();
  });
  let anterior = '';
  texto.addEventListener('input', () => {
    const v = texto.value;
    if (v.startsWith(anterior)) { const novo = v.slice(anterior.length); if (novo) env({ t: novo }); }
    else { for (let i = 0; i < anterior.length - v.length; i++) env({ k: 'apagar' }); }
    anterior = v;
    if (v.length > 60) { texto.value = ''; anterior = ''; }
  });
  texto.addEventListener('keydown', (e) => {
    if (e.key === 'Enter') { e.preventDefault(); env({ k: 'enter' }); texto.value = ''; anterior = ''; }
    else if (e.key === 'Backspace' && !texto.value) env({ k: 'apagar' });
  });

  // --- v13.10 modo seguro: sem certificado instalado o celular mostra "site não confiável"
  function pedirSeguro(motivo) {
    micTxt.className = 'mic-txt';
    micTxt.innerHTML = motivo + '<br><a class="seg" href="https://' + location.hostname + ':8443/mouse">🔒 JÁ CONFIEI NO RANNOV → ABRIR SEGURO</a>' +
      '<a class="seg" href="/certificado">⬇ CONFIAR NO RANNOV (1ª vez, 1 minuto)</a>';
  }
  // --- v13.8 MANDAR ÁUDIO: grava no celular, o PC transcreve (Whisper local) e digita onde o cursor estiver
  const micBtn = $('#mic-btn'), micTxt = $('#mic-txt'), micEnter = $('#mic-enter');
  micEnter.checked = localStorage.getItem('mic_enter') === '1';
  micEnter.addEventListener('change', () => localStorage.setItem('mic_enter', micEnter.checked ? '1' : '0'));
  const avisa = (t, c = '') => { micTxt.textContent = t; micTxt.className = 'mic-txt ' + c; };
  let gravador = null, pedacos = [], fluxo = null;
  async function comecar() {
    if (!window.isSecureContext || !navigator.mediaDevices) {   // microfone só abre em https
      pedirSeguro('O microfone do celular só abre no modo seguro.');
      return;
    }
    try { fluxo = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } }); }
    catch (e) { avisa('O celular não liberou o microfone. Permita o microfone para este site e tente de novo.', 'erro'); return; }
    pedacos = [];
    gravador = new MediaRecorder(fluxo);
    gravador.ondataavailable = (e) => { if (e.data.size) pedacos.push(e.data); };
    gravador.onstop = enviar;
    gravador.start();
    micBtn.classList.add('gravando'); micBtn.textContent = '⏹ PARAR E ENVIAR';
    avisa('Ouvindo… fale e toque de novo para enviar.');
    navigator.vibrate?.(20);
  }
  async function enviar() {
    fluxo.getTracks().forEach((t) => t.stop());
    micBtn.classList.remove('gravando'); micBtn.classList.add('pensando'); micBtn.textContent = '… ESCREVENDO NO PC';
    try {
      const blob = new Blob(pedacos, { type: gravador.mimeType || 'audio/webm' });
      const r = await fetch('/api/ditado?enter=' + (micEnter.checked ? 1 : 0), {
        method: 'POST', credentials: 'same-origin', headers: { 'X-Rannov': '1', 'Content-Type': 'application/octet-stream' }, body: blob });
      const d = await r.json().catch(() => ({}));
      if (r.status === 401) { location.href = '/login'; return; }
      if (!r.ok) throw new Error(d.erro || ('HTTP ' + r.status));
      avisa(d.texto ? '✓ Digitado: “' + d.texto + '”' : 'Não entendi nada. Fale mais perto do celular.', d.texto ? 'ok' : 'erro');
    } catch (e) { avisa('Falhou: ' + e.message, 'erro'); }
    micBtn.classList.remove('pensando'); micBtn.textContent = '🎤 MANDAR ÁUDIO';
  }
  micBtn.addEventListener('click', () => { if (gravador && gravador.state === 'recording') gravador.stop(); else comecar(); });

  // --- v13.9 COPIAR E COLAR celular <-> PC
  const res = $('#clip-res'), colar = $('#clip-colar');
  const clipMsg = (html) => { res.innerHTML = html; };
  const esc = (t) => t.replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
  async function mandar(corpo, tipo, nome = '') {
    clipMsg('… enviando para o PC');
    const r = await fetch('/api/transferencia?colar=' + (colar.checked ? 1 : 0) + '&nome=' + encodeURIComponent(nome), {
      method: 'POST', credentials: 'same-origin', headers: { 'X-Rannov': '1', 'Content-Type': tipo }, body: corpo });
    const d = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(d.erro || ('HTTP ' + r.status));
    const onde = d.salvo_em ? '<br>Cópia salva em ' + esc(d.salvo_em) : '';
    clipMsg('<span class="ok">✓ ' + ({ texto: 'Texto', imagem: 'Imagem', arquivo: 'Arquivo' }[d.tipo]) +
      (d.colado ? ' colado no PC.' : ' copiado no PC (é só dar Ctrl+V lá).') + '</span>' + onde);
  }
  const mandarTexto = (t) => mandar(JSON.stringify({ texto: t }), 'application/json');
  $('#clip-ler').addEventListener('click', async () => {
    try {
      if (navigator.clipboard && navigator.clipboard.read) {
        const itens = await navigator.clipboard.read();
        for (const it of itens) {
          const img = it.types.find((t) => t.startsWith('image/'));
          if (img) { await mandar(await it.getType(img), img, 'imagem-do-celular.' + img.split('/')[1]); return; }
          if (it.types.includes('text/plain')) { await mandarTexto(await (await it.getType('text/plain')).text()); return; }
        }
        clipMsg('<span class="erro">Nada copiado no celular.</span>');
      } else if (navigator.clipboard && navigator.clipboard.readText) {
        await mandarTexto(await navigator.clipboard.readText());
      } else throw new Error('sem acesso');
    } catch (e) {
      clipMsg('<span class="erro">O celular não deixou ler o que foi copiado. Segure na caixa abaixo → Colar → ENVIAR.</span>' +
        (window.isSecureContext ? '' : '<br>Para colar com 1 toque: <a href="https://' + location.hostname + ':8443/mouse">abrir seguro</a> · <a href="/certificado">confiar no RANNOV (1ª vez)</a>'));
      $('#clip-texto').focus();
    }
  });
  $('#clip-enviar').addEventListener('click', async () => {
    const t = $('#clip-texto').value;
    if (!t) { clipMsg('<span class="erro">Caixa vazia.</span>'); return; }
    try { await mandarTexto(t); $('#clip-texto').value = ''; } catch (e) { clipMsg('<span class="erro">Falhou: ' + esc(e.message) + '</span>'); }
  });
  $('#clip-texto').addEventListener('paste', async (e) => {      // colou uma imagem na caixa
    const f = [...(e.clipboardData?.files || [])][0];
    if (f) { e.preventDefault(); try { await mandar(f, f.type || 'application/octet-stream', f.name); } catch (er) { clipMsg('<span class="erro">Falhou: ' + esc(er.message) + '</span>'); } }
  });
  $('#clip-arq').addEventListener('change', async (e) => {
    for (const f of e.target.files) {
      try { await mandar(f, f.type || 'application/octet-stream', f.name); } catch (er) { clipMsg('<span class="erro">Falhou: ' + esc(er.message) + '</span>'); }
    }
    e.target.value = '';
  });
  $('#clip-pc').addEventListener('click', async () => {
    clipMsg('… lendo o PC');
    try {
      const r = await fetch('/api/transferencia', { credentials: 'same-origin' });
      const d = await r.json();
      if (!r.ok) throw new Error(d.erro || r.status);
      if (d.tipo === 'texto') {
        clipMsg('<pre>' + esc(d.texto) + '</pre><button id="clip-cp">📋 COPIAR NO CELULAR</button>');
        $('#clip-cp').onclick = async () => {
          let ok = false;
          try { await navigator.clipboard.writeText(d.texto); ok = true; } catch (e) {
            const ta = document.createElement('textarea'); ta.value = d.texto; ta.readOnly = true; ta.style.cssText = 'position:fixed;top:0;opacity:0;font-size:16px';
            document.body.append(ta); ta.select(); ta.setSelectionRange(0, d.texto.length);
            try { ok = document.execCommand('copy'); } catch (e2) { ok = false; } ta.remove();
          }
          $('#clip-cp').textContent = ok ? '✓ COPIADO' : 'Segure o texto acima para copiar';
        };
        // no iPhone só dá para copiar com um toque: o botão acima faz isso
      } else if (d.tipo === 'imagem') {
        clipMsg('<span class="ok">Imagem do PC — segure nela para salvar ou copiar.</span><img src="' + d.imagem + '" alt="imagem copiada no PC"><a href="' + d.imagem + '" download="imagem-do-pc.png">⬇ BAIXAR IMAGEM</a>');
      } else if (d.tipo === 'arquivos') {
        clipMsg('Arquivos copiados no PC:' + d.arquivos.map((a) => a.pasta ? '<span>📁 ' + esc(a.nome) + ' (pasta)</span>' :
          '<a href="/api/transferencia/arquivo?i=' + a.i + '" download>⬇ ' + esc(a.nome) + '</a>').join(''));
      } else clipMsg('<span class="erro">Nada copiado no PC.</span>');
    } catch (e) { clipMsg('<span class="erro">Falhou: ' + esc(String(e.message || e)) + '</span>'); }
  });
})();
