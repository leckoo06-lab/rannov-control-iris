"""MODO LEVE (para jogar) — v13.6.

Um botão desliga tudo o que pesa no PC e deixa só o painel de temperatura/uso:
  * cérebro (Ollama): o modelo sai da placa de vídeo (keep_alive 0) e não volta enquanto o modo estiver ligado;
  * escuta da Íris (Vosk + Whisper na placa de vídeo): desligada;
  * voz XTTS (iris-voz, ~2-4 GB de placa de vídeo) e janela 3D da Íris (iris-janela): processos encerrados;
  * cuidador (check-ins) e aquecimento do cérebro: não rodam.
Desligar o modo religa a voz e a janela (como no boot, por processos independentes) e a escuta, se estava ligada.
"""
import json
import os
import subprocess
import threading
import time
import urllib.request

import psutil

from server.plataforma import E_WINDOWS, PASTA_CONFIG, PASTA_PROJETO
from server.registro import registrar

ARQUIVO = os.path.join(PASTA_CONFIG, "modo_leve.json")
_trava = threading.Lock()
_cache = {"t": 0.0, "v": None}
PROCESSOS_PESADOS = ("iris-voz", "iris-janela")


def _ler():
    try:
        with open(ARQUIVO, encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _gravar(d):
    os.makedirs(PASTA_CONFIG, exist_ok=True)
    tmp = ARQUIVO + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=2)
    os.replace(tmp, ARQUIVO)
    _cache["t"] = 0.0


def ativo():
    agora = time.time()
    if agora - _cache["t"] > 1.0:
        _cache.update(t=agora, v=bool(_ler().get("ligado")))
    return _cache["v"]


def estado():
    d = _ler()
    return {"ligado": bool(d.get("ligado")), "desde": d.get("desde"), "pesados_rodando": _pesados_rodando()}


def _pesados_rodando():
    nomes = []
    for p in psutil.process_iter(["cmdline"]):
        try:
            cmd = " ".join(p.info["cmdline"] or [])
        except Exception:
            continue
        for alvo in PROCESSOS_PESADOS:
            if alvo in cmd and alvo not in nomes:
                nomes.append(alvo)
    return nomes


def _descarregar_cerebro():
    try:
        from server import ia
        cfg = ia.ler_cfg()
        modelo = cfg.get("modelo_local") or "qwen3:8b"
        corpo = json.dumps({"model": modelo, "keep_alive": 0}).encode()
        req = urllib.request.Request("http://127.0.0.1:11434/api/generate", data=corpo, headers={"Content-Type": "application/json"})
        urllib.request.urlopen(req, timeout=15).read()
        return "cérebro fora da placa de vídeo"
    except Exception as e:
        return "cérebro: %s" % e.__class__.__name__


def _parar_pesados():
    n = 0
    for p in psutil.process_iter(["cmdline"]):
        try:
            cmd = " ".join(p.info["cmdline"] or [])
            if any(a in cmd for a in PROCESSOS_PESADOS):
                p.kill()
                n += 1
        except Exception:
            continue
    return n


def _iniciar_independente(linha):
    """Como o iniciar.vbs: processo fora da árvore do servidor (não morre se o servidor reiniciar)."""
    if not E_WINDOWS:
        return
    ps = ("Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{CommandLine='%s'; CurrentDirectory='%s'} | Out-Null"
          % (linha.replace("'", "''"), PASTA_PROJETO))
    subprocess.run(["powershell.exe", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps], timeout=30,
                   creationflags=0x08000000)    # CREATE_NO_WINDOW


def ligar(origem="painel"):
    from server import voz
    with _trava:
        d = _ler()
        if d.get("ligado"):
            return estado()
        escuta_antes = bool(voz.ler_cfg().get("escuta_pc"))
        _gravar({"ligado": True, "desde": time.time(), "escuta_antes": escuta_antes})
    passos = []
    try:
        voz.salvar_cfg({"escuta_pc": False})
        passos.append("escuta desligada")
    except Exception as e:
        passos.append("escuta: %s" % e.__class__.__name__)
    passos.append(_descarregar_cerebro())
    passos.append("%d processo(s) da voz/janela encerrados" % _parar_pesados())
    registrar("modo_leve", origem, "LIGADO: " + "; ".join(passos))
    return estado()


def desligar(origem="painel"):
    from server import voz
    with _trava:
        d = _ler()
        if not d.get("ligado"):
            return estado()
        _gravar({"ligado": False, "desde": None})
    passos = []
    pesados = _pesados_rodando()
    if "iris-voz" not in pesados:
        _iniciar_independente("powershell.exe -WindowStyle Hidden -ExecutionPolicy Bypass -File %s" % os.path.join(PASTA_PROJETO, "iris-voz", "iniciar-voz.ps1"))
        passos.append("voz religada")
    if "iris-janela" not in pesados:
        _iniciar_independente('"%s" "%s"' % (os.path.join(PASTA_PROJETO, "iris-janela", ".venv", "Scripts", "pythonw.exe"),
                                             os.path.join(PASTA_PROJETO, "iris-janela", "janela.py")))
        passos.append("janela religada")
    if d.get("escuta_antes"):
        try:
            voz.salvar_cfg({"escuta_pc": True})
            passos.append("escuta religada")
        except Exception as e:
            passos.append("escuta: %s" % e.__class__.__name__)
    registrar("modo_leve", origem, "DESLIGADO: " + "; ".join(passos))
    return estado()
