"""RANNOV CONTROL — servidor (v10).

Baseado no server/main.py original (funções de limites, discos e avaliação
preservadas sem alteração). Novidades da v4:
  * telemetria em segundo plano, áudio, mídia, atalhos/Steam, energia, registro
  * cabeçalho X-Rannov: 1 obrigatório em toda requisição /api/ que altera algo
  * cabeçalhos de segurança (CSP, nosniff, frame DENY) e registro em logs/acoes.log
Novidades da v5:
  * /api/abertos*: programas com janela aberta, fechar/forçar com confirmação de uso único
  * /api/jogos*: Epic, GOG, Ubisoft e jogos adicionados à mão (+ janela de escolha no PC)
  * /api/jogar*: plano de energia do Windows, prioridade, Modo jogo, FPS do Afterburner
  * /api/config/painel (editar com confirmação), /api/config/preferencias, /api/senha,
    /api/sessoes*, /api/sistema, /api/logs/limpar
Novidades da v7 (fim do arquivo):
  * /api/agenda*, /api/alarmes*: agenda com lembretes (alarme em todos os painéis + som/aviso no PC)
  * /api/ia*: Íris, assistente com Claude (Anthropic) só pelo servidor; chave fora do código
  * /api/voz*: "Ei, Íris" no microfone do PC (opcional, desligado por padrão)
  * /api/eventos: retrato para todos os painéis (alarmes, tela Jarvis, pedidos da Íris)
  * /api/casa*: casa inteligente (Tuya), desligada até ser configurada
  * /api/tela*: ver a tela do PC no celular (sob demanda, registrado)
Novidades da v8:
  * voz do PC com Piper (offline, neural) e reserva automática na voz do Windows; /api/voz/testar
  * "Ei, Íris" mais rápido (ativação no parcial, fim do pedido por silêncio) e MODO CONVERSA
Novidades da v9:
  * ESCUTA FLUIDA (voz_fluida.py): Silero VAD + Smart Turn + faster-whisper, resposta da IA em
    streaming falada frase a frase, interromper a Íris falando por cima; reserva na escuta v8.
    /api/voz agora traz "fluida" (motor, CPU/GPU, latências); /api/voz/config aceita
    motor_escuta, interromper_falando, silencio_fim_ms e dispositivo_stt.
Novidades da v10:
  * MEMÓRIA da Íris (memoria.py): uma conversa só para voz do PC, celular e chat, guardada em
    dados/memoria (no PC), com resumos diários e fatos ("lembra que…"). /api/memoria*.
  * "Não entendi" corrigido: resposta da voz não fica mais vazia por falta de tokens.
Imports só do Windows (pycaw, winreg, ctypes.windll) ficam protegidos, então o
servidor também sobe em Linux para testes.
"""
from fastapi import FastAPI, Request, Query, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse, RedirectResponse, JSONResponse, FileResponse
from fastapi.staticfiles import StaticFiles
import psutil, socket, time, os, hmac, hashlib, secrets, asyncio, urllib.parse, json, tempfile
from server.afterburner import ler_temperatura_cpu
from server import telemetria, audio, atalhos, energia
from server import confirmacao, configuracao, programas, jogos, icones, ajustes_jogo, afterburner_fps, registro, jogo_atual
from server import em_execucao, ventoinhas, openrgb
from server import agenda, alarmes, eventos, ia, voz, assistente, casa, tela, notificacao_pc
from server import memoria
from server import cuidador, api_v12           # v12
from server import diagnostico                  # v12.1: falha nativa -> logs/falha_nativa.log (liga na subida)
from server.configuracao import ler_painel
from server.registro import registrar, ler_ultimas
from server.plataforma import E_WINDOWS, SIMULAR, VERSAO
from fastapi.responses import Response
from starlette.concurrency import run_in_threadpool
import platform

PASTA_DASHBOARD = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "dashboard")
app = FastAPI(title="RANNOV CONTROL", docs_url=None, redoc_url=None, openapi_url=None)
app.mount("/assets", StaticFiles(directory=PASTA_DASHBOARD), name="assets")
START_TIME = time.time()
PASTA_PROJETO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ARQUIVO_SENHA = os.path.join(PASTA_PROJETO, "senha.hash")
ARQUIVO_ALERTAS = os.path.join(PASTA_PROJETO, "config", "alertas.json")
LIMITES_PADRAO = {
    "ram_atencao": 80, "ram_critico": 90,
    "vram_atencao": 85, "vram_critico": 95,
    "cpu_temp_atencao": 80, "cpu_temp_critico": 90,
    "gpu_temp_atencao": 80, "gpu_temp_critico": 88,
    "disco_livre_atencao": 15, "disco_livre_critico": 8,
}
NOME_COOKIE = "rannov_sessao"
from server import sessoes_salvas  # v13.3: logins valem até o PC desligar/reiniciar (não caem ao reiniciar o servidor)
SESSOES, SESSOES_INFO = sessoes_salvas.carregar()   # token -> {"criada": instante, "ip": ip}
FALHAS_LOGIN = {}            # ip -> [instantes das senhas erradas]
MAX_FALHAS, JANELA_FALHAS = 8, 300
METODOS_SEGUROS = ("GET", "HEAD", "OPTIONS")
CABECALHOS_SEGURANCA = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "same-origin",
    "Content-Security-Policy": "default-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; "
                               "script-src 'self'; connect-src 'self'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'",
}


@app.on_event("startup")
def iniciar_telemetria():
    diagnostico.instalar()                          # v12.1: antes de tudo (escuta, áudio); só no servidor, não no teste de imports
    telemetria.iniciar()
    alarmes.iniciar()
    cuidador.iniciar()                              # v12: check-ins, briefing e alertas (respeita silêncio/jogo/dormir)
    if _modo_leve_ativo():                          # v13.6: jogando: não religa a escuta ao reiniciar o servidor
        voz.aplicar()
    else:
        voz.aplicar_na_subida()                     # v13: escuta liga sozinha ao iniciar
    audio.ao_trocar_microfone.append(voz.trocar_microfone)   # v13.5: plugou headset -> a Íris escuta o novo
    try:                                            # v13.8: porta https 8443 p/ o microfone do celular (ditado)
        from server import celular
        celular.iniciar_https(app)
    except Exception:
        pass
    audio.iniciar_vigia()                           # v13.5: regras "programa -> aparelho de som" e troca automática de microfone

    def _mcp():
        try:
            from server import mcp_cliente
            falhas = mcp_cliente.sincronizar()      # só os servidores que o dono ligou (começam todos desligados)
            for nome, f in falhas.items():
                if f:
                    registrar("mcp_servidor", "", "%s não abriu: %s" % (nome, str(f)[:100]), "falhou")
        except Exception as e:
            registrar("mcp_servidor", "", e.__class__.__name__, "falhou")
    import threading
    threading.Thread(target=_mcp, daemon=True, name="rannov-mcp").start()
    try:
        m = memoria.estado()                        # v10: carrega a memória da Íris do disco
        mem = "; memória: %d mensagens, %d fatos, %d dias" % (m["n_mensagens"], m["n_fatos"], m["n_dias"])
    except Exception as e:
        mem = "; memória não carregou (%s)" % e.__class__.__name__
    registrar("servidor_iniciado", detalhe=("windows" if E_WINDOWS else ("simulado" if SIMULAR else "linux")) + mem)


def ip_de(request):
    return request.client.host if request.client else ""


def senha_correta(senha):
    try:
        with open(ARQUIVO_SENHA) as f:
            sal_hex, hash_hex = f.read().strip().split(":")
    except Exception:
        return False
    calculado = hashlib.pbkdf2_hmac("sha256", senha.encode(), bytes.fromhex(sal_hex), 200000).hex()
    return hmac.compare_digest(calculado, hash_hex)


async def _filtro(request: Request, call_next):
    caminho = request.url.path
    if caminho in ("/login", "/janela-entrar", "/entrar") or caminho.startswith(("/assets/", "/certificado")):
        return await call_next(request)
    if request.cookies.get(NOME_COOKIE) not in SESSOES:
        if caminho.startswith("/api/"):
            return JSONResponse({"erro": "nao autorizado"}, status_code=401)
        return RedirectResponse("/login", status_code=303)
    # Proteção extra contra requisições forjadas: só o painel manda este cabeçalho.
    if caminho.startswith("/api/") and request.method not in METODOS_SEGUROS and request.headers.get("x-rannov") != "1":
        return JSONResponse({"erro": "cabeçalho X-Rannov ausente"}, status_code=403)
    return await call_next(request)


@app.middleware("http")
async def exigir_login(request: Request, call_next):
    resposta = await _filtro(request, call_next)
    for chave, valor in CABECALHOS_SEGURANCA.items():
        resposta.headers.setdefault(chave, valor)
    if request.url.path.startswith("/api/") or request.url.path in ("/", "/login"):
        resposta.headers.setdefault("Cache-Control", "no-store")
    return resposta


PAGINA_LOGIN = """<!DOCTYPE html>
<html lang="pt-BR"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="theme-color" content="#080D14">
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-status-bar-style" content="black-translucent">
<meta name="apple-mobile-web-app-title" content="RANNOV">
<link rel="manifest" href="/assets/manifest.json">
<link rel="icon" href="/assets/icon.svg" type="image/svg+xml">
<link rel="apple-touch-icon" href="/assets/apple-touch-icon.png">
<title>RANNOV CONTROL — Entrar</title>
<style>
*{box-sizing:border-box}html,body{height:100%;margin:0}
body{display:grid;place-items:center;background:#080D14 radial-gradient(ellipse at 50% 0%,#0f2a3a 0%,#080D14 60%);color:#e6f3ff;
font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Arial,sans-serif;padding:env(safe-area-inset-top) env(safe-area-inset-right) env(safe-area-inset-bottom) env(safe-area-inset-left)}
form{width:min(340px,90vw);padding:28px 26px;border:1px solid #1fd1ff55;background:#0c1520ee;
clip-path:polygon(16px 0,100% 0,100% calc(100% - 16px),calc(100% - 16px) 100%,0 100%,0 16px);box-shadow:0 0 30px #1fd1ff22 inset}
.marca{display:flex;align-items:center;gap:12px;margin-bottom:22px}
.r{width:44px;height:44px;display:grid;place-items:center;font-weight:900;font-size:26px;color:#080D14;background:linear-gradient(135deg,#5ff0ff,#1fa8ff);
clip-path:polygon(10px 0,100% 0,100% calc(100% - 10px),calc(100% - 10px) 100%,0 100%,0 10px)}
.marca b{font-size:20px;letter-spacing:.14em}.marca span{color:#5ff0ff}
label{display:block;font-size:12px;letter-spacing:.16em;color:#8fb3c9;margin-bottom:8px}
input{width:100%;font-size:18px;padding:12px 14px;border:1px solid #2a4a60;background:#060b11;color:#fff;outline:none}
input:focus{border-color:#5ff0ff;box-shadow:0 0 0 2px #5ff0ff33}
button{margin-top:16px;width:100%;padding:13px;font-size:15px;font-weight:800;letter-spacing:.2em;border:0;color:#04121a;background:linear-gradient(90deg,#5ff0ff,#1fa8ff);cursor:pointer}
.erro{min-height:1.2em;margin:12px 0 0;color:#ff6b6b;font-size:14px}
.aviso{margin:0 0 16px;padding:9px 11px;border-left:3px solid #ffc94d;background:#ffc94d14;color:#ffe2a0;font-size:13px;line-height:1.35}
.aviso:empty{display:none}
</style></head>
<body><form method="post" action="/login" autocomplete="on">
<div class="marca"><div class="r">R</div><b>RANNOV <span>CONTROL</span></b></div>
<p class="aviso" role="status">{{AVISO}}</p>
<label for="senha">SENHA</label>
<input id="senha" type="password" name="senha" autocomplete="current-password" autofocus required>
<button type="submit">ENTRAR</button>
<p class="erro" role="alert">{{ERRO}}</p>
</form></body></html>"""


