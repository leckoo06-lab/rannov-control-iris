"""Confirmações de uso único (nonce) para ações destrutivas ou sensíveis.

Cada nonce vale uma vez, por 30 s, só para a sessão que o pediu e só para o
"escopo" exato (ex.: "fechar:forcar:1234:1732291200.5" ou "painel:energia_habilitada:true").
"""
import secrets
import threading
import time

VALIDADE = 30
MAX_POR_SESSAO = 10
_trava = threading.Lock()
_itens = {}   # nonce -> (escopo, sessao, expira)


def gerar(escopo, sessao):
    agora = time.time()
    with _trava:
        for n in [n for n, (_, _, exp) in _itens.items() if exp < agora]:
            _itens.pop(n, None)
        da_sessao = [n for n, (_, s, _) in _itens.items() if s == sessao]
        for n in da_sessao[:-(MAX_POR_SESSAO - 1)]:
            _itens.pop(n, None)
        nonce = secrets.token_urlsafe(24)
        _itens[nonce] = (escopo, sessao, agora + VALIDADE)
    return {"nonce": nonce, "validade_s": VALIDADE}


def consumir(nonce, escopo, sessao):
    """Devolve None se válido; senão o motivo. O nonce é descartado em qualquer caso."""
    with _trava:
        dados = _itens.pop(nonce, None) if isinstance(nonce, str) else None
    if dados is None:
        return "Confirmação inválida ou já usada. Tente de novo."
    n_escopo, n_sessao, expira = dados
    if expira < time.time():
        return "Confirmação expirada. Tente de novo."
    if n_sessao != sessao or n_escopo != escopo:
        return "Confirmação não corresponde a esta ação."
    return None
