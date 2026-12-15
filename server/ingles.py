"""Modo PROFESSORA DE INGLÊS da Íris — RANNOV CONTROL v12.4.

Liga com "Íris, vamos treinar inglês" / "modo inglês"; desliga com "chega de inglês" / "volta pro português".
Enquanto ligado:
  * a Íris fala primeiro em inglês simples; se ele não entender (ou responder em português), repete em português;
  * corrige erros com leveza e guarda as palavras difíceis (dados/ingles.json) para revisar depois;
  * o reconhecimento de voz (Whisper) passa a detectar o idioma sozinho (senão "I went" vira "ai uent").
Tudo local; nada sai do PC.
"""
import os
import random
import re
import threading
import time

from server.configuracao import _ler_json, _gravar_json
from server.plataforma import PASTA_DADOS

ARQUIVO = os.path.join(PASTA_DADOS, "ingles.json")
NIVEIS = ("iniciante", "basico", "intermediario")
_trava = threading.Lock()

LIGAR = re.compile(r"\b(vamos|bora|quero) (treinar|praticar|estudar|falar) (o |em )?ingles\b|\bmodo ingles\b|\b(liga|ativa) (o )?(modo )?ingles\b|\blet'?s (practice|speak) english\b")
DESLIGAR = re.compile(r"\b(chega|para|parar|sai|sair|desliga|desativa) (de |do |o )?(modo )?ingles\b|\bvolta (pro|para o) portugues\b|\bfala em portugues\b|\bmodo portugues\b")


def _padrao():
    return {"ligado": False, "nivel": "iniciante", "palavras": [], "desde": None, "sessoes": 0}


def estado():
    with _trava:
        d = _ler_json(ARQUIVO) or {}
    e = _padrao()
    e.update({k: v for k, v in d.items() if k in e})
    if e["nivel"] not in NIVEIS:
        e["nivel"] = "iniciante"
    if not isinstance(e["palavras"], list):
        e["palavras"] = []
    return e


def _gravar(e):
    with _trava:
        _gravar_json(ARQUIVO, e)


def ligado():
    return bool(estado()["ligado"])


def definir(ligar):
    e = estado()
    e["ligado"] = bool(ligar)
    if ligar:
        e["desde"] = time.time()
        e["sessoes"] = int(e.get("sessoes") or 0) + 1
    _gravar(e)
    return e


def definir_nivel(nivel):
    e = estado()
    if nivel in NIVEIS:
        e["nivel"] = nivel
        _gravar(e)
    return e


def anotar_palavra(palavra, significado="", exemplo="", errou=True):
    """Guarda (ou reforça) uma palavra/expressão que ele não sabia ou errou."""
    palavra = " ".join(str(palavra or "").split())[:60]
    if not palavra:
        raise ValueError("palavra vazia")
    e = estado()
    chave = palavra.lower()
    for p in e["palavras"]:
        if p.get("palavra", "").lower() == chave:
            p["vezes"] = int(p.get("vezes") or 1) + (1 if errou else 0)
            if significado:
                p["significado"] = str(significado)[:120]
            if exemplo:
                p["exemplo"] = str(exemplo)[:160]
            p["ultima"] = time.time()
            break
    else:
        e["palavras"].append({"palavra": palavra, "significado": str(significado)[:120], "exemplo": str(exemplo)[:160],
                              "vezes": 1, "criada": time.time(), "ultima": time.time()})
    e["palavras"] = e["palavras"][-300:]
    _gravar(e)
    return {"ok": True, "total": len(e["palavras"])}


def para_revisar(n=3):
    """Palavras para trazer de volta: as mais erradas e as que não aparecem há mais tempo."""
    ps = estado()["palavras"]
    ps = sorted(ps, key=lambda p: (-int(p.get("vezes") or 1), p.get("ultima") or 0))
    return ps[:n]


def frase_de_comando(texto_norm):
    """'ligar' / 'desligar' se a frase (já normalizada, sem acento) pede isso; senão None."""
    if DESLIGAR.search(texto_norm):
        return "desligar"
    if LIGAR.search(texto_norm):
        return "ligar"
    return None


def abertura():
    rev = para_revisar(1)
    base = random.choice([
        "Let's go! Vamos treinar. I'll speak English, and if you don't understand, just say 'não entendi'. So... how was your day?",
        "Bora! I'm going to talk in English, okay? Se ficar difícil, é só falar. First question: what did you eat today?",
        "Yes! English time. Fala comigo do seu jeito, eu ajudo. Tell me: what are you doing right now?",
    ])
    if rev:
        base += " Ah, and remember '%s'? Try to use it today." % rev[0]["palavra"]
    return base


def bloco_prompt():
    """Instruções extras para a IA quando o modo inglês está ligado."""
    e = estado()
    rev = ", ".join(p["palavra"] for p in para_revisar(5)) or "nenhuma ainda"
    return (
        "\nMODO PROFESSORA DE INGLÊS LIGADO (nível do aluno: %s).\n"
        "- Fale PRIMEIRO em inglês simples, frases curtas e palavras comuns (ele está aprendendo).\n"
        "- Se ele disser 'não entendi', 'what?', 'como assim', ficar confuso ou responder em português: repita a ideia em "
        "português, de forma curta, e depois convide a tentar em inglês de novo.\n"
        "- Se ele errar o inglês: elogie a tentativa, mostre o jeito certo em uma frase ('A gente fala \"I went\", não \"I go "
        "yesterday\"') e peça para ele repetir. Sem aula longa.\n"
        "- Se ele perguntar o que significa uma palavra: explique em português, dê 1 exemplo em inglês e peça para ele usar "
        "numa frase. Chame ingles_anotar_palavra para guardar a palavra.\n"
        "- Mantenha a conversa viva: termine com uma pergunta fácil em inglês.\n"
        "- Palavras que ele já errou (traga de volta de vez em quando): %s.\n"
        "- Mesmo no modo inglês, pedidos de ação (timer, agenda, música) continuam funcionando normalmente.\n"
    ) % (e["nivel"], rev)