AVISOS_LOGIN = {   # textos fixos (nada do endereço é copiado para a página)
    "sessao": "⚠ Sua sessão terminou — o servidor do PC reiniciou ou você saiu em outro aparelho. Digite a senha para voltar.",
}


def _pagina_login(erro_txt="", aviso=""):
    return PAGINA_LOGIN.replace("{{ERRO}}", erro_txt).replace("{{AVISO}}", aviso)


@app.get("/login")
def login_pagina(motivo: str = Query("")):
    return HTMLResponse(_pagina_login("", AVISOS_LOGIN.get(motivo, "")))


@app.post("/login")
async def login_enviar(request: Request):
    ip = ip_de(request)
    agora = time.time()
    recentes = [t for t in FALHAS_LOGIN.get(ip, []) if agora - t < JANELA_FALHAS]
    FALHAS_LOGIN[ip] = recentes
    if len(recentes) >= MAX_FALHAS:
        registrar("login", ip, resultado="bloqueado_temporariamente")
        return HTMLResponse(_pagina_login("Muitas tentativas. Aguarde alguns minutos."), status_code=429)
    corpo = (await request.body()).decode(errors="replace")
    senha = urllib.parse.parse_qs(corpo).get("senha", [""])[0]
    if senha_correta(senha):
        FALHAS_LOGIN.pop(ip, None)
        token = secrets.token_urlsafe(32)
        SESSOES.add(token)
        SESSOES_INFO[token] = {"criada": agora, "ip": ip}
        registrar("login", ip)
        resposta = RedirectResponse("/", status_code=303)
        resposta.set_cookie(NOME_COOKIE, token, httponly=True, samesite="lax", max_age=30 * 24 * 3600)
        return resposta
    recentes.append(agora)
    registrar("login", ip, resultado="senha_incorreta")
    await asyncio.sleep(1)
    return HTMLResponse(_pagina_login("Senha incorreta"), status_code=401)


# v13.2 — JANELA PRÓPRIA DA ÍRIS (iris-janela/janela.py). Entra sem senha SÓ deste PC: o código fica num
# arquivo local (dados/janela.token, novo a cada subida) e o pedido tem que vir de 127.0.0.1.
ARQUIVO_TOKEN_JANELA = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "dados", "janela.token")
TOKEN_JANELA = secrets.token_urlsafe(32)
try:
    os.makedirs(os.path.dirname(ARQUIVO_TOKEN_JANELA), exist_ok=True)
    with open(ARQUIVO_TOKEN_JANELA, "w", encoding="utf-8") as _f:
        _f.write(TOKEN_JANELA)
except OSError:
    TOKEN_JANELA = ""


@app.get("/janela-entrar")
def janela_entrar(request: Request, t: str = Query("")):
    local = (request.client.host if request.client else "") in ("127.0.0.1", "::1")
    if not (TOKEN_JANELA and local and hmac.compare_digest(t, TOKEN_JANELA)):
        registrar("janela_iris", ip_de(request), resultado="recusado")
        return JSONResponse({"erro": "nao autorizado"}, status_code=403)
    token = secrets.token_urlsafe(32)
    SESSOES.add(token)
    SESSOES_INFO[token] = {"criada": time.time(), "ip": "127.0.0.1 (janela da Íris)"}
    registrar("janela_iris", "127.0.0.1")
    resposta = RedirectResponse("/assets/iris-janela.html", status_code=303)
    resposta.set_cookie(NOME_COOKIE, token, httponly=True, samesite="lax", max_age=30 * 24 * 3600)
    return resposta


# v13.7 — CONECTAR O CELULAR (server/celular.py). Convite de uso único (10 min) vira QR code no painel:
# o celular lê o QR e já entra, sem digitar senha. Só quem já está logado consegue gerar convite.
_DESTINOS_CONVITE = ("/", "/mouse")


@app.get("/entrar")
def entrar_com_convite(request: Request, c: str = Query(""), ir: str = Query("/")):
    from server import celular
    ip = ip_de(request)
    if not celular.usar_convite(c):
        registrar("convite", ip, resultado="invalido_ou_vencido")
        return HTMLResponse(_pagina_login("Este QR code venceu ou já foi usado. Gere outro no painel do PC."), status_code=403)
    token = secrets.token_urlsafe(32)
    SESSOES.add(token)
    SESSOES_INFO[token] = {"criada": time.time(), "ip": ip + " (convite)"}
    registrar("convite", ip)
    resposta = RedirectResponse(ir if ir in _DESTINOS_CONVITE else "/", status_code=303)
    resposta.set_cookie(NOME_COOKIE, token, httponly=True, samesite="lax", max_age=30 * 24 * 3600)
    return resposta


# v13.10 — CERTIFICADO DO RANNOV para o celular confiar no https (sem aviso). Público: é só a parte pública da
# autoridade (a chave fica no PC). Página com instruções + perfil do iPhone + .crt do Android.
PAGINA_CERT = """<!DOCTYPE html><html lang="pt-BR"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Confiar no RANNOV</title>
<style>body{margin:0;padding:18px;background:#080D14;color:#cfe8ff;font:16px/1.5 system-ui,sans-serif}
h1{font-size:19px;color:#7fd8ff;letter-spacing:.05em}h2{font-size:16px;color:#ffcf6b;margin:22px 0 6px}
a.b{display:block;margin:10px 0;padding:16px;border:1px solid #3fb6ff;border-radius:12px;background:#13283d;color:#fff;
text-align:center;font-weight:700;text-decoration:none}ol{padding-left:22px}li{margin:6px 0}b{color:#fff}
.n{color:#7fa3c0;font-size:13px}</style></head><body>
<h1>🔒 CONFIAR NO RANNOV (uma vez só)</h1>
<p class="n">Tira o aviso de "site não confiável" do mouse, microfone e copiar/colar. É o certificado do <b>seu próprio PC</b>; ele só vale para o RANNOV.</p>
<h2>iPhone / iPad</h2>
<a class="b" href="/certificado/rannov.mobileconfig">⬇ 1. BAIXAR O PERFIL</a>
<ol><li>Toque em <b>Permitir</b> (se abriu no Brave: abra o app <b>Arquivos</b> → Downloads → toque no arquivo).</li>
<li><b>Ajustes</b> → <b>Perfil Baixado</b> (logo no topo) → <b>Instalar</b> → código do iPhone → <b>Instalar</b>.</li>
<li><b>Ajustes → Geral → Sobre → Ajustes de Confiança de Certificados</b> → ligue <b>RANNOV CONTROL</b> → Continuar.</li></ol>
<h2>Android</h2>
<a class="b" href="/certificado/rannov-control.crt">⬇ BAIXAR O CERTIFICADO</a>
<ol><li><b>Configurações → Segurança → Mais configurações → Criptografia e credenciais → Instalar um certificado → Certificado CA</b>.</li>
<li>Escolha <b>rannov-control.crt</b> em Downloads e confirme.</li></ol>
<p class="n">Para tirar depois: iPhone em Ajustes → Geral → VPN e Gerenciamento de Dispositivos; Android em Credenciais do usuário.</p>
<a class="b" href="/mouse">🖱 VOLTAR AO MOUSE</a>
</body></html>"""


@app.get("/certificado")
def certificado_pagina(request: Request):
    registrar("certificado", ip_de(request), detalhe="pagina")
    return HTMLResponse(PAGINA_CERT, headers={"Cache-Control": "no-store"})


@app.get("/certificado/rannov.mobileconfig")
def certificado_iphone(request: Request):
    from server import celular
    registrar("certificado", ip_de(request), detalhe="perfil iphone")
    return Response(celular.perfil_iphone(), media_type="application/x-apple-aspen-config",
                    headers={"Content-Disposition": 'attachment; filename="rannov.mobileconfig"'})


@app.get("/certificado/rannov-control.crt")
def certificado_android(request: Request):
    from server import celular
    registrar("certificado", ip_de(request), detalhe="crt android")
    return Response(celular.ca_der(), media_type="application/x-x509-ca-cert",
                    headers={"Content-Disposition": 'attachment; filename="rannov-control.crt"'})


@app.get("/api/conectar")
async def api_conectar(ir: str = Query("/")):
    from server import celular
    return await run_in_threadpool(celular.pacote_conectar, ir if ir in _DESTINOS_CONVITE else "/")


@app.get("/mouse")
def pagina_mouse():
    with open(os.path.join(PASTA_DASHBOARD, "mouse.html"), encoding="utf-8") as arquivo:
        return HTMLResponse(arquivo.read(), headers={"Cache-Control": "no-store"})


@app.post("/api/ditado")
async def api_ditado(request: Request, enter: int = Query(0)):
    from server import celular
    dados = await request.body()
    if not dados or len(dados) > 15 * 1024 * 1024:
        return JSONResponse({"erro": "áudio vazio ou grande demais"}, status_code=400)
    try:
        texto = await run_in_threadpool(celular.ditado, dados, True, bool(enter))
    except Exception as e:
        return JSONResponse({"erro": "não consegui entender o áudio (%s)" % e.__class__.__name__}, status_code=500)
    registrar("ditado_celular", ip_de(request), detalhe="%d letras" % len(texto))
    return {"texto": texto}


# v13.9 — REFORÇO DO FONE (Equalizer APO) e ÁREA DE TRANSFERÊNCIA celular <-> PC (server/transferencia.py)
@app.get("/api/audio/reforco")
def api_reforco():
    from server import transferencia
    return transferencia.reforco()


@app.post("/api/audio/reforco")
async def api_reforco_definir(request: Request):
    from server import transferencia
    corpo = await request.json()
    try:
        r = transferencia.definir_reforco(corpo.get("db", 0))
    except Exception as e:
        return JSONResponse({"erro": "não consegui mudar o reforço (%s)" % e}, status_code=500)
    registrar("reforco_fone", ip_de(request), detalhe="%s dB" % r.get("db"))
    return r


@app.post("/api/transferencia")
async def api_transferencia_por(request: Request, colar: int = Query(0), nome: str = Query("")):
    from server import transferencia
    tipo = request.headers.get("content-type", "")
    dados = await request.body()
    if not dados or len(dados) > 60 * 1024 * 1024:
        return JSONResponse({"erro": "vazio ou maior que 60 MB"}, status_code=400)
    try:
        if tipo.startswith("application/json"):
            texto = json.loads(dados).get("texto", "")
            await run_in_threadpool(transferencia.copiar_texto, texto)
            res = {"tipo": "texto", "tamanho": len(texto)}
        elif tipo.startswith("image/") and "svg" not in tipo:
            c = await run_in_threadpool(transferencia.copiar_imagem, dados, nome or "imagem-do-celular.png")
            res = {"tipo": "imagem", "salvo_em": c}
        else:
            c = await run_in_threadpool(transferencia.copiar_arquivo, dados, nome or "arquivo-do-celular")
            res = {"tipo": "arquivo", "salvo_em": c}
        if colar:
            await asyncio.sleep(0.15)
            transferencia.colar_no_pc()
            res["colado"] = True
    except Exception as e:
        return JSONResponse({"erro": "não consegui copiar no PC (%s)" % e}, status_code=500)
    registrar("transferencia_celular_pc", ip_de(request), detalhe=res["tipo"])
    return res


