"""Agenda (eventos e tarefas) — RANNOV CONTROL v7.

Guardada só no PC, em config/agenda.json. Módulo genérico: nada pessoal aqui.
Formato de cada item:
  {"id", "tipo": "evento"|"tarefa", "titulo", "data": "AAAA-MM-DD", "hora": "HH:MM"|None,
   "notas", "lembrete_min": None|0..10080, "repetir": "nao"|"diario"|"semanal",
   "feito": bool, "feitos": ["AAAA-MM-DD", ...] (tarefas repetidas), "criado", "atualizado"}
Alarmes disparados ficam em "alarmes": {"<id>@<data>": {"estado": "tocando"|"soneca"|"dispensado", ...}}
para não tocar de novo depois de reiniciar o servidor.
"""
import os
import re
import secrets
import threading
import time
from datetime import date, datetime, timedelta

from server.configuracao import _ler_json, _gravar_json
from server.plataforma import PASTA_CONFIG

ARQUIVO = os.path.join(PASTA_CONFIG, "agenda.json")
MAX_ITENS = 2000
MAX_TITULO, MAX_NOTAS = 120, 1000
REPETICOES = ("nao", "diario", "semanal")
TIPOS = ("evento", "tarefa")
_trava = threading.RLock()
_RE_DATA = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_RE_HORA = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


class AgendaErro(ValueError):
    pass


def _ler():
    d = _ler_json(ARQUIVO) or {}
    itens = d.get("itens") if isinstance(d.get("itens"), list) else []
    alarmes = d.get("alarmes") if isinstance(d.get("alarmes"), dict) else {}
    return {"itens": [i for i in itens if isinstance(i, dict) and i.get("id")], "alarmes": alarmes}


def _gravar(d):
    # mantém só alarmes dos últimos 3 dias (o arquivo não cresce para sempre)
    limite = (date.today() - timedelta(days=3)).isoformat()
    d["alarmes"] = {k: v for k, v in d["alarmes"].items() if k.rsplit("@", 1)[-1] >= limite}
    _gravar_json(ARQUIVO, d)


def _data(v, campo="data"):
    if not isinstance(v, str) or not _RE_DATA.match(v):
        raise AgendaErro("%s inválida (use AAAA-MM-DD)" % campo)
    try:
        return date.fromisoformat(v)
    except ValueError:
        raise AgendaErro("%s inválida" % campo)


def validar(dados, atual=None):
    """Devolve um item limpo (sem id/datas de controle). AgendaErro se inválido."""
    if not isinstance(dados, dict):
        raise AgendaErro("JSON inválido")
    base = dict(atual or {})
    base.update({k: v for k, v in dados.items() if k in ("tipo", "titulo", "data", "hora", "notas", "lembrete_min", "repetir", "feito")})
    tipo = base.get("tipo", "evento")
    if tipo not in TIPOS:
        raise AgendaErro("tipo deve ser evento ou tarefa")
    titulo = base.get("titulo")
    if not isinstance(titulo, str) or not titulo.strip():
        raise AgendaErro("Escreva um título")
    titulo = " ".join(titulo.split())[:MAX_TITULO]
    _data(base.get("data"))
    hora = base.get("hora") or None
    if hora is not None and (not isinstance(hora, str) or not _RE_HORA.match(hora)):
        raise AgendaErro("hora inválida (use HH:MM)")
    notas = base.get("notas") or ""
    if not isinstance(notas, str):
        raise AgendaErro("notas inválidas")
    lembrete = base.get("lembrete_min")
    if lembrete in ("", None):
        lembrete = None
    elif isinstance(lembrete, bool) or not isinstance(lembrete, int) or not 0 <= lembrete <= 10080:
        raise AgendaErro("lembrete deve ser de 0 a 10080 minutos antes")
    if lembrete is not None and hora is None:
        raise AgendaErro("Para ter lembrete, escolha uma hora")
    repetir = base.get("repetir") or "nao"
    if repetir not in REPETICOES:
        raise AgendaErro("repetir deve ser nao, diario ou semanal")
    feito = base.get("feito", False)
    if not isinstance(feito, bool):
        raise AgendaErro("feito deve ser true ou false")
    return {"tipo": tipo, "titulo": titulo, "data": base["data"], "hora": hora, "notas": notas.strip()[:MAX_NOTAS],
            "lembrete_min": lembrete, "repetir": repetir, "feito": feito if tipo == "tarefa" else False}


