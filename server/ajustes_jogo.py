"""Ajustes reais para jogar: plano de energia do Windows, prioridade de processo e "Modo jogo".

Nada aqui "libera VRAM" ou faz mágica: são só configurações que o próprio
Windows oferece (powercfg e a prioridade do processo). Tempo real nunca é usado.
"""
import re
import threading

import psutil

from server import programas
from server.plataforma import E_WINDOWS, SIMULAR, executar

RE_PLANO = re.compile(r"([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})\s+\((.+)\)\s*(\*)?\s*$")
ALTO_DESEMPENHO = ("8c5e7fda-e8bf-4a96-9a85-a6e23a8c635c", "e9a42b02-d5df-448d-aa00-03f14749eb61")  # alto / desempenho máximo

PRIORIDADES = ["normal", "acima", "alta"]           # o que o painel pode escolher
ROTULOS = {"baixa": "Baixa", "abaixo": "Abaixo do normal", "normal": "Normal", "acima": "Acima do normal",
           "alta": "Alta", "tempo_real": "Tempo real"}


class ErroAjuste(Exception):
    def __init__(self, status, mensagem):
        super().__init__(mensagem)
        self.status = status
        self.mensagem = mensagem


_trava = threading.Lock()
_sim = {"planos": [("381b4222-f694-41f0-9685-ff5bb260df2e", "Equilibrado"),
                   ("8c5e7fda-e8bf-4a96-9a85-a6e23a8c635c", "Alto desempenho"),
                   ("a1841308-3541-4fab-bc81-f71556f20b4a", "Economia de energia")],
        "ativo": "381b4222-f694-41f0-9685-ff5bb260df2e", "prioridade": {}}
_modo = {"ativo": False}


# ---------------------------------------------------------------- planos de energia
def suporte_planos():
    return E_WINDOWS or SIMULAR


def planos():
    """[{guid, nome, ativo}] lidos do `powercfg /list`."""
    if not E_WINDOWS:
        if SIMULAR:
            with _trava:
                return [{"guid": g, "nome": n, "ativo": g == _sim["ativo"]} for g, n in _sim["planos"]]
        return []
    try:
        r = executar(["powercfg", "/list"], timeout=6, encoding="oem")
    except (OSError, ValueError):
        return []
    saida = []
    for linha in (r.stdout or "").splitlines():
        m = RE_PLANO.search(linha.strip())
        if m:
            saida.append({"guid": m.group(1).lower(), "nome": m.group(2).strip()[:60], "ativo": bool(m.group(3))})
    return saida


def definir_plano(guid):
    if not isinstance(guid, str) or not re.match(r"^[0-9a-f-]{36}$", guid.lower()):
        raise ErroAjuste(400, "Plano inválido")
    guid = guid.lower()
    lista = planos()
    alvo = next((p for p in lista if p["guid"] == guid), None)
    if alvo is None:
        raise ErroAjuste(404, "Esse plano não existe neste PC")
    if E_WINDOWS:
        r = executar(["powercfg", "/setactive", guid], timeout=8, encoding="oem")
        if r.returncode != 0:
            raise ErroAjuste(500, "O Windows recusou a troca de plano")
    elif SIMULAR:
        with _trava:
            _sim["ativo"] = guid
    else:
        raise ErroAjuste(503, "Planos de energia só existem no Windows")
    return alvo["nome"]


# ---------------------------------------------------------------- prioridade
def _classes():
    if E_WINDOWS:
        return {"baixa": psutil.IDLE_PRIORITY_CLASS, "abaixo": psutil.BELOW_NORMAL_PRIORITY_CLASS,
                "normal": psutil.NORMAL_PRIORITY_CLASS, "acima": psutil.ABOVE_NORMAL_PRIORITY_CLASS,
                "alta": psutil.HIGH_PRIORITY_CLASS, "tempo_real": psutil.REALTIME_PRIORITY_CLASS}
    return {}


def ler_prioridade(proc):
    if not E_WINDOWS:
        with _trava:
            return _sim["prioridade"].get((proc.pid, round(proc.create_time(), 3)), "normal") if SIMULAR else None
    try:
        valor = proc.nice()
    except psutil.Error:
        return None
    return next((k for k, v in _classes().items() if v == valor), None)


def definir_prioridade(pid, criado, nivel):
    if nivel not in PRIORIDADES:
        raise ErroAjuste(400, "Prioridade inválida (use Normal, Acima do normal ou Alta)")
    try:
        proc = programas.alvo(pid, criado)
    except programas.ErroProg as e:
        raise ErroAjuste(e.status, e.mensagem)
    anterior = ler_prioridade(proc)
    if E_WINDOWS:
        try:
            proc.nice(_classes()[nivel])
        except psutil.AccessDenied:
            raise ErroAjuste(403, "O Windows negou acesso a esse processo (alguns jogos com anti-cheat bloqueiam)")
        except psutil.NoSuchProcess:
            raise ErroAjuste(404, "Esse programa já foi fechado")
    elif SIMULAR:
        with _trava:
            _sim["prioridade"][(proc.pid, round(proc.create_time(), 3))] = nivel
    else:
        raise ErroAjuste(503, "Prioridade só pode ser alterada no Windows")
    return proc.name(), anterior


# ---------------------------------------------------------------- modo jogo
def estado_modo():
    with _trava:
        return dict(_modo)


def ativar_modo(pid, criado):
    """Plano Alto desempenho (se existir neste PC) + prioridade Alta no jogo. Guarda o estado anterior."""
    if estado_modo().get("ativo"):
        raise ErroAjuste(409, "O Modo jogo já está ativo")
    feito = []
    lista = planos()
    ativo = next((p for p in lista if p["ativo"]), None)
    alto = next((p for g in ALTO_DESEMPENHO for p in lista if p["guid"] == g), None)
    nome, prio_ant = definir_prioridade(pid, criado, "alta")
    feito.append("prioridade Alta em %s" % nome)
    plano_ant = None
    if alto and ativo and alto["guid"] != ativo["guid"]:
        definir_plano(alto["guid"])
        plano_ant = ativo
        feito.append("plano %s" % alto["nome"])
    elif alto:
        feito.append("plano %s (já estava ativo)" % alto["nome"])
    else:
        feito.append("plano Alto desempenho não existe neste PC (mantido)")
    with _trava:
        _modo.clear()
        _modo.update(ativo=True, pid=pid, criado=criado, nome=nome,
                     prioridade_anterior=prio_ant if prio_ant in PRIORIDADES else "normal",
                     plano_anterior=plano_ant)
    return feito


def reverter_modo():
    estado = estado_modo()
    if not estado.get("ativo"):
        raise ErroAjuste(409, "O Modo jogo não está ativo")
    feito = []
    try:
        definir_prioridade(estado["pid"], estado["criado"], estado["prioridade_anterior"])
        feito.append("prioridade %s em %s" % (ROTULOS[estado["prioridade_anterior"]], estado["nome"]))
    except ErroAjuste as e:
        feito.append("prioridade não restaurada (%s)" % e.mensagem)
    if estado.get("plano_anterior"):
        try:
            definir_plano(estado["plano_anterior"]["guid"])
            feito.append("plano %s" % estado["plano_anterior"]["nome"])
        except ErroAjuste as e:
            feito.append("plano não restaurado (%s)" % e.mensagem)
    with _trava:
        _modo.clear()
        _modo.update(ativo=False)
    return feito