@app.get("/api/transferencia")
async def api_transferencia_ler(request: Request):
    import base64
    from server import transferencia
    try:
        r = await run_in_threadpool(transferencia.ler)
    except Exception as e:
        return JSONResponse({"erro": str(e)}, status_code=500)
    if r["tipo"] == "imagem":
        r = {"tipo": "imagem", "imagem": "data:image/png;base64," + base64.b64encode(r.pop("png")).decode()}
    elif r["tipo"] == "arquivos":
        r = {"tipo": "arquivos", "arquivos": [{"nome": os.path.basename(a), "i": i, "pasta": os.path.isdir(a)}
                                              for i, a in enumerate(r["arquivos"])]}
    registrar("transferencia_pc_celular", ip_de(request), detalhe=r["tipo"])
    return r


@app.get("/api/transferencia/arquivo")
async def api_transferencia_arquivo(i: int = Query(0)):
    from server import transferencia
    r = await run_in_threadpool(transferencia.ler)
    if r.get("tipo") != "arquivos" or not (0 <= i < len(r["arquivos"])) or not os.path.isfile(r["arquivos"][i]):
        return JSONResponse({"erro": "arquivo não está mais copiado no PC"}, status_code=404)
    return FileResponse(r["arquivos"][i], filename=os.path.basename(r["arquivos"][i]))


@app.websocket("/ws/mouse")
async def ws_mouse(ws: WebSocket):
    from server import celular
    origem = ws.headers.get("origin", "")
    host = ws.headers.get("host", "")
    if ws.cookies.get(NOME_COOKIE) not in SESSOES or (origem and urllib.parse.urlparse(origem).netloc != host):
        await ws.close(code=4401)
        return
    await ws.accept()
    ip = ws.client.host if ws.client else ""
    registrar("mouse_celular", ip, detalhe="conectou")
    try:
        while True:
            msg = await ws.receive_json()
            if isinstance(msg, dict):
                try:
                    celular.comando(msg)
                except Exception:
                    pass
    except (WebSocketDisconnect, Exception):
        pass
    registrar("mouse_celular", ip, detalhe="saiu")


@app.get("/sair")
def sair(request: Request):
    SESSOES.discard(request.cookies.get(NOME_COOKIE))
    SESSOES_INFO.pop(request.cookies.get(NOME_COOKIE), None)
    registrar("sair", ip_de(request))
    resposta = RedirectResponse("/login", status_code=303)
    resposta.delete_cookie(NOME_COOKIE)
    return resposta


# =====================================================================
# Funções originais do main.py (limites, discos, avaliação) preservadas.
# A rede agora é medida em segundo plano (server/telemetria.py), com o
# mesmo formato de resposta de antes.
# =====================================================================
def ler_limites_alerta():
    try:
        with open(ARQUIVO_ALERTAS, encoding="utf-8") as arquivo:
            limites = json.load(arquivo)
        valido, _ = validar_limites_alerta(limites)
        if valido:
            return limites
    except Exception:
        pass
    return LIMITES_PADRAO.copy()


def validar_limites_alerta(limites):
    if not isinstance(limites, dict) or set(limites) != set(LIMITES_PADRAO):
        return False, "Formato de limites inválido"
    try:
        valores = {chave: float(valor) for chave, valor in limites.items()}
    except (TypeError, ValueError):
        return False, "Todos os limites precisam ser numéricos"
    if any(valor < 0 or valor > 110 for valor in valores.values()):
        return False, "Os limites devem ficar entre 0 e 110"
    pares_crescentes = (("ram_atencao", "ram_critico"), ("vram_atencao", "vram_critico"), ("cpu_temp_atencao", "cpu_temp_critico"), ("gpu_temp_atencao", "gpu_temp_critico"))
    if any(valores[atencao] >= valores[critico] for atencao, critico in pares_crescentes):
        return False, "O limite crítico deve ser maior que o de atenção"
    if valores["disco_livre_atencao"] <= valores["disco_livre_critico"]:
        return False, "O limite crítico de disco deve ser menor que o de atenção"
    return True, None


def salvar_limites_alerta(limites):
    os.makedirs(os.path.dirname(ARQUIVO_ALERTAS), exist_ok=True)
    descritor, temporario = tempfile.mkstemp(dir=os.path.dirname(ARQUIVO_ALERTAS), prefix="alertas-", suffix=".tmp")
    try:
        with os.fdopen(descritor, "w", encoding="utf-8") as arquivo:
            json.dump(limites, arquivo, ensure_ascii=False, indent=2)
        os.replace(temporario, ARQUIVO_ALERTAS)
    except Exception:
        if os.path.exists(temporario):
            os.remove(temporario)
        raise


def ler_discos():
    discos, vistos = [], set()
    for particao in psutil.disk_partitions(all=False):
        ponto = particao.mountpoint
        if not ponto or ponto in vistos:
            continue
        try:
            uso = psutil.disk_usage(ponto)
        except (PermissionError, OSError):
            continue
        vistos.add(ponto)
        discos.append({
            "unidade": ponto,
            "percentual_usado": uso.percent,
            "livre_percentual": round(100 - uso.percent, 1),
            "livre_gb": round(uso.free / 1024**3, 2),
            "total_gb": round(uso.total / 1024**3, 2),
        })
    return discos


def ler_rede():
    return telemetria.ler_rede()


def avaliar(valor, atencao, critico, inverter=False):
    if valor is None:
        return "indisponivel"
    if inverter:
        return "critico" if valor <= critico else "atencao" if valor <= atencao else "normal"
    return "critico" if valor >= critico else "atencao" if valor >= atencao else "normal"


def montar_alertas(memoria, gpu, temperatura_cpu, discos, limites):
    itens = []
    verificacoes = [
        ("ram", memoria.percent, limites["ram_atencao"], limites["ram_critico"], "RAM"),
        ("cpu_temperatura", temperatura_cpu, limites["cpu_temp_atencao"], limites["cpu_temp_critico"], "Temperatura da CPU"),
        ("gpu_temperatura", gpu["temperatura"], limites["gpu_temp_atencao"], limites["gpu_temp_critico"], "Temperatura da GPU"),
    ]
    if gpu["memoria_usada"] is not None and gpu["memoria_total"]:
        verificacoes.append(("vram", gpu["memoria_usada"] / gpu["memoria_total"] * 100, limites["vram_atencao"], limites["vram_critico"], "VRAM"))
    for codigo, valor, atencao, critico, nome in verificacoes:
        nivel = avaliar(valor, atencao, critico)
        if nivel != "normal":
            itens.append({"codigo": codigo, "nivel": nivel, "titulo": nome, "valor": round(valor, 1) if valor is not None else None})
    for disco in discos:
        nivel = avaliar(disco["livre_percentual"], limites["disco_livre_atencao"], limites["disco_livre_critico"], inverter=True)
        if nivel != "normal":
            itens.append({"codigo": f"disco_{disco['unidade']}", "nivel": nivel, "titulo": f"Espaço livre em {disco['unidade']}", "valor": disco["livre_percentual"]})
    return itens


async def ler_json(request):
    try:
        dados = await request.json()
    except Exception:
        return None
    return dados if isinstance(dados, dict) else None


def erro(mensagem, status):
    return JSONResponse({"erro": mensagem}, status_code=status)


def inteiro_0_100(valor):
    if isinstance(valor, bool) or not isinstance(valor, (int, float)) or valor != valor:
        return None
    if not 0 <= valor <= 100:
        return None
    return int(round(valor))


# ---------------------------------------------------------------- config
@app.get("/api/config/alertas")
def obter_config_alertas():
    return {"limites": ler_limites_alerta()}


@app.put("/api/config/alertas")
async def atualizar_config_alertas(request: Request):
    try:
        limites = await request.json()
    except Exception:
        return JSONResponse({"erro": "JSON inválido"}, status_code=400)
    valido, motivo = validar_limites_alerta(limites)
    if not valido:
        return JSONResponse({"erro": motivo}, status_code=400)
    salvar_limites_alerta(limites)
    registrar("limites_salvos", ip_de(request))
    return {"limites": limites}


@app.get("/api/config/painel")
def obter_config_painel():
    return {"painel": ler_painel(), "editar_em": "Configurações > Painel (ou config/painel.json no PC)"}


# ---------------------------------------------------------------- páginas
@app.get("/")
def home():
    with open(os.path.join(PASTA_DASHBOARD, "index.html"), encoding="utf-8") as arquivo:
        return HTMLResponse(arquivo.read())


# ---------------------------------------------------------------- status
@app.get("/api/status")
def status():
    gpu = telemetria.ler_gpu()
    cpu = telemetria.ler_cpu()
    memoria = psutil.virtual_memory()
    temp_cpu = ler_temperatura_cpu()
    limites = ler_limites_alerta()
    discos = ler_discos()
    rede = ler_rede()
    alertas = montar_alertas(memoria, gpu, temp_cpu, discos, limites)
    return {
        "cpu": cpu["cpu"],
        "cpu_temperatura": f"{temp_cpu} °C" if temp_cpu is not None else "Indisponível",
        "cpu_temperatura_valor": temp_cpu,
        "cpu_freq_mhz": cpu["cpu_freq_mhz"],
        "cpu_freq_max_mhz": cpu["cpu_freq_max_mhz"],
        "cpu_nucleos_logicos": cpu["cpu_nucleos_logicos"],
        "cpu_nucleos_fisicos": cpu["cpu_nucleos_fisicos"],
        "cpu_por_nucleo": cpu["cpu_por_nucleo"],
        "ram": memoria.percent,
        "ram_usada_gb": round(memoria.used / 1024**3, 2),
        "ram_total_gb": round(memoria.total / 1024**3, 2),
        "gpu": gpu, "discos": discos, "rede": rede, "alertas": alertas, "limites": limites,
        "ping": telemetria.ler_ping(),
        "fps": afterburner_fps.ler_fps(),
        "uptime_segundos": int(time.time() - START_TIME),
        "computador": socket.gethostname()
    }


@app.get("/api/processos")
def processos(ordem: str = Query("cpu"), limite: int = Query(10, ge=1, le=50)):
    if ordem not in ("cpu", "memoria"):
        return erro("ordem deve ser cpu ou memoria", 400)
    return telemetria.ler_processos(ordem, limite)


# ---------------------------------------------------------------- áudio
@app.get("/api/audio")
def obter_audio():
    try:
        dados = audio.estado()
    except audio.AudioIndisponivel as e:
        dados = {"disponivel": False, "motivo": str(e), "dispositivo": None, "volume": None, "mudo": None, "sessoes": []}
    except Exception as e:
        dados = {"disponivel": False, "motivo": "Falha ao ler o áudio: %s" % e.__class__.__name__, "dispositivo": None, "volume": None, "mudo": None, "sessoes": []}
    dados["midia_disponivel"] = E_WINDOWS or SIMULAR   # teclas de mídia não dependem do pycaw
    # v13.5: em qual aparelho cada programa toca (None = segue a saída padrão) e as regras salvas
    dados["regras_saida"] = audio.regras_por_app()
    dados["regras_entrada"] = audio.regras_por_app(1)
    dados["por_app_disponivel"] = False
    if dados.get("disponivel"):
        try:
            saida, exes = audio.saida_das_sessoes()
            entrada, _ = audio.saida_das_sessoes(1)
            for s in dados["sessoes"]:
                s["exe"] = exes.get(s["pid"])
                s["saida_app"] = saida.get(s["pid"])
                s["entrada_app"] = entrada.get(s["pid"])
            dados["por_app_disponivel"] = True
        except Exception as e:
            dados["por_app_motivo"] = str(e)[:160] or e.__class__.__name__
    return dados


def _chamar_audio(funcao, *args):
    try:
        funcao(*args)
    except audio.AudioIndisponivel as e:
        return erro(str(e), 503)
    except KeyError:
        return erro("Aplicativo não está mais tocando som", 404)
    except Exception as e:
        return erro("Falha no áudio: %s" % e.__class__.__name__, 500)
    return None