def criar(dados):
    item = validar(dados)
    agora = time.time()
    item.update({"id": secrets.token_hex(6), "feitos": [], "criado": agora, "atualizado": agora})
    with _trava:
        d = _ler()
        if len(d["itens"]) >= MAX_ITENS:
            raise AgendaErro("Agenda cheia (%d itens). Apague itens antigos." % MAX_ITENS)
        d["itens"].append(item)
        _gravar(d)
    return item


def obter(iid):
    with _trava:
        return next((i for i in _ler()["itens"] if i.get("id") == iid), None)


def editar(iid, dados):
    with _trava:
        d = _ler()
        for n, i in enumerate(d["itens"]):
            if i.get("id") == iid:
                novo = validar(dados, i)
                mudou_hora = (novo["data"], novo["hora"], novo["lembrete_min"], novo["repetir"]) != (i.get("data"), i.get("hora"), i.get("lembrete_min"), i.get("repetir"))
                i.update(novo)
                i["atualizado"] = time.time()
                if mudou_hora:     # novo horário = pode tocar de novo
                    d["alarmes"] = {k: v for k, v in d["alarmes"].items() if not k.startswith(iid + "@")}
                d["itens"][n] = i
                _gravar(d)
                return i
    raise KeyError(iid)


def apagar(iid):
    with _trava:
        d = _ler()
        antes = len(d["itens"])
        d["itens"] = [i for i in d["itens"] if i.get("id") != iid]
        if len(d["itens"]) == antes:
            raise KeyError(iid)
        d["alarmes"] = {k: v for k, v in d["alarmes"].items() if not k.startswith(iid + "@")}
        _gravar(d)


def marcar_feito(iid, feito, dia=None):
    """Tarefa simples: campo feito. Tarefa repetida: feito só naquele dia."""
    if not isinstance(feito, bool):
        raise AgendaErro("feito deve ser true ou false")
    with _trava:
        d = _ler()
        for i in d["itens"]:
            if i.get("id") == iid:
                if i.get("tipo") != "tarefa":
                    raise AgendaErro("Só tarefas podem ser marcadas como feitas")
                if i.get("repetir", "nao") != "nao":
                    dia = _data(dia or date.today().isoformat(), "dia").isoformat()
                    feitos = set(i.get("feitos") or [])
                    (feitos.add if feito else feitos.discard)(dia)
                    i["feitos"] = sorted(feitos)[-400:]
                else:
                    i["feito"] = feito
                i["atualizado"] = time.time()
                _gravar(d)
                return i
    raise KeyError(iid)


# ---------------------------------------------------------------- ocorrências
def _ocorre_em(item, dia):
    inicio = date.fromisoformat(item["data"])
    if dia < inicio:
        return False
    rep = item.get("repetir", "nao")
    if rep == "diario":
        return True
    if rep == "semanal":
        return (dia - inicio).days % 7 == 0
    return dia == inicio


def ocorrencias(de, ate, itens=None):
    """Lista de ocorrências entre as datas (inclusive), ordenadas por dia/hora."""
    de, ate = _data(de, "de"), _data(ate, "ate")
    if ate < de or (ate - de).days > 62:
        raise AgendaErro("Intervalo inválido (máximo 62 dias)")
    if itens is None:
        with _trava:
            itens = _ler()["itens"]
    saida = []
    dia = de
    while dia <= ate:
        for i in itens:
            try:
                if _ocorre_em(i, dia):
                    feito = (dia.isoformat() in (i.get("feitos") or [])) if i.get("repetir", "nao") != "nao" else bool(i.get("feito"))
                    saida.append(dict(publico(i), dia=dia.isoformat(), feito=feito if i.get("tipo") == "tarefa" else False))
            except (KeyError, ValueError):
                continue
        dia += timedelta(days=1)
    saida.sort(key=lambda o: (o["dia"], o["hora"] or "99:99", o["titulo"].lower()))
    return saida


def publico(i):
    return {k: i.get(k) for k in ("id", "tipo", "titulo", "data", "hora", "notas", "lembrete_min", "repetir", "feito")}


