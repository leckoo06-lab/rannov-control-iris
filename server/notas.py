"""Notas de voz — RANNOV CONTROL v12. "Íris, anota: comprar parafuso 4,2" vira uma nota.

Guardadas só no PC em dados/notas.json (texto; o áudio não é gravado). Sem senhas/cartões:
texto que pareça segredo é recusado.
"""
import os
import re
import secrets
import threading
import time
import unicodedata

from server.configuracao import _ler_json, _gravar_json
from server.plataforma import PASTA_DADOS

ARQUIVO = os.path.join(PASTA_DADOS, "notas.json")
MAX_NOTAS, MAX_LETRAS = 500, 1000
_SEGREDO = re.compile(r"(senha|password|\bpin\b|cvv|api[_ -]?key|token|\b\d{4}[ .-]?\d{4}[ .-]?\d{4}[ .-]?\d{4}\b)", re.I)
_trava = threading.Lock()


class NotaErro(ValueError):
    pass


def _norm(t):
    return "".join(c for c in unicodedata.normalize("NFD", str(t or "").lower()) if unicodedata.category(c) != "Mn")


def _ler():
    d = _ler_json(ARQUIVO) or {}
    return d.get("notas") if isinstance(d.get("notas"), list) else []


def criar(texto, origem="voz"):
    t = " ".join(str(texto or "").split())[:MAX_LETRAS]
    if not t:
        raise NotaErro("A nota está vazia")
    if _SEGREDO.search(t):
        raise NotaErro("Não guardo senhas, códigos ou números de cartão em notas")
    n = {"id": secrets.token_hex(3), "texto": t, "quando": time.time(), "origem": str(origem)[:20]}
    with _trava:
        notas = _ler()
        notas.append(n)
        _gravar_json(ARQUIVO, {"notas": notas[-MAX_NOTAS:]})
    return n


def listar(busca=None, n=20):
    notas = _ler()
    if busca:
        b = _norm(busca)
        notas = [x for x in notas if b in _norm(x.get("texto"))]
    return list(reversed(notas))[:max(1, min(int(n or 20), 100))]


def apagar(iid=None, trecho=None):
    with _trava:
        notas = _ler()
        if iid:
            alvo = [x for x in notas if x.get("id") == iid]
        else:
            b = _norm(trecho)
            alvo = [x for x in notas if b and b in _norm(x.get("texto"))]
            if len(alvo) > 1:
                raise NotaErro("Achei %d notas com esse trecho; diga qual (id)" % len(alvo))
        if not alvo:
            raise KeyError(iid or trecho)
        _gravar_json(ARQUIVO, {"notas": [x for x in notas if x not in alvo]})
        return alvo[0]