@app.post("/api/audio/volume")
async def audio_volume(request: Request):
    dados = await ler_json(request)
    valor = inteiro_0_100(dados.get("volume")) if dados else None
    if valor is None:
        return erro("volume deve ser um número de 0 a 100", 400)
    falha = await asyncio.get_running_loop().run_in_executor(None, _chamar_audio, audio.definir_volume, valor)
    return falha or {"ok": True, "volume": valor}


@app.post("/api/audio/mudo")
async def audio_mudo(request: Request):
    dados = await ler_json(request)
    if not dados or not isinstance(dados.get("mudo"), bool):
        return erro("mudo deve ser true ou false", 400)
    falha = await asyncio.get_running_loop().run_in_executor(None, _chamar_audio, audio.definir_mudo, dados["mudo"])
    if not falha:
        registrar("audio_mudo", ip_de(request), "geral=%s" % dados["mudo"])
    return falha or {"ok": True, "mudo": dados["mudo"]}


@app.post("/api/audio/sessoes/{pid}/volume")
async def sessao_volume(pid: int, request: Request):
    dados = await ler_json(request)
    valor = inteiro_0_100(dados.get("volume")) if dados else None
    if valor is None or pid < 0:
        return erro("volume deve ser um número de 0 a 100", 400)
    falha = await asyncio.get_running_loop().run_in_executor(None, _chamar_audio, audio.sessao_volume, pid, valor)
    return falha or {"ok": True, "pid": pid, "volume": valor}


@app.post("/api/audio/sessoes/{pid}/mudo")
async def sessao_mudo(pid: int, request: Request):
    dados = await ler_json(request)
    if not dados or not isinstance(dados.get("mudo"), bool) or pid < 0:
        return erro("mudo deve ser true ou false", 400)
    falha = await asyncio.get_running_loop().run_in_executor(None, _chamar_audio, audio.sessao_mudo, pid, dados["mudo"])
    if not falha:
        registrar("audio_mudo", ip_de(request), "pid=%d %s" % (pid, dados["mudo"]))
    return falha or {"ok": True, "pid": pid, "mudo": dados["mudo"]}


@app.get("/api/audio/saidas")
async def audio_saidas(forcar: int = Query(0, ge=0, le=1)):
    try:
        return await run_in_threadpool(audio.saidas, bool(forcar))
    except audio.AudioIndisponivel as e:
        return {"disponivel": False, "motivo": str(e), "saidas": [], "padrao": None}
    except Exception as e:
        return {"disponivel": False, "motivo": "Falha ao listar as saídas: %s" % e.__class__.__name__, "saidas": [], "padrao": None}


@app.post("/api/audio/saida-padrao")
async def audio_saida_padrao(request: Request):
    """Troca a saída de som padrão (não destrutivo: sem nonce; exige sessão + X-Rannov)."""
    dados = await ler_json(request) or {}
    did = dados.get("id")
    if not isinstance(did, str) or not did or len(did) > 300:
        return erro("id da saída inválido", 400)
    try:
        nome, via = await run_in_threadpool(audio.definir_saida, did)
    except KeyError:
        registrar("saida_audio", ip_de(request), did[:80], "recusado: não está entre as saídas ativas")
        return erro("Essa saída não está ativa no PC (atualize a lista)", 404)
    except audio.AudioIndisponivel as e:
        registrar("saida_audio", ip_de(request), did[:80], "falhou: " + str(e)[:120])
        return erro(str(e), 503)
    except Exception as e:
        registrar("saida_audio", ip_de(request), did[:80], "falhou: " + e.__class__.__name__)
        return erro("O Windows recusou a troca (%s)" % e.__class__.__name__, 500)
    registrar("saida_audio", ip_de(request), "%s (via %s)" % (nome, via))
    return {"ok": True, "nome": nome, "via": via}


@app.put("/api/audio/app-saida")
async def audio_app_saida(request: Request):
    """v13.5: "o Chrome toca no home theater". id vazio/null = o programa volta a seguir a saída padrão."""
    return await _audio_por_app(request, 0)


async def _audio_por_app(request, fluxo):
    dados = await ler_json(request) or {}
    exe = audio.validar_exe(dados.get("exe"))
    did = dados.get("id") or None
    if exe is None:
        return erro("programa inválido", 400)
    if did is not None and (not isinstance(did, str) or len(did) > 300):
        return erro("id da saída inválido", 400)
    try:
        nome, n = await run_in_threadpool(audio.definir_saida_app, exe, did, fluxo)
    except KeyError:
        return erro(("Essa saída não está ativa no PC (ligue o aparelho e atualize)" if fluxo == 0 else
                     "Esse microfone não está ativo no PC (atualize a lista)"), 404)
    except audio.AudioIndisponivel as e:
        registrar("audio_por_app", ip_de(request), exe, "falhou: " + str(e)[:120])
        return erro(str(e), 503)
    except ValueError as e:
        return erro(str(e), 400)
    except Exception as e:
        registrar("audio_por_app", ip_de(request), exe, "falhou: " + e.__class__.__name__)
        return erro("O Windows recusou (%s)" % e.__class__.__name__, 500)
    registrar("audio_por_app", ip_de(request), "%s %s -> %s (%d processo(s) agora)" % (
        exe, "toca em" if fluxo == 0 else "escuta", nome or ("saída padrão" if fluxo == 0 else "microfone padrão"), n))
    return {"ok": True, "exe": exe, "nome": nome, "aplicado_agora": n}


# ---------------------------------------------------------------- v13.5: TELAS (o que passa em cada tela, som e microfone)
@app.get("/api/telas")
async def telas_estado():
    """Tudo de uma vez para os cartões da aba TELAS: telas, programas com janela (em qual tela cada um
    está) e os aparelhos de som/microfone com as regras por programa."""
    if not programas.suportado():
        return {"suportado": False, "monitores": [], "programas": []}

    def montar():
        ms = tela.monitores_com_nome()
        progs = []
        for p in programas.abertos():
            if p.get("protegido"):
                continue
            exe = audio.validar_exe(p.get("executavel") or "")
            progs.append({"pid": p["pid"], "criado": p["criado"], "nome": p["nome"], "exe": exe, "monitor": p.get("monitor"),
                          "frente": p.get("frente"), "hwnd": p.get("hwnd"), "titulo": (p.get("titulos") or [""])[0]})
        r = {"suportado": True, "monitores": [{k: m[k] for k in ("numero", "rotulo", "principal", "largura", "altura")} for m in ms],
             "programas": progs, "regras_saida": audio.regras_por_app(), "regras_entrada": audio.regras_por_app(1)}
        try:
            r["saidas"] = [{"id": x["id"], "nome": x.get("apelido") or x["nome"]} for x in audio.saidas()["saidas"] if x.get("estado", "ativo") == "ativo"]
            r["entradas"] = [{"id": x["id"], "nome": x.get("apelido") or x["nome"]} for x in audio.entradas()["entradas"] if x.get("estado", "ativo") == "ativo"]
            sai, _ = audio.saida_das_sessoes()
            ent, exes = audio.saida_das_sessoes(1)
            tocando = {}
            for pid, e in exes.items():
                if e:
                    tocando.setdefault(e, {"saida": sai.get(pid), "entrada": ent.get(pid)})
            for p in progs:
                t = tocando.get(p["exe"])
                p["com_som"] = t is not None
                p["saida"] = r["regras_saida"].get(p["exe"]) or (t or {}).get("saida")
                p["entrada"] = r["regras_entrada"].get(p["exe"]) or (t or {}).get("entrada")
            r["audio_disponivel"] = True
        except Exception as e:
            r.update(saidas=[], entradas=[], audio_disponivel=False, audio_motivo=str(e)[:160] or e.__class__.__name__)
        return r
    return await run_in_threadpool(montar)


@app.post("/api/telas/mover")
async def telas_mover(request: Request):
    """Leva o programa para a tela escolhida, ocupando a tela, sem ativar a janela (não rouba o foco)."""
    dados = await ler_json(request) or {}
    pid, criado, numero, hwnd = dados.get("pid"), _numero(dados.get("criado")), dados.get("tela"), dados.get("hwnd")
    try:
        r = await run_in_threadpool(programas.mover_para_tela, pid, criado, numero, hwnd)
    except programas.ErroProg as e:
        registrar("mover_janela", ip_de(request), "pid=%s tela=%s" % (pid, numero), "falhou: %s" % e.mensagem)
        return erro(e.mensagem, e.status)
    except Exception as e:
        registrar("mover_janela", ip_de(request), "pid=%s tela=%s" % (pid, numero), "falhou: " + e.__class__.__name__)
        return erro("Falha ao mover a janela: %s" % e.__class__.__name__, 500)
    registrar("mover_janela", ip_de(request), "%s -> tela %d" % (r["nome"], numero))
    return r


@app.get("/api/audio/entradas")
async def audio_entradas(forcar: int = Query(0, ge=0, le=1)):
    try:
        d = await run_in_threadpool(audio.entradas, bool(forcar))
    except audio.AudioIndisponivel as e:
        return {"disponivel": False, "motivo": str(e), "entradas": [], "padrao": None}
    except Exception as e:
        return {"disponivel": False, "motivo": "Falha ao listar os microfones: %s" % e.__class__.__name__, "entradas": [], "padrao": None}
    est = voz.estado()
    d["iris_microfone"] = est.get("microfone")
    d["iris_segue_padrao"] = voz.ler_cfg().get("microfone") is None
    return d


# ---------------------------------------------------------------- v13.6: MODO LEVE (jogar sem a IA pesando)
@app.get("/api/modo-leve")
def modo_leve_ver():
    from server import modo_leve
    return modo_leve.estado()


@app.post("/api/modo-leve")
async def modo_leve_trocar(request: Request):
    from server import modo_leve
    dados = await ler_json(request) or {}
    if not isinstance(dados.get("ligar"), bool):
        return erro("ligar deve ser true ou false", 400)
    f = modo_leve.ligar if dados["ligar"] else modo_leve.desligar
    return await run_in_threadpool(f, ip_de(request))


@app.post("/api/audio/comunicacao")
async def audio_comunicacao(request: Request):
    """v13.5: aparelho das LIGAÇÕES (WhatsApp, Discord…): {"tipo": "saida"|"microfone", "id": ...}."""
    dados = await ler_json(request) or {}
    tipo, did = dados.get("tipo"), dados.get("id")
    try:
        nome = await run_in_threadpool(audio.definir_comunicacao, tipo, did)
    except KeyError:
        return erro("Esse aparelho não está conectado (atualize a lista)", 404)
    except audio.AudioIndisponivel as e:
        return erro(str(e), 503)
    except Exception as e:
        registrar("ligacoes_audio", ip_de(request), str(did)[:80], "falhou: " + e.__class__.__name__)
        return erro("O Windows recusou a troca (%s)" % e.__class__.__name__, 500)
    registrar("ligacoes_audio", ip_de(request), "%s das ligações: %s" % ("som" if tipo == "saida" else "microfone", nome))
    return {"ok": True, "nome": nome}


@app.get("/api/audio/mapa")
async def audio_mapa():
    """v13.5: quem está conectado no quê (saídas e microfones, situação, quem usa) e as últimas trocas."""
    est = voz.estado()
    iris = {"nome": est.get("microfone"), "segue_padrao": voz.ler_cfg().get("microfone") is None} if est.get("estado") not in ("desligada", None) else None
    try:
        return await run_in_threadpool(audio.mapa, iris)
    except Exception as e:
        return {"disponivel": False, "motivo": "Falha ao ler os aparelhos: %s" % e.__class__.__name__, "aparelhos": [], "trocas": []}