def listar():
    with _trava:
        return [publico(i) for i in _ler()["itens"]]


def buscar(texto):
    """Itens cujo título contém o texto (sem acentos/maiúsculas) — usado pelo assistente."""
    import unicodedata
    def norm(t):
        return "".join(c for c in unicodedata.normalize("NFD", str(t).lower()) if unicodedata.category(c) != "Mn")
    alvo = norm(texto).strip()
    return [publico(i) for i in listar_bruto() if alvo and alvo in norm(i.get("titulo", ""))]


def listar_bruto():
    with _trava:
        return _ler()["itens"]


# ---------------------------------------------------------------- lembretes
def _quando_lembra(item, dia):
    h, m = map(int, item["hora"].split(":"))
    return datetime(dia.year, dia.month, dia.day, h, m) - timedelta(minutes=item["lembrete_min"] or 0)


def lembretes_vencidos(agora=None, janela_min=15):
    """Lembretes que devem tocar agora: horário já passou (até `janela_min` atrás) e ainda
    não tocaram; ou soneca vencida. Marca como 'tocando' e devolve a lista."""
    agora = agora or datetime.now()
    novos = []
    with _trava:
        d = _ler()
        mudou = False
        hoje = agora.date()
        for item in d["itens"]:
            if item.get("lembrete_min") is None or not item.get("hora"):
                continue
            for dia in (hoje - timedelta(days=1), hoje, hoje + timedelta(days=1), hoje + timedelta(days=7)):
                try:
                    if not _ocorre_em(item, dia):
                        continue
                    quando = _quando_lembra(item, dia)
                except (KeyError, ValueError):
                    continue
                if not (agora - timedelta(minutes=janela_min) <= quando <= agora):
                    continue
                chave = "%s@%s" % (item["id"], dia.isoformat())
                if chave in d["alarmes"]:
                    continue
                if item.get("tipo") == "tarefa" and (item.get("feito") or dia.isoformat() in (item.get("feitos") or [])):
                    continue
                d["alarmes"][chave] = {"estado": "tocando", "desde": time.time()}
                novos.append(_alarme_publico(chave, item, dia))
                mudou = True
        for chave, a in d["alarmes"].items():
            if a.get("estado") == "soneca" and a.get("ate", 0) <= agora.timestamp():
                item = next((i for i in d["itens"] if i["id"] == chave.rsplit("@", 1)[0]), None)
                if item:
                    a.update({"estado": "tocando", "desde": time.time()})
                    novos.append(_alarme_publico(chave, item, date.fromisoformat(chave.rsplit("@", 1)[1])))
                    mudou = True
        if mudou:
            _gravar(d)
    return novos


def _alarme_publico(chave, item, dia):
    return {"chave": chave, "id": item["id"], "titulo": item["titulo"], "tipo": item.get("tipo"), "dia": dia.isoformat(),
            "hora": item.get("hora"), "notas": (item.get("notas") or "")[:200], "lembrete_min": item.get("lembrete_min")}


def alarmes_tocando():
    with _trava:
        d = _ler()
        saida = []
        for chave, a in d["alarmes"].items():
            if a.get("estado") != "tocando":
                continue
            item = next((i for i in d["itens"] if i["id"] == chave.rsplit("@", 1)[0]), None)
            if item:
                saida.append(dict(_alarme_publico(chave, item, date.fromisoformat(chave.rsplit("@", 1)[1])), desde=a.get("desde")))
        return saida


def responder_alarme(chave, acao, minutos=10):
    """acao: dispensar | soneca (minutos 1..60)."""
    if acao not in ("dispensar", "soneca"):
        raise AgendaErro("ação inválida")
    if acao == "soneca" and (isinstance(minutos, bool) or not isinstance(minutos, int) or not 1 <= minutos <= 60):
        raise AgendaErro("soneca de 1 a 60 minutos")
    with _trava:
        d = _ler()
        a = d["alarmes"].get(chave) if isinstance(chave, str) else None
        if a is None:
            raise KeyError(chave)
        if acao == "dispensar":
            d["alarmes"][chave] = {"estado": "dispensado", "quando": time.time()}
        else:
            d["alarmes"][chave] = {"estado": "soneca", "ate": time.time() + minutos * 60}
        _gravar(d)
