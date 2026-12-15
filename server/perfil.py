"""Perfil pessoal do dono para a Íris — RANNOV CONTROL v12.

Lê config/perfil.md (texto livre, escrito pelo dono) e devolve um trecho para a parte FIXA do prompt
(a que vai para o cache da Anthropic: mais barato e rápido). Fica só no PC.
  * Tamanho limitado (MAX_LETRAS) para não pesar nas perguntas.
  * Linhas que pareçam senha, chave ou cartão são descartadas (nunca vão para a IA).
  * Sem arquivo: a Íris funciona como antes, sem perfil.
"""
import os
import re
import threading

from server.plataforma import PASTA_CONFIG

ARQUIVO = os.path.join(PASTA_CONFIG, "perfil.md")
MAX_LETRAS = 6000
MAX_LETRAS_LOCAL = 1800          # cérebro local (Ollama) tem contexto menor: só o começo
_SEGREDO = re.compile(r"(senha|password|api[_ -]?key|token|sk-[a-z0-9]|\b\d{4}[ .-]?\d{4}[ .-]?\d{4}[ .-]?\d{4}\b|cvv|pin\b)", re.I)
_cache = {"mtime": None, "texto": ""}
_trava = threading.Lock()


def _limpar(texto):
    linhas = []
    for linha in texto.replace("\r\n", "\n").split("\n"):
        if _SEGREDO.search(linha) and not re.search(r"(nunca|não) (pedir|guardar)", linha, re.I):
            continue
        linhas.append(linha.rstrip())
    t = "\n".join(linhas)
    t = re.sub(r"\n{3,}", "\n\n", t).strip()
    return t


def texto(max_letras=MAX_LETRAS):
    """Conteúdo do perfil (limpo e cortado) ou "" se não houver."""
    try:
        m = os.path.getmtime(ARQUIVO)
    except OSError:
        return ""
    with _trava:
        if _cache["mtime"] != m:
            try:
                with open(ARQUIVO, encoding="utf-8-sig") as f:
                    _cache["texto"] = _limpar(f.read(200_000))
            except (OSError, UnicodeDecodeError):
                _cache["texto"] = ""
            _cache["mtime"] = m
        t = _cache["texto"]
    if len(t) > max_letras:
        t = t[:max_letras].rsplit("\n", 1)[0] + "\n[…]"
    return t


def bloco_prompt(max_letras=MAX_LETRAS):
    """Trecho para o prompt fixo. "" se não houver perfil."""
    t = texto(max_letras)
    if not t:
        return ""
    return ("\nQUEM É O DONO (perfil escrito por ele; use para falar do jeito dele, não cite sem motivo)\n"
            "Chame-o de 'Mr. Rannov' (às vezes, não em toda frase). Trate como parceiro, de igual pra igual; pode usar gíria "
            "leve e entrar no ritmo dele. Respostas curtas, principalmente por voz. Se o perfil contradisser o que ele "
            "disser agora, vale o que ele disse agora.\n" + t + "\n")


def estado():
    t = texto()
    return {"existe": bool(t), "letras": len(t), "arquivo": "config\\perfil.md"}