@app.post("/api/audio/entrada-padrao")
async def audio_entrada_padrao(request: Request):
    """v13.5: troca o microfone padrão do Windows; a escuta da Íris reabre já no novo."""
    dados = await ler_json(request) or {}
    did = dados.get("id")
    if not isinstance(did, str) or not did or len(did) > 300:
        return erro("id do microfone inválido", 400)
    try:
        nome = await run_in_threadpool(audio.definir_entrada, did)
    except KeyError:
        return erro("Esse microfone não está ativo no PC (atualize a lista)", 404)
    except audio.AudioIndisponivel as e:
        registrar("microfone_audio", ip_de(request), did[:80], "falhou: " + str(e)[:120])
        return erro(str(e), 503)
    except Exception as e:
        registrar("microfone_audio", ip_de(request), did[:80], "falhou: " + e.__class__.__name__)
        return erro("O Windows recusou a troca (%s)" % e.__class__.__name__, 500)
    iris = await run_in_threadpool(voz.trocar_microfone)
    registrar("microfone_audio", ip_de(request), "%s (Íris: %s)" % (nome, iris))
    return {"ok": True, "nome": nome, "iris": iris}


@app.put("/api/audio/saidas/apelido")
async def audio_apelido(request: Request):
    dados = await ler_json(request) or {}
    did = dados.get("id")
    apelido = audio.validar_apelido(dados.get("apelido"))
    if not isinstance(did, str) or not did or len(did) > 300:
        return erro("id da saída inválido", 400)
    if apelido is None:
        return erro("Apelido inválido (até %d caracteres, sem < >)" % audio.MAX_APELIDO, 400)
    try:
        nome = await run_in_threadpool(audio.definir_apelido, did, apelido)
    except KeyError:
        return erro("Essa saída não está ativa no PC", 404)
    except audio.AudioIndisponivel as e:
        return erro(str(e), 503)
    registrar("apelido_audio", ip_de(request), "%s -> %s" % (nome, apelido or "(sem apelido)"))
    return {"ok": True, "apelido": apelido or None}


@app.post("/api/midia")
async def midia(request: Request):
    dados = await ler_json(request)
    acao = dados.get("acao") if dados else None
    if acao not in audio.TECLAS_MIDIA:
        return erro("acao deve ser play_pause, proxima, anterior ou parar", 400)
    try:
        audio.tecla_midia(acao)
    except audio.AudioIndisponivel as e:
        return erro(str(e), 503)
    registrar("midia", ip_de(request), acao)
    return {"ok": True, "acao": acao}


# ---------------------------------------------------------------- atalhos
@app.get("/api/atalhos")
def listar_atalhos():
    dados = atalhos.publico()
    dados["abrir_suportado"] = E_WINDOWS or SIMULAR
    dados["historico"] = em_execucao.historico()       # v6: último jogo aberto primeiro
    return dados


@app.get("/api/jogos/rodando")
def jogos_rodando():
    """v6: ids de jogos/atalhos com processo rodando agora (bolinha verde 'aberto')."""
    if not (E_WINDOWS or SIMULAR):
        return {"suportado": False, "ids": []}
    return {"suportado": True, "ids": sorted(em_execucao.mapa_rodando().keys())}


@app.post("/api/atalhos/{aid}/abrir")
async def abrir_atalho(aid: str, request: Request):
    dados = await ler_json(request)          # corpo opcional: {"novamente": true}
    novamente = bool(dados and dados.get("novamente") is True)
    if E_WINDOWS or SIMULAR:
        if novamente:
            em_execucao.esquecer(aid)
        ja = await run_in_threadpool(em_execucao.verificar, aid)
        if ja and "pids" in ja:
            try:
                r = await run_in_threadpool(programas.focar_pids, ja["pids"])
            except programas.ErroProg as e:
                r = {"ok": False, "como": e.mensagem, "nome": None}
            except Exception as e:
                r = {"ok": False, "como": e.__class__.__name__, "nome": None}
            registrar("abrir", ip_de(request), "%s já aberto; trazer para frente: %s" % (aid, "ok" if r.get("ok") else r.get("como")))
            return {"ok": True, "id": aid, "ja_aberto": True, "trazido": bool(r.get("ok")),
                    "nome": r.get("nome"), "minimizou": bool(r.get("minimizou"))}
        if ja and "abrindo" in ja:
            registrar("abrir", ip_de(request), "%s ignorado: aberto há menos de 60 s" % aid)
            return {"ok": True, "id": aid, "ja_aberto": True, "abrindo": True, "segundos": ja["abrindo"], "trazido": False}
    return await run_in_threadpool(_abrir_atalho, aid, request)


def _abrir_atalho(aid, request):
    try:
        nome = atalhos.abrir(aid)
    except KeyError:
        return erro("Atalho desconhecido", 404)
    except atalhos.AtalhoInvalido as e:
        registrar("abrir", ip_de(request), aid, "falhou")
        return erro(str(e), 501 if not (E_WINDOWS or SIMULAR) else 422)
    except OSError as e:
        registrar("abrir", ip_de(request), aid, "falhou")
        return erro("Não foi possível abrir: %s" % (e.strerror or e.__class__.__name__), 500)
    registrar("abrir", ip_de(request), "%s (%s)" % (aid, nome))
    em_execucao.marcar_aberto(aid)
    return {"ok": True, "id": aid, "nome": nome, "ja_aberto": False}


