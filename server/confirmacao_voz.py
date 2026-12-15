"""Confirmação FALADA para ações perigosas pedidas à Íris — RANNOV CONTROL v11.

Hoje só existe uma: fechar/forçar o fechamento de um programa.

Como funciona (nada é fechado sem um "sim" do próprio usuário):
  1. A Íris (IA) chama a ferramenta programa_fechar_pedir. Ela NÃO fecha nada: só valida o
     programa (não pode ser protegido) e guarda um pedido pendente de USO ÚNICO, preso à mesma
     conversa (sessão do painel logado ou o microfone do PC) e que vale por 20 s.
  2. A Íris pergunta "tem certeza?".
  3. A PRÓXIMA frase do usuário nessa mesma conversa é lida aqui, no servidor, sem IA:
       "sim / pode / confirmo / fecha"  -> fecha (mesmo código do botão do painel) e registra no log
       "não / cancela / deixa"           -> cancela e registra
       qualquer outra coisa              -> cancela (o pedido não fica "pendurado") e segue para a Íris
     Depois de 20 s o pedido expira sozinho.
Não existe ferramenta da IA para confirmar: a IA não consegue dizer "sim" no lugar do usuário.
Desligar, reiniciar e suspender o PC continuam SÓ pelo botão de segurar do painel.
"""
import re
import threading
import time
import unicodedata

import psutil

from server import eventos, programas
from server.registro import registrar

VALIDADE_S = 20
_trava = threading.Lock()
_pendentes = {}            # conversa -> pedido

_SIM = {"sim", "pode", "pode sim", "sim pode", "confirmo", "confirma", "confirmado", "isso", "isso mesmo", "fecha",
        "pode fechar", "sim fecha", "sim pode fechar", "fecha sim", "claro", "com certeza", "tenho", "tenho certeza",
        "sim tenho certeza", "manda", "manda bala", "vai", "pode ir", "afirmativo", "positivo", "uhum", "aham",
        "sim por favor", "forca", "pode forcar", "sim forca", "encerra", "pode encerrar", "mata", "pode matar"}
_NAO = {"nao", "nao fecha", "cancela", "cancelar", "deixa", "deixa quieto", "deixa pra la", "esquece", "negativo",
        "nao precisa", "melhor nao", "para", "pare", "nao quero", "nao obrigado", "agora nao", "espera"}
_NOMES = ("iris", "luther", "lutero", "luter", "ei", "hey", "oi", "ok")


def _norm(texto):
    t = unicodedata.normalize("NFD", str(texto or "").lower())
    t = "".join(c for c in t if unicodedata.category(c) != "Mn")
    t = re.sub(r"[^a-z0-9 ]+", " ", t)
    return " ".join(p for p in t.split() if p not in _NOMES)


def resposta_tipo(texto):
    """'sim', 'nao' ou None."""
    t = _norm(texto)
    if t in _SIM:
        return "sim"
    if t in _NAO or t.startswith("nao "):
        return "nao"
    if t.startswith("sim ") and len(t.split()) <= 4:
        return "sim"
    return None


def pedir(conversa, acao, pid, criado, nome, origem="", ip=""):
    """Guarda o pedido pendente (substitui um anterior da mesma conversa)."""
    if acao not in ("fechar", "forcar"):
        raise ValueError("ação inválida")
    with _trava:
        _pendentes[conversa] = {"acao": acao, "pid": pid, "criado": criado, "nome": nome,
                                "expira": time.time() + VALIDADE_S, "origem": origem, "ip": ip}
    registrar("luther_fechar_pedido", ip, "[%s] %s %s (pid %s) — aguardando 'sim' falado/escrito em %d s"
              % (origem, acao, nome, pid, VALIDADE_S), "pendente")


def pendente(conversa):
    with _trava:
        p = _pendentes.get(conversa)
        if p and p["expira"] < time.time():
            _pendentes.pop(conversa, None)
            registrar("luther_fechar_expirou", p["ip"], "[%s] %s (pid %s)" % (p["origem"], p["nome"], p["pid"]), "expirou")
            return None
        return dict(p) if p else None


def cancelar_tudo():
    with _trava:
        _pendentes.clear()


def _executar(p, ip):
    from server.configuracao import ler_painel
    if not ler_painel()["fechar_programas_habilitado"]:
        registrar("programa_recusado", ip, "%s pid=%s: desativado nas Configurações" % (p["acao"], p["pid"]), "recusado")
        return "Não fechei: fechar programas está desativado em Configurações, Painel."
    try:
        nome, como = programas.fechar(p["pid"], p["criado"], p["acao"] == "forcar")
    except programas.ErroProg as e:
        registrar("programa_recusado", ip, "%s pid=%s: %s (confirmado por voz)" % (p["acao"], p["pid"], e.mensagem), "recusado")
        return "Não consegui: %s." % e.mensagem.rstrip(".")
    except psutil.AccessDenied:
        registrar("programa_falhou", ip, "%s pid=%s (confirmado por voz)" % (p["acao"], p["pid"]), "acesso_negado")
        return "O Windows negou acesso a esse programa."
    except psutil.NoSuchProcess:
        nome, como = p["nome"], "janela"
    except psutil.TimeoutExpired:
        registrar("programa_falhou", ip, "%s pid=%s (confirmado por voz)" % (p["acao"], p["pid"]), "nao_fechou")
        return "O %s não fechou a tempo." % p["nome"]
    registrar("programa_fechado", ip, "%s (pid %s) via %s — confirmado por %s" % (nome, p["pid"], p["acao"], p["origem"] or "Íris"), como)
    eventos.sucesso()
    return {"janela": "Pronto, fechei o %s.", "encerrado": "O %s não respondeu, então encerrei.",
            "forcado": "Pronto, forcei o fechamento do %s."}[como] % p["nome"]


def resolver(conversa, texto, ip=""):
    """Chamado no começo de cada pedido à Íris. Se havia confirmação pendente nesta conversa:
    devolve (resposta, ferramenta) quando a frase foi sim/não; devolve None quando não havia nada
    pendente OU a frase era outro assunto (aí o pedido é cancelado e o texto segue para a IA)."""
    p = pendente(conversa)
    if p is None:
        return None
    with _trava:
        if _pendentes.get(conversa, {}).get("expira") != p["expira"]:
            return None                       # outro pedido usou/trocou (uso único)
        _pendentes.pop(conversa, None)
    tipo = resposta_tipo(texto)
    ip = ip or p["ip"]
    if tipo == "sim":
        return _executar(p, ip), "programa_fechar_confirmado"
    motivo = "usuário disse não" if tipo == "nao" else "usuário mudou de assunto"
    registrar("luther_fechar_cancelado", ip, "[%s] %s (pid %s): %s" % (p["origem"], p["nome"], p["pid"], motivo), "cancelado")
    if tipo == "nao":
        return "Tá bom, não fechei o %s." % p["nome"], "programa_fechar_cancelado"
    return None