@app.get("/api/atalhos/steam/{appid}/capa")
def capa_steam(appid: int):
    caminho = atalhos.caminho_capa(appid) if 0 < appid < 10**10 else None
    if not caminho:
        return erro("Capa não encontrada", 404)
    return FileResponse(caminho, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=86400"})


# ---------------------------------------------------------------- energia
def _sessao(request):
    return request.cookies.get(NOME_COOKIE) or ""


@app.get("/api/energia/estado")
def energia_estado():
    return energia.estado()


@app.post("/api/energia/nonce")
async def energia_nonce(request: Request):
    dados = await ler_json(request)
    try:
        return energia.gerar_nonce(dados.get("acao") if dados else None, _sessao(request))
    except energia.ErroEnergia as e:
        return erro(e.mensagem, e.status)


@app.post("/api/energia/executar")
async def energia_executar(request: Request):
    dados = await ler_json(request) or {}
    acao, ip = dados.get("acao"), ip_de(request)
    if acao not in energia.ACOES:
        return erro("Ação desconhecida", 400)
    try:
        resultado = energia.executar_acao(acao, dados.get("nonce"), _sessao(request),
                                          ao_executar=lambda a: registrar("energia_executada", ip, a))
    except energia.ErroEnergia as e:
        registrar("energia_recusada", ip, "%s: %s" % (acao, e.mensagem), "recusado")
        return erro(e.mensagem, e.status)
    if energia.ACOES[acao]["atraso"]:
        registrar("energia_agendada", ip, acao)
    return resultado


@app.post("/api/energia/cancelar")
def energia_cancelar(request: Request):
    try:
        acao = energia.cancelar()
    except energia.ErroEnergia as e:
        return erro(e.mensagem, e.status)
    registrar("energia_cancelada", ip_de(request), acao)
    return energia.estado()


# ---------------------------------------------------------------- registro
@app.get("/api/logs")
def logs(limite: int = Query(50, ge=1, le=500)):
    return {"itens": ler_ultimas(limite)}


# =====================================================================
# v5
# =====================================================================
def _png(dados):
    if not dados:
        return erro("Ícone indisponível", 404)
    return Response(dados, media_type="image/png", headers={"Cache-Control": "private, max-age=86400"})


def _numero(v):
    return None if isinstance(v, bool) or not isinstance(v, (int, float)) else v


# ---------------------------------------------------------------- programas abertos (item 1)
def _exigir_fechar():
    if not ler_painel()["fechar_programas_habilitado"]:
        return erro("Fechar programas está desativado em Configurações > Painel", 403)
    if not programas.suportado():
        return erro("Fechar programas só funciona no Windows", 501)
    return None


@app.get("/api/abertos")
def listar_abertos():
    habilitado = ler_painel()["fechar_programas_habilitado"]
    if not programas.suportado():
        return {"suportado": False, "habilitado": habilitado, "itens": []}
    return {"suportado": True, "habilitado": habilitado, "itens": programas.abertos()}


@app.get("/api/abertos/segundo-plano")
def listar_segundo_plano(limite: int = Query(12, ge=1, le=50)):
    habilitado = ler_painel()["fechar_programas_habilitado"]
    if not programas.suportado():
        return {"suportado": False, "habilitado": habilitado, "itens": []}
    return {"suportado": True, "habilitado": habilitado, "itens": programas.segundo_plano(limite)}


@app.get("/api/abertos/{pid}/icone")
def icone_aberto(pid: int, criado: float = Query(...)):
    try:
        proc = psutil.Process(pid)
        if abs(proc.create_time() - criado) > 0.01:
            return erro("Processo mudou", 404)
        caminho = proc.exe()
    except (psutil.Error, OSError):
        return erro("Ícone indisponível", 404)
    return _png(icones.png(caminho))


@app.post("/api/abertos/mostrar")
async def abertos_mostrar(request: Request):
    """v6: traz a janela do programa para a frente no PC. Não é destrutivo (sem nonce),
    mas exige login + X-Rannov (middleware), valida pid+criado contra a lista real e registra."""
    dados = await ler_json(request)
    if not dados:
        return erro("JSON inválido", 400)
    if not programas.suportado():
        return erro("Mostrar janelas só funciona no Windows", 501)
    pid, criado, hwnd = dados.get("pid"), _numero(dados.get("criado")), dados.get("hwnd")
    try:
        r = await run_in_threadpool(programas.focar, pid, criado, hwnd)
    except programas.ErroProg as e:
        registrar("mostrar_janela", ip_de(request), "pid=%s" % pid, "falhou: %s" % e.mensagem)
        return erro(e.mensagem, e.status)
    except Exception as e:
        registrar("mostrar_janela", ip_de(request), "pid=%s" % pid, "falhou")
        return erro("Falha ao mostrar a janela: %s" % e.__class__.__name__, 500)
    registrar("mostrar_janela", ip_de(request), "%s (pid=%s)" % (r.get("nome"), pid), "ok" if r["ok"] else "bloqueado")
    if not r["ok"]:
        return erro("O Windows não deixou trocar de janela agora. Tente de novo ou use Alt+Tab no PC.", 409)
    return {"ok": True, "nome": r.get("nome"), "minimizou": r.get("minimizou")}


def _escopo_fechar(acao, pid, criado):
    return "fechar:%s:%d:%.3f" % (acao, pid, criado)


@app.post("/api/abertos/nonce")
async def abertos_nonce(request: Request):
    falha = _exigir_fechar()
    if falha:
        return falha
    dados = await ler_json(request) or {}
    acao, pid, criado = dados.get("acao"), dados.get("pid"), _numero(dados.get("criado"))
    if acao not in ("fechar", "forcar"):
        return erro("Ação deve ser fechar ou forcar", 400)
    try:
        programas.alvo(pid, criado)
    except programas.ErroProg as e:
        registrar("programa_recusado", ip_de(request), "%s pid=%s: %s" % (acao, pid, e.mensagem), "recusado")
        return erro(e.mensagem, e.status)
    return confirmacao.gerar(_escopo_fechar(acao, pid, criado), _sessao(request))


@app.post("/api/abertos/fechar")
async def abertos_fechar(request: Request):
    falha = _exigir_fechar()
    if falha:
        return falha
    dados = await ler_json(request) or {}
    acao, pid, criado, ip = dados.get("acao"), dados.get("pid"), _numero(dados.get("criado")), ip_de(request)
    if acao not in ("fechar", "forcar") or isinstance(pid, bool) or not isinstance(pid, int) or criado is None:
        return erro("Pedido inválido", 400)
    motivo = confirmacao.consumir(dados.get("nonce"), _escopo_fechar(acao, pid, criado), _sessao(request))
    if motivo:
        registrar("programa_recusado", ip, "%s pid=%d: %s" % (acao, pid, motivo), "recusado")
        return erro(motivo, 403)
    try:
        nome, como = await run_in_threadpool(programas.fechar, pid, criado, acao == "forcar")
    except programas.ErroProg as e:
        registrar("programa_recusado", ip, "%s pid=%d: %s" % (acao, pid, e.mensagem), "recusado")
        return erro(e.mensagem, e.status)
    except psutil.AccessDenied:
        registrar("programa_falhou", ip, "%s pid=%d" % (acao, pid), "acesso_negado")
        return erro("O Windows negou acesso (talvez precise de administrador)", 403)
    except psutil.NoSuchProcess:
        como, nome = "janela", "processo"
    except psutil.TimeoutExpired:
        registrar("programa_falhou", ip, "%s pid=%d" % (acao, pid), "nao_fechou")
        return erro("O programa não fechou a tempo", 504)
    registrar("programa_fechado", ip, "%s (pid %d) via %s" % (nome, pid, acao), como)
    textos = {"janela": "fechou normalmente", "encerrado": "não respondeu e foi encerrado", "forcado": "foi encerrado à força"}
    return {"ok": True, "nome": nome, "como": como, "mensagem": "%s %s" % (nome, textos[como])}


# ---------------------------------------------------------------- jogos (item 4)
@app.get("/api/jogos/{jid}/icone")
def icone_jogo(jid: str):
    if len(jid) > 48:
        return erro("Ícone indisponível", 404)
    return _png(icones.png(jogos.caminho_icone(jid)))


@app.post("/api/jogos/manuais")
async def jogo_adicionar(request: Request):
    dados = await ler_json(request) or {}
    try:
        jogo = jogos.adicionar_manual(dados.get("caminho"), dados.get("nome"))
    except jogos.JogoInvalido as e:
        return erro(str(e), 400)
    registrar("jogo_adicionado", ip_de(request), "%s (%s) %s" % (jogo["nome"], jogo["id"], jogo["arquivo"]))
    return {"ok": True, "jogo": jogo}


@app.put("/api/jogos/manuais/{jid}")
async def jogo_renomear(jid: str, request: Request):
    dados = await ler_json(request) or {}
    try:
        jogo = jogos.renomear_manual(jid, dados.get("nome"))
    except KeyError:
        return erro("Jogo não encontrado", 404)
    except jogos.JogoInvalido as e:
        return erro(str(e), 400)
    registrar("jogo_renomeado", ip_de(request), "%s -> %s" % (jid, jogo["nome"]))
    return {"ok": True, "jogo": jogo}


@app.delete("/api/jogos/manuais/{jid}")
def jogo_remover(jid: str, request: Request):
    try:
        nome = jogos.remover_manual(jid)
    except KeyError:
        return erro("Jogo não encontrado", 404)
    registrar("jogo_removido", ip_de(request), "%s (%s)" % (nome, jid))
    return {"ok": True, "id": jid}


@app.get("/api/jogos/seletor")
def seletor_estado():
    return jogos.estado_seletor()


@app.post("/api/jogos/seletor")
def seletor_abrir(request: Request):
    try:
        iniciou = jogos.abrir_seletor()
    except jogos.JogoInvalido as e:
        return erro(str(e), 501)
    if not iniciou:
        return erro("A janela de escolha já está aberta no PC", 409)
    registrar("seletor_aberto", ip_de(request))
    return jogos.estado_seletor()


@app.post("/api/jogos/atualizar")
def jogos_atualizar():
    atalhos.jogos_steam(forcar=True)
    jogos.detectados(forcar=True)
    dados = atalhos.publico()
    dados["abrir_suportado"] = E_WINDOWS or SIMULAR
    dados["historico"] = em_execucao.historico()
    return dados


# ---------------------------------------------------------------- jogar (item 6)
def _alvo_jogo():
    """Processo que Prioridade e Modo jogo usam: o jogo detectado; senão a janela da frente."""
    det = jogo_atual.detectar()
    j = det["jogo"]
    if j:
        try:
            proc = psutil.Process(j["pid"])
            return dict(pid=j["pid"], criado=j["criado"], nome=j["nome"], executavel=j["executavel"],
                        memoria_mb=j["memoria_mb"], cpu=j["cpu"], protegido=programas.motivo_protecao(proc),
                        e_jogo=True, palpite=j["palpite"])
        except psutil.Error:
            pass
    frente = programas.primeiro_plano()
    if frente:
        frente["e_jogo"] = False
    return frente


@app.get("/api/jogar/ao-vivo")
def jogar_ao_vivo():
    """Jogo detectado + FPS/frametime/1% low (Afterburner) + CPU/RAM do processo do jogo.
    GPU, temperaturas e RAM geral vêm do /api/status (mesma fonte da Home)."""
    det = jogo_atual.detectar() if jogo_atual.suportado() else {"jogo": None, "frente": None}
    return {"suportado": jogo_atual.suportado(), "jogo": det["jogo"], "frente": det["frente"],
            "quadros": afterburner_fps.ler(), "modo": ajustes_jogo.estado_modo()}


@app.get("/api/jogar/estado")
def jogar_estado():
    frente = _alvo_jogo()
    if frente:
        try:
            frente["prioridade"] = ajustes_jogo.ler_prioridade(psutil.Process(frente["pid"]))
        except psutil.Error:
            frente["prioridade"] = None
    return {
        "planos": ajustes_jogo.planos(), "suporte_planos": ajustes_jogo.suporte_planos(),
        "primeiro_plano": frente, "modo": ajustes_jogo.estado_modo(),
        "prioridades": [{"id": p, "nome": ajustes_jogo.ROTULOS[p]} for p in ajustes_jogo.PRIORIDADES],
        "fps": afterburner_fps.ler_fps(),
        "fechar_habilitado": ler_painel()["fechar_programas_habilitado"],
    }


@app.post("/api/jogar/plano")
async def jogar_plano(request: Request):
    dados = await ler_json(request) or {}
    try:
        nome = await run_in_threadpool(ajustes_jogo.definir_plano, dados.get("guid"))
    except ajustes_jogo.ErroAjuste as e:
        registrar("plano_energia", ip_de(request), str(dados.get("guid"))[:40], "recusado: " + e.mensagem)
        return erro(e.mensagem, e.status)
    registrar("plano_energia", ip_de(request), nome)
    return {"ok": True, "nome": nome, "planos": ajustes_jogo.planos()}


@app.post("/api/jogar/prioridade")
async def jogar_prioridade(request: Request):
    dados = await ler_json(request) or {}
    pid, criado, nivel = dados.get("pid"), _numero(dados.get("criado")), dados.get("nivel")
    try:
        nome, anterior = await run_in_threadpool(ajustes_jogo.definir_prioridade, pid, criado, nivel)
    except ajustes_jogo.ErroAjuste as e:
        registrar("prioridade", ip_de(request), "pid=%s %s" % (pid, nivel), "recusado: " + e.mensagem)
        return erro(e.mensagem, e.status)
    registrar("prioridade", ip_de(request), "%s (pid %s): %s -> %s" % (nome, pid, anterior, nivel))
    return {"ok": True, "nome": nome, "nivel": nivel, "anterior": anterior}


def _liberar_ia_da_placa():
    """v12.5: modo jogo tira a voz da Íris (XTTS) e o cérebro (Ollama) da placa de vídeo. Voltam sozinhos na próxima fala."""
    import json as _j
    import urllib.request as _u
    feito = []
    try:
        _u.urlopen(_u.Request("http://127.0.0.1:8766/liberar", data=b"{}", method="POST",
                              headers={"Content-Type": "application/json"}), timeout=3).read()
        feito.append("voz")
    except Exception:
        pass
    try:
        cfg = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "config", "ia.json")
        modelo = _j.load(open(cfg, encoding="utf-8")).get("modelo_local", "qwen3:8b")
        corpo = _j.dumps({"model": modelo, "keep_alive": 0}).encode()
        _u.urlopen(_u.Request("http://127.0.0.1:11434/api/generate", data=corpo, method="POST",
                              headers={"Content-Type": "application/json"}), timeout=5).read()
        feito.append("cérebro")
    except Exception:
        pass
    return ("Íris liberou a placa de vídeo (" + " e ".join(feito) + ")") if feito else ""


@app.post("/api/jogar/modo")
async def jogar_modo(request: Request):
    dados = await ler_json(request) or {}
    ativar = dados.get("ativar")
    if not isinstance(ativar, bool):
        return erro("ativar deve ser true ou false", 400)
    try:
        if ativar:
            feito = await run_in_threadpool(ajustes_jogo.ativar_modo, dados.get("pid"), _numero(dados.get("criado")))
            liberado = await run_in_threadpool(_liberar_ia_da_placa)
            if liberado:
                feito = list(feito) + [liberado]
        else:
            feito = await run_in_threadpool(ajustes_jogo.reverter_modo)
    except ajustes_jogo.ErroAjuste as e:
        registrar("modo_jogo", ip_de(request), "ativar" if ativar else "reverter", "recusado: " + e.mensagem)
        return erro(e.mensagem, e.status)
    registrar("modo_jogo", ip_de(request), ("ativado: " if ativar else "revertido: ") + "; ".join(feito))
    return {"ok": True, "feito": feito, "modo": ajustes_jogo.estado_modo()}


# ---------------------------------------------------------------- configurações (item 5)
# ---------------------------------------------------------------- ventoinhas / RGB (v6)
@app.get("/api/ventoinhas")
def ventoinhas_ler(forcar: int = Query(0, ge=0, le=1)):
    return ventoinhas.ler(bool(forcar))


@app.get("/api/rgb")
def rgb_estado():
    return openrgb.estado()


async def _rgb(request, acao, funcao, *args):
    try:
        nome = await run_in_threadpool(funcao, *args)
    except openrgb.ErroRGB as e:
        registrar("rgb", ip_de(request), "%s (dispositivo=%s)" % (acao, args[0] if args else None), "falhou: %s" % e.mensagem)
        return erro(e.mensagem, e.status)
    registrar("rgb", ip_de(request), "%s: %s" % (acao, nome))
    return {"ok": True, "nome": nome}


@app.post("/api/rgb/cor")
async def rgb_cor(request: Request):
    dados = await ler_json(request) or {}
    brilho = dados.get("brilho", 100)
    return await _rgb(request, "cor %s %s%%" % (str(dados.get("cor"))[:7], brilho), openrgb.cor,
                      dados.get("dispositivo"), dados.get("cor"), brilho)


@app.post("/api/rgb/desligar")
async def rgb_desligar(request: Request):
    dados = await ler_json(request) or {}
    return await _rgb(request, "desligar", openrgb.desligar, dados.get("dispositivo"))


@app.post("/api/rgb/modo")
async def rgb_modo(request: Request):
    dados = await ler_json(request) or {}
    return await _rgb(request, "modo", openrgb.modo, dados.get("dispositivo"), dados.get("modo"))


def _escopo_painel(chave, valor):
    return "painel:%s:%s" % (chave, json.dumps(valor))


@app.post("/api/config/painel/nonce")
async def painel_nonce(request: Request):
    dados = await ler_json(request) or {}
    chave, valor = dados.get("chave"), dados.get("valor")
    valida = configuracao.VALIDADORES.get(chave)
    if valida is None or not valida(valor):
        return erro("Valor inválido para essa opção", 400)
    return confirmacao.gerar(_escopo_painel(chave, valor), _sessao(request))


@app.put("/api/config/painel")
async def painel_alterar(request: Request):
    dados = await ler_json(request) or {}
    chave, valor = dados.get("chave"), dados.get("valor")
    valida = configuracao.VALIDADORES.get(chave)
    if valida is None or not valida(valor):
        return erro("Valor inválido para essa opção", 400)
    motivo = confirmacao.consumir(dados.get("nonce"), _escopo_painel(chave, valor), _sessao(request))
    if motivo:
        registrar("painel_recusado", ip_de(request), "%s=%s: %s" % (chave, json.dumps(valor), motivo), "recusado")
        return erro(motivo, 403)
    painel = configuracao.alterar_painel(chave, valor)
    registrar("painel_alterado", ip_de(request), "%s=%s" % (chave, json.dumps(valor)))
    return {"ok": True, "painel": painel}


@app.get("/api/config/preferencias")
def preferencias_obter():
    return {"preferencias": configuracao.ler_preferencias(), "intervalos_ms": configuracao.INTERVALOS_MS,
            "cards": configuracao.CARDS_HOME}


@app.put("/api/config/preferencias")
async def preferencias_salvar(request: Request):
    dados = await ler_json(request)
    try:
        pref = configuracao.salvar_preferencias(dados)
    except ValueError as e:
        return erro(str(e), 400)
    registrar("preferencias_salvas", ip_de(request), "intervalo=%dms cards=%d" % (pref["intervalo_ms"], len(pref["cards_home"])))
    return {"ok": True, "preferencias": pref}


@app.post("/api/senha")
async def trocar_senha(request: Request):
    ip = ip_de(request)
    chave_falha = "senha:" + ip
    agora = time.time()
    recentes = [t for t in FALHAS_LOGIN.get(chave_falha, []) if agora - t < JANELA_FALHAS]
    FALHAS_LOGIN[chave_falha] = recentes
    if len(recentes) >= 5:
        registrar("senha_alterada", ip, resultado="bloqueado_temporariamente")
        return erro("Muitas tentativas. Aguarde alguns minutos.", 429)
    dados = await ler_json(request) or {}
    atual, nova = dados.get("atual"), dados.get("nova")
    if not isinstance(atual, str) or not isinstance(nova, str):
        return erro("Informe a senha atual e a nova", 400)
    if not await run_in_threadpool(senha_correta, atual):
        recentes.append(agora)
        registrar("senha_alterada", ip, resultado="senha_atual_incorreta")
        await asyncio.sleep(1)
        return erro("Senha atual incorreta", 403)
    if not 6 <= len(nova) <= 128 or nova.strip() != nova:
        return erro("A nova senha precisa ter de 6 a 128 caracteres, sem espaços nas pontas", 400)
    if nova == atual:
        return erro("A nova senha é igual à atual", 400)
    sal = secrets.token_bytes(16)
    hash_hex = await run_in_threadpool(lambda: hashlib.pbkdf2_hmac("sha256", nova.encode(), sal, 200000).hex())
    fd, tmp = tempfile.mkstemp(dir=PASTA_PROJETO, prefix="senha-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as f:
            f.write("%s:%s" % (sal.hex(), hash_hex))
        os.replace(tmp, ARQUIVO_SENHA)
    except Exception:
        if os.path.exists(tmp):
            os.remove(tmp)
        raise
    atual_token = _sessao(request)
    outras = [t for t in SESSOES if t != atual_token]
    for t in outras:
        SESSOES.discard(t)
        SESSOES_INFO.pop(t, None)
    FALHAS_LOGIN.pop(chave_falha, None)
    registrar("senha_alterada", ip, "outras sessões encerradas: %d" % len(outras))
    return {"ok": True, "sessoes_encerradas": len(outras)}


@app.get("/api/sessoes")
def listar_sessoes(request: Request):
    atual = _sessao(request)
    itens = []
    for t in list(SESSOES):
        info = SESSOES_INFO.get(t, {})
        itens.append({"atual": t == atual, "ip": info.get("ip"), "criada": info.get("criada")})
    itens.sort(key=lambda i: (not i["atual"], -(i["criada"] or 0)))
    return {"itens": itens}


@app.post("/api/sessoes/encerrar-outras")
def encerrar_outras(request: Request):
    atual = _sessao(request)
    outras = [t for t in SESSOES if t != atual]
    for t in outras:
        SESSOES.discard(t)
        SESSOES_INFO.pop(t, None)
    registrar("sessoes_encerradas", ip_de(request), str(len(outras)))
    return {"ok": True, "encerradas": len(outras)}


def _registro_windows(caminho, valor):
    if not E_WINDOWS:
        return None
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, caminho) as k:
            dado, _ = winreg.QueryValueEx(k, valor)
            return str(dado).strip()
    except OSError:
        return None


def _info_sistema_fixa():
    if E_WINDOWS:
        try:
            import sys as _sys
            build = int(_sys.getwindowsversion().build)
        except Exception:
            build = None
        nome = ("Windows 11" if build and build >= 22000 else "Windows 10") if build else "Windows"
        edicao = _registro_windows(r"SOFTWARE\Microsoft\Windows NT\CurrentVersion", "EditionID")
        versao = _registro_windows(r"SOFTWARE\Microsoft\Windows NT\CurrentVersion", "DisplayVersion")
        so = " ".join(x for x in (nome, edicao, versao, "(build %s)" % build if build else None) if x)
        cpu = _registro_windows(r"HARDWARE\DESCRIPTION\System\CentralProcessor\0", "ProcessorNameString")
    else:
        so = "%s %s" % (platform.system(), platform.release())
        cpu = None
        try:
            with open("/proc/cpuinfo") as f:
                for linha in f:
                    if linha.lower().startswith("model name"):
                        cpu = linha.split(":", 1)[1].strip()
                        break
        except OSError:
            pass
    return {"sistema": so, "cpu_nome": cpu or platform.processor() or None, "python": platform.python_version()}


_SISTEMA_FIXO = {}


@app.get("/api/sistema")
def sistema(request: Request):
    if not _SISTEMA_FIXO:
        _SISTEMA_FIXO.update(_info_sistema_fixa())
    gpu = telemetria.ler_gpu()
    ips = []
    try:
        estados = psutil.net_if_stats()
        for nome, enderecos in psutil.net_if_addrs().items():
            if nome in estados and not estados[nome].isup:
                continue
            for e in enderecos:
                if e.family == socket.AF_INET and not e.address.startswith(("127.", "169.254.")):
                    ips.append({"interface": nome[:40], "ip": e.address})
    except Exception:
        pass
    servidor = request.scope.get("server") or (None, None)
    porta = servidor[1] if len(servidor) > 1 else None
    host_ouvindo = servidor[0]
    memoria = psutil.virtual_memory()
    return dict(_SISTEMA_FIXO, **{
        "computador": socket.gethostname(),
        "gpu_nome": gpu.get("nome") if isinstance(gpu, dict) and gpu.get("disponivel") else None,
        "ram_total_gb": round(memoria.total / 1024 ** 3, 1),
        "nucleos": psutil.cpu_count(logical=False), "threads": psutil.cpu_count(logical=True),
        "ligado_desde": psutil.boot_time(), "ligado_ha_s": int(time.time() - psutil.boot_time()),
        "servidor_ha_s": int(time.time() - START_TIME),
        "ips": ips, "porta": porta, "endereco_acessado": request.headers.get("host"),
        "ouvindo_em": host_ouvindo, "versao_painel": VERSAO, "simulado": SIMULAR,
    })


@app.post("/api/logs/nonce")
async def logs_nonce(request: Request):
    dados = await ler_json(request) or {}
    dias = dados.get("dias")
    if dias not in (0, 7, 30) or isinstance(dias, bool):
        return erro("dias deve ser 0, 7 ou 30", 400)
    return confirmacao.gerar("logs:limpar:%d" % dias, _sessao(request))


@app.post("/api/logs/limpar")
async def logs_limpar(request: Request):
    dados = await ler_json(request) or {}
    dias = dados.get("dias")
    if dias not in (0, 7, 30) or isinstance(dias, bool):
        return erro("dias deve ser 0, 7 ou 30", 400)
    motivo = confirmacao.consumir(dados.get("nonce"), "logs:limpar:%d" % dias, _sessao(request))
    if motivo:
        return erro(motivo, 403)
    removidas = await run_in_threadpool(registro.limpar, dias)
    registrar("log_limpo", ip_de(request), "mais antigos que %d dias; %d linhas" % (dias, removidas) if dias else "tudo; %d linhas" % removidas)
    return {"ok": True, "removidas": removidas}


# =====================================================================
# v7 — agenda, alarmes, Íris (IA + voz), casa inteligente, ver a tela
# =====================================================================
def _conversa(request):
    return "s:" + hashlib.sha256(_sessao(request).encode()).hexdigest()[:16]


def _modo_leve_ativo():
    from server import modo_leve
    return modo_leve.ativo()


@app.get("/api/eventos")
def obter_eventos():
    """Retrato para todos os painéis abertos (pergunta a cada ~1,5 s)."""
    pedidos, seq = eventos.ler_pedidos()
    v = voz.estado()
    return {"alarmes": alarmes.tocando(), "assistente": eventos.ler_assistente(),
            "voz": {"habilitada": v["habilitada"], "estado": v["estado"], "frases": v["frases_ativacao"]},
            "pedidos": pedidos, "seq_pedidos": seq, "agora": time.time(),
            "avisos": eventos.ler_avisos()[0], "seq_avisos": eventos.ler_avisos()[1],
            "audio_versao": audio.versao_aparelhos(), "modo_leve": _modo_leve_ativo()}      # v13.5: aparelho de som/microfone ligado ou desligado


# ---------------------------------------------------------------- agenda
@app.get("/api/agenda")
def agenda_ver(de: str = Query(...), ate: str = Query(...)):
    try:
        return {"ocorrencias": agenda.ocorrencias(de, ate), "hoje": time.strftime("%Y-%m-%d")}
    except agenda.AgendaErro as e:
        return erro(str(e), 400)


@app.post("/api/agenda")
async def agenda_criar(request: Request):
    dados = await ler_json(request)
    try:
        item = await run_in_threadpool(agenda.criar, dados)
    except agenda.AgendaErro as e:
        return erro(str(e), 400)
    registrar("agenda_criar", ip_de(request), "id=%s %s %s %s" % (item["id"], item["tipo"], item["data"], item["hora"] or ""))
    return {"ok": True, "item": agenda.publico(item)}


@app.put("/api/agenda/{iid}")
async def agenda_editar(iid: str, request: Request):
    dados = await ler_json(request)
    try:
        item = await run_in_threadpool(agenda.editar, iid, dados)
    except KeyError:
        return erro("Item não encontrado", 404)
    except agenda.AgendaErro as e:
        return erro(str(e), 400)
    registrar("agenda_editar", ip_de(request), "id=%s" % iid)
    return {"ok": True, "item": agenda.publico(item)}


@app.delete("/api/agenda/{iid}")
async def agenda_apagar(iid: str, request: Request):
    try:
        await run_in_threadpool(agenda.apagar, iid)
    except KeyError:
        return erro("Item não encontrado", 404)
    registrar("agenda_apagar", ip_de(request), "id=%s" % iid[:20])
    return {"ok": True}


@app.post("/api/agenda/{iid}/feito")
async def agenda_feito(iid: str, request: Request):
    dados = await ler_json(request) or {}
    try:
        item = await run_in_threadpool(agenda.marcar_feito, iid, dados.get("feito"), dados.get("dia"))
    except KeyError:
        return erro("Item não encontrado", 404)
    except agenda.AgendaErro as e:
        return erro(str(e), 400)
    registrar("tarefa_feita", ip_de(request), "id=%s feito=%s" % (iid, dados.get("feito")))
    return {"ok": True, "item": agenda.publico(item)}


@app.post("/api/alarmes/responder")
async def alarme_responder(request: Request):
    dados = await ler_json(request) or {}
    chave, acao = dados.get("chave"), dados.get("acao")
    minutos = dados.get("minutos", 10)
    try:
        # v11: o mesmo caminho da Íris/voz (alarmes.responder): para a fala do PC e registra no log
        await run_in_threadpool(alarmes.responder, chave, acao, minutos, ip_de(request), "painel")
    except KeyError:
        if isinstance(chave, str) and chave.startswith("teste@"):
            return {"ok": True}
        return erro("Alarme não encontrado (já foi respondido?)", 404)
    except agenda.AgendaErro as e:
        return erro(str(e), 400)
    return {"ok": True}


@app.get("/api/voz/nivel")
def voz_nivel():
    """v11: só dois números para o núcleo 3D reagir: volume do microfone do PC (escuta fluida) e da voz
    da Íris saindo da caixa (Piper). Nenhum áudio sai do PC. null = sem leitura real (o painel simula)."""
    try:
        from server import voz_fluida
        info = voz_fluida.INFO
    except Exception:                      # escuta fluida não instalada (sem numpy etc.)
        info = {}
    mic = info.get("nivel_mic") if time.time() - (info.get("nivel_t") or 0) < 1.0 else None
    fala = notificacao_pc.nivel_fala()
    return {"mic": None if mic is None else round(min(1.0, mic * 12.0), 3),
            "fala": None if fala is None else round(fala, 3)}


@app.post("/api/alarmes/testar")
async def alarme_testar(request: Request):
    a = eventos.alarme_teste()
    notificacao_pc.tocar_som(2)
    notificacao_pc.notificar("Teste de alarme · RANNOV", "Os avisos do PC funcionam.")
    registrar("alarme_teste", ip_de(request))
    return {"ok": True, "alarme": a}


# ---------------------------------------------------------------- Íris (IA)
@app.get("/api/ia")
def ia_estado():
    return ia.estado()


@app.get("/api/ia/historico")
def ia_historico(request: Request):
    """v10: a conversa é uma só (voz do PC, celular e chat) e vem da memória do PC."""
    return {"mensagens": ia.historico()}


@app.post("/api/ia/limpar")
async def ia_limpar(request: Request):
    """v10: LIMPAR só limpa a tela do chat. A memória NÃO é apagada (isso é em CONFIGURAÇÕES > ÍRIS > MEMÓRIA)."""
    return {"ok": True, "memoria_mantida": True}


# ---------------------------------------------------------------- v10: memória da Íris
@app.get("/api/memoria")
def memoria_estado():
    return memoria.estado()


@app.post("/api/memoria/fato/apagar")
async def memoria_fato_apagar(request: Request):
    dados = await ler_json(request) or {}
    i = dados.get("id")
    if not isinstance(i, int) or isinstance(i, bool):
        return erro("id inválido", 400)
    sai = await run_in_threadpool(memoria.esquecer, i)
    if not sai:
        return erro("fato não encontrado", 404)
    registrar("memoria_fato_apagado", ip_de(request), "fato %d apagado pelo painel" % i)
    return memoria.estado()


@app.post("/api/memoria/nonce")
async def memoria_nonce(request: Request):
    return confirmacao.gerar("memoria:apagar", _sessao(request))


@app.post("/api/memoria/apagar")
async def memoria_apagar(request: Request):
    """Apaga TODA a memória da Íris (conversas, resumos e fatos). Exige confirmação de uso único (segurar o botão)."""
    dados = await ler_json(request) or {}
    motivo = confirmacao.consumir(dados.get("nonce"), "memoria:apagar", _sessao(request))
    if motivo:
        return erro(motivo, 403)
    antes = memoria.estado()
    await run_in_threadpool(memoria.apagar_tudo)
    registrar("memoria_apagada", ip_de(request), "toda a memória apagada pelo painel (%d mensagens, %d fatos, %d dias)" % (
        antes["n_mensagens"], antes["n_fatos"], antes["n_dias"]))
    return memoria.estado()


@app.post("/api/ia/chat")
async def ia_chat(request: Request):
    dados = await ler_json(request) or {}
    texto = dados.get("texto")
    origem = dados.get("origem") if dados.get("origem") in ("painel", "voz-celular") else "painel"
    if not isinstance(texto, str) or not texto.strip() or len(texto) > 2000:
        return erro("Escreva uma mensagem (até 2000 letras)", 400)
    try:
        r = await run_in_threadpool(assistente.atender, texto, origem, _conversa(request), ip_de(request), False)
    except ia.IAErro as e:
        return JSONResponse({"erro": e.mensagem, "codigo": e.codigo}, status_code=e.status)
    return {"ok": True, "resposta": r["resposta"], "nome": r["nome"], "ferramentas": r["ferramentas"], "pedidos_painel": r["pedidos_painel"],
            "cerebro": r.get("cerebro", "nuvem"), "encerrar": bool(r.get("encerrar")),
            "encerrar_motivo": r.get("encerrar_motivo") or ""}


@app.post("/api/assistente/estado")
async def assistente_estado(request: Request):
    """O celular avisa que está ouvindo (microfone do navegador), para a tela Jarvis aparecer em todos."""
    dados = await ler_json(request) or {}
    est = dados.get("estado")
    if est not in ("ouvindo", "inativo"):
        return erro("estado deve ser ouvindo ou inativo", 400)
    tr = dados.get("transcricao")
    eventos.assistente(est, origem="voz-celular", transcricao=tr[:300] if isinstance(tr, str) else None)
    return {"ok": True}


# ---------------------------------------------------------------- voz no PC
@app.get("/api/voz")
def voz_estado():
    return voz.estado()


@app.put("/api/voz/config")
async def voz_config(request: Request):
    dados = await ler_json(request)
    if not dados or "escuta_pc" in dados:
        return erro("Para ligar/desligar a escuta use /api/voz/escuta", 400)
    try:
        await run_in_threadpool(voz.salvar_cfg, dados)
    except ValueError as e:
        return erro(str(e), 400)
    detalhe = []
    for k in sorted(dados):
        v = dados[k]
        detalhe.append(k if isinstance(v, (list, dict)) else "%s=%s" % (k, str(v)[:40]))
    registrar("voz_config", ip_de(request), ", ".join(detalhe)[:200])
    return voz.estado()


_ultimo_teste_voz = [0.0]


@app.post("/api/voz/testar")
async def voz_testar(request: Request):
    """Fala uma frase de teste na caixa de som do PC (com o motor e a velocidade escolhidos)."""
    if time.time() - _ultimo_teste_voz[0] < 2:
        return erro("Espere um pouco antes de testar de novo", 429)
    _ultimo_teste_voz[0] = time.time()
    tts = notificacao_pc.estado_voz()
    notificacao_pc.falar("Olá! Eu sou a Íris. Esta é a minha voz, na velocidade escolhida.")
    registrar("voz_teste", ip_de(request), "motor=%s; voz=%s; velocidade=%s" % (tts["motor_ativo"], tts["voz"] or "-", tts["velocidade"]))
    return {"ok": True, "tts": tts}


@app.post("/api/voz/nonce")
async def voz_nonce(request: Request):
    return confirmacao.gerar("voz:escuta:ligar", _sessao(request))


@app.post("/api/voz/escuta")
async def voz_escuta(request: Request):
    """Ligar o microfone do PC exige confirmação de uso único; desligar não."""
    dados = await ler_json(request) or {}
    ligar = dados.get("ligar")
    if not isinstance(ligar, bool):
        return erro("ligar deve ser true ou false", 400)
    if ligar:
        motivo = confirmacao.consumir(dados.get("nonce"), "voz:escuta:ligar", _sessao(request))
        if motivo:
            return erro(motivo, 403)
    await run_in_threadpool(voz.salvar_cfg, {"escuta_pc": ligar})
    registrar("voz_escuta", ip_de(request), "ligada" if ligar else "desligada")
    await asyncio.sleep(0.3)
    return voz.estado()


@app.post("/api/voz/parar-fala")
def voz_parar_fala():
    notificacao_pc.parar_fala()
    return {"ok": True}


@app.post("/api/voz/simular")
async def voz_simular(request: Request):
    if not SIMULAR:
        return erro("Não encontrado", 404)
    dados = await ler_json(request) or {}
    voz.simular(dados.get("texto", ""))
    return {"ok": True}


# ---------------------------------------------------------------- casa inteligente
@app.get("/api/casa")
async def casa_estado(forcar: int = Query(0, ge=0, le=1)):
    return await run_in_threadpool(casa.estado, bool(forcar))


@app.post("/api/casa/comando")
async def casa_comando(request: Request):
    dados = await ler_json(request) or {}
    did, acao = dados.get("id"), dados.get("acao")
    if not isinstance(did, str) or not did or len(did) > 64:
        return erro("aparelho inválido", 400)
    try:
        r = await run_in_threadpool(casa.comando, did, acao, dados.get("valor"))
    except casa.CasaErro as e:
        registrar("casa", ip_de(request), "%s %s" % (did[:24], str(acao)[:12]), "falhou: " + e.mensagem[:80])
        return erro(e.mensagem, e.status)
    registrar("casa", ip_de(request), "%s %s" % (r["nome"], acao))
    return r


# ---------------------------------------------------------------- ver a tela
@app.get("/api/tela/monitores")
def tela_monitores():
    if not tela.suportado():
        return {"suportado": False, "monitores": []}
    try:
        return {"suportado": True, "monitores": tela.monitores()}
    except Exception as e:
        return {"suportado": False, "monitores": [], "motivo": e.__class__.__name__}


@app.get("/api/tela/captura")
async def tela_captura(request: Request, monitor: str = Query("todos", max_length=8), largura: int = Query(1600, ge=320, le=3840),
                       formato: str = Query("jpeg", pattern="^(jpeg|png)$")):
    # GET, mas exige o cabeçalho do painel (uma tag <img> de outro site não consegue capturar)
    if request.headers.get("x-rannov") != "1":
        return erro("cabeçalho X-Rannov ausente", 403)
    try:
        dados, mime, info = await run_in_threadpool(tela.capturar, monitor, largura, formato)
    except tela.TelaErro as e:
        registrar("tela_captura", ip_de(request), "monitor=%s" % monitor, "falhou: " + e.mensagem[:60])
        return erro(e.mensagem, e.status)
    except Exception as e:
        registrar("tela_captura", ip_de(request), "monitor=%s" % monitor, "falhou: " + e.__class__.__name__)
        return erro("Falha ao capturar a tela (%s)" % e.__class__.__name__, 500)
    registrar("tela_captura", ip_de(request), "monitor=%s %dx%d" % (info["monitor"], info["largura"], info["altura"]))
    return Response(dados, media_type=mime, headers={"Cache-Control": "no-store, max-age=0", "Pragma": "no-cache",
                                                       "X-Tela-Info": "%s;%dx%d;%s" % (info["monitor"], info["largura"], info["altura"], info["original"])})


# ---------------------------------------------------------------- v12
api_v12.instalar(app, ler_json, erro, ip_de, _sessao)
from server import api_v122                     # v12.2: navegar pastas, conectores da casa, MINHAS IAs
api_v122.instalar(app, ler_json, erro, ip_de, _sessao)


@app.on_event("shutdown")
def _parar_v12():
    try:
        diagnostico.parando()                       # v12.1: distingue desligamento normal de queda
    except Exception:
        pass
    try:
        from server import mcp_cliente
        mcp_cliente.fechar_todos()
    except Exception:
        pass
