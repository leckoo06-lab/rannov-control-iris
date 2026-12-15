"""Despertadores recorrentes, lembretes fixos e timers — RANNOV CONTROL v12.

Guardado só no PC em dados/despertador.json. Tocam pelo MESMO caminho dos alarmes da agenda
(server/alarmes.py): alarme grande em todos os painéis, som/aviso/fala no PC, "para"/"soneca" por voz
e botões SONECA/DISPENSAR.
  * Despertador/lembrete: hora(s) + dias da semana (0 = segunda ... 6 = domingo).
    tipo "alarme" toca sempre; tipo "lembrete" não toca no modo DORMIR.
  * Lembretes fixos (criados na 1ª vez, dá para desligar no painel): lixo seg/qua/sex 18:30
    (o caminhão passa entre 19h e 22h), louça 21:00, água 10:00 e 15:00.
  * Timer: dispara uma vez daqui a N segundos (até 24 h).
Chaves: "d@<id>@<AAAA-MM-DD>T<HH:MM>" (despertador) e "t@<id>" (timer).
"""
import os
import re
import secrets
import threading
import time
from datetime import datetime, timedelta

from server.configuracao import _ler_json, _gravar_json
from server.plataforma import PASTA_DADOS

ARQUIVO = os.path.join(PASTA_DADOS, "despertador.json")
MAX_ITENS, MAX_TIMERS, MAX_ROTULO = 60, 20, 80
JANELA_MIN = 15                       # se o PC estava desligado na hora, toca até 15 min depois
DIAS_NOMES = ["seg", "ter", "qua", "qui", "sex", "sab", "dom"]
DIAS_LONGOS = {"segunda": 0, "terca": 1, "quarta": 2, "quinta": 3, "sexta": 4, "sabado": 5, "domingo": 6}
_RE_HORA = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
_trava = threading.RLock()
FIXOS = [
    {"fixo": "lixo", "rotulo": "Colocar o lixo pra fora", "horas": ["18:30"], "dias": [0, 2, 4], "tipo": "lembrete",
     "notas": "O caminhão passa entre 19h e 22h."},
    {"fixo": "louca", "rotulo": "Lavar a louça", "horas": ["21:00"], "dias": [0, 1, 2, 3, 4, 5, 6], "tipo": "lembrete", "notas": ""},
    {"fixo": "agua", "rotulo": "Beber água", "horas": ["10:00", "15:00"], "dias": [0, 1, 2, 3, 4, 5, 6], "tipo": "lembrete", "notas": ""},
]


class DespertadorErro(ValueError):
    pass


def _novo_id():
    return secrets.token_hex(4)


def _ler():
    d = _ler_json(ARQUIVO)
    if d is None:
        d = {"itens": [dict(f, id=_novo_id(), ligado=True, criado=time.time()) for f in FIXOS], "timers": [], "estado": {}}
        _gravar_json(ARQUIVO, d)
    for k, padrao in (("itens", []), ("timers", []), ("estado", {})):
        if not isinstance(d.get(k), type(padrao)):
            d[k] = padrao
    return d


def _gravar(d):
    _gravar_json(ARQUIVO, d)


# ---------------------------------------------------------------- validação
def ler_dias(v):
    """[0,2,4] | "seg,qua,sex" | "todos" | "uteis" | "fim de semana" -> lista ordenada."""
    if isinstance(v, list):
        if not v or not all(isinstance(x, int) and not isinstance(x, bool) and 0 <= x <= 6 for x in v):
            raise DespertadorErro("dias: números de 0 (segunda) a 6 (domingo)")
        return sorted(set(v))
    t = _norm(v)
    if not t or t in ("todos", "todo dia", "todos os dias", "diario", "sempre"):
        return list(range(7))
    if t in ("uteis", "dias uteis", "semana", "de segunda a sexta", "segunda a sexta"):
        return [0, 1, 2, 3, 4]
    if t in ("fim de semana", "fds", "sabado e domingo"):
        return [5, 6]
    dias = set()
    for p in re.split(r"[ ,;/]+", re.sub(r"\be\b", " ", t)):
        if not p:
            continue
        p3 = p[:3]
        if p in DIAS_LONGOS:
            dias.add(DIAS_LONGOS[p])
        elif p3 in DIAS_NOMES:
            dias.add(DIAS_NOMES.index(p3))
        elif p.endswith("feira"):
            continue
        else:
            raise DespertadorErro("dia inválido: %s" % p)
    if not dias:
        raise DespertadorErro("diga os dias (ex.: seg,qua,sex ou todos)")
    return sorted(dias)


def _norm(t):
    import unicodedata
    t = "".join(c for c in unicodedata.normalize("NFD", str(t or "").lower()) if unicodedata.category(c) != "Mn")
    return " ".join(re.sub(r"[^a-z0-9, ]+", " ", t).replace("-", " ").split())


def _horas(v):
    if isinstance(v, str):
        v = [v]
    if not isinstance(v, list) or not 1 <= len(v) <= 6:
        raise DespertadorErro("de 1 a 6 horários")
    saida = []
    for h in v:
        h = str(h).strip()
        if re.fullmatch(r"\d:\d\d", h):
            h = "0" + h
        if not _RE_HORA.match(h):
            raise DespertadorErro("hora inválida (use HH:MM): %s" % h[:8])
        if h not in saida:
            saida.append(h)
    return sorted(saida)


def _rotulo(v):
    r = " ".join(str(v or "").split())[:MAX_ROTULO]
    if not r:
        raise DespertadorErro("dê um nome (ex.: Acordar)")
    return r


def publico_item(i):
    return {"id": i["id"], "rotulo": i["rotulo"], "horas": i["horas"], "dias": i["dias"],
            "dias_texto": dias_texto(i["dias"]), "tipo": i.get("tipo", "alarme"), "ligado": bool(i.get("ligado", True)),
            "fixo": i.get("fixo"), "notas": i.get("notas", "")}


def dias_texto(dias):
    if dias == list(range(7)):
        return "todo dia"
    if dias == [0, 1, 2, 3, 4]:
        return "seg a sex"
    if dias == [5, 6]:
        return "fim de semana"
    return ", ".join(DIAS_NOMES[d] for d in dias)


# ---------------------------------------------------------------- despertadores
def listar():
    with _trava:
        return [publico_item(i) for i in _ler()["itens"]]


def criar(rotulo, horas, dias="todos", tipo="alarme", notas=""):
    if tipo not in ("alarme", "lembrete"):
        raise DespertadorErro("tipo: alarme ou lembrete")
    item = {"id": _novo_id(), "rotulo": _rotulo(rotulo), "horas": _horas(horas), "dias": ler_dias(dias), "tipo": tipo,
            "ligado": True, "notas": str(notas or "")[:200], "criado": time.time(), "fixo": None}
    with _trava:
        d = _ler()
        if len(d["itens"]) >= MAX_ITENS:
            raise DespertadorErro("limite de %d despertadores" % MAX_ITENS)
        d["itens"].append(item)
        _gravar(d)
    return publico_item(item)


def editar(iid, **mud):
    with _trava:
        d = _ler()
        for i in d["itens"]:
            if i["id"] == iid:
                if "rotulo" in mud and mud["rotulo"] is not None:
                    i["rotulo"] = _rotulo(mud["rotulo"])
                if "horas" in mud and mud["horas"] is not None:
                    i["horas"] = _horas(mud["horas"])
                if "dias" in mud and mud["dias"] is not None:
                    i["dias"] = ler_dias(mud["dias"])
                if "ligado" in mud and mud["ligado"] is not None:
                    if not isinstance(mud["ligado"], bool):
                        raise DespertadorErro("ligado: true/false")
                    i["ligado"] = mud["ligado"]
                if "tipo" in mud and mud["tipo"] is not None:
                    if mud["tipo"] not in ("alarme", "lembrete"):
                        raise DespertadorErro("tipo: alarme ou lembrete")
                    i["tipo"] = mud["tipo"]
                _gravar(d)
                return publico_item(i)
    raise KeyError(iid)


def apagar(iid):
    with _trava:
        d = _ler()
        antes = len(d["itens"])
        alvo = next((i for i in d["itens"] if i["id"] == iid), None)
        if alvo is None:
            raise KeyError(iid)
        d["itens"] = [i for i in d["itens"] if i["id"] != iid]
        _gravar(d)
        return publico_item(alvo) if antes else None


def achar(texto):
    """Despertador pelo id ou por parte do nome."""
    alvo = _norm(texto)
    itens = listar()
    for i in itens:
        if i["id"] == str(texto):
            return i
    achados = [i for i in itens if alvo and alvo in _norm(i["rotulo"])]
    return achados[0] if len(achados) == 1 else None


# ---------------------------------------------------------------- timers
def timer_criar(segundos, rotulo="Timer"):
    if isinstance(segundos, bool) or not isinstance(segundos, (int, float)) or not 1 <= segundos <= 86400:
        raise DespertadorErro("timer de 1 segundo a 24 horas")
    t = {"id": _novo_id(), "rotulo": " ".join(str(rotulo or "Timer").split())[:MAX_ROTULO] or "Timer",
         "fim": time.time() + float(segundos), "criado": time.time(), "segundos": int(segundos)}
    with _trava:
        d = _ler()
        if len(d["timers"]) >= MAX_TIMERS:
            raise DespertadorErro("limite de %d timers" % MAX_TIMERS)
        d["timers"].append(t)
        _gravar(d)
    return _timer_publico(t)


def _timer_publico(t):
    return {"id": t["id"], "rotulo": t["rotulo"], "fim": t["fim"], "resta_s": max(0, int(round(t["fim"] - time.time()))),
            "segundos": t.get("segundos")}


def timers():
    with _trava:
        return [_timer_publico(t) for t in sorted(_ler()["timers"], key=lambda t: t["fim"])]


def timer_cancelar(iid=None, rotulo=None):
    with _trava:
        d = _ler()
        alvo = None
        if iid:
            alvo = next((t for t in d["timers"] if t["id"] == iid), None)
        elif rotulo:
            r = _norm(rotulo)
            achados = [t for t in d["timers"] if r and r in _norm(t["rotulo"])]
            alvo = achados[0] if len(achados) == 1 else None
        elif len(d["timers"]) == 1:
            alvo = d["timers"][0]
        if alvo is None:
            raise KeyError(iid or rotulo or "?")
        d["timers"] = [t for t in d["timers"] if t is not alvo]
        _gravar(d)
        return _timer_publico(alvo)


# ---------------------------------------------------------------- tocar
def _publico_toque(chave, titulo, hora, dia, notas, desde, origem):
    return {"chave": chave, "id": chave.split("@")[1], "titulo": titulo, "tipo": "evento", "dia": dia, "hora": hora,
            "notas": notas, "lembrete_min": 0, "desde": desde, "origem": origem}


def verificar(agora=None, modo=None):
    """Chamado a cada 5 s pelo relógio dos alarmes. Devolve os toques NOVOS (já marcados como tocando)
    e a lista de lembretes pulados por causa do modo dormir."""
    agora = agora or datetime.now()
    ts = agora.timestamp()
    novos, pulados = [], []
    with _trava:
        d = _ler()
        mudou = False
        for i in d["itens"]:
            if not i.get("ligado", True):
                continue
            for delta in (1, 0):
                dia = (agora - timedelta(days=delta)).date()
                if dia.weekday() not in i.get("dias", []):
                    continue
                for h in i.get("horas", []):
                    hh, mm = map(int, h.split(":"))
                    quando = datetime(dia.year, dia.month, dia.day, hh, mm)
                    if not (agora - timedelta(minutes=JANELA_MIN) <= quando <= agora):
                        continue
                    chave = "d@%s@%sT%s" % (i["id"], dia.isoformat(), h)
                    if chave in d["estado"]:
                        continue
                    if i.get("tipo") == "lembrete" and modo == "dormir":
                        d["estado"][chave] = {"estado": "pulado", "quando": ts}
                        pulados.append(i["rotulo"])
                        mudou = True
                        continue
                    d["estado"][chave] = {"estado": "tocando", "desde": ts}
                    novos.append(_publico_toque(chave, i["rotulo"], h, dia.isoformat(), i.get("notas", ""), ts, "despertador"))
                    mudou = True
        for t in list(d["timers"]):
            if t["fim"] <= ts:
                chave = "t@%s" % t["id"]
                d["timers"].remove(t)
                d["estado"][chave] = {"estado": "tocando", "desde": ts, "titulo": "Timer: " + t["rotulo"], "hora": agora.strftime("%H:%M")}
                novos.append(_publico_toque(chave, "Timer: " + t["rotulo"], agora.strftime("%H:%M"), agora.date().isoformat(), "", ts, "timer"))
                mudou = True
        for chave, e in d["estado"].items():
            if e.get("estado") == "soneca" and e.get("ate", 0) <= ts:
                e.update(estado="tocando", desde=ts)
                novos.append(_toque_de(d, chave, e))
                mudou = True
        # limpeza: estados com mais de 3 dias
        velhos = [k for k, e in d["estado"].items() if e.get("estado") != "tocando" and ts - float(e.get("quando") or e.get("desde") or e.get("ate") or 0) > 3 * 86400]
        for k in velhos:
            d["estado"].pop(k, None)
            mudou = True
        if mudou:
            _gravar(d)
    return [n for n in novos if n], pulados


def _toque_de(d, chave, e):
    if chave.startswith("t@"):
        return _publico_toque(chave, e.get("titulo") or "Timer", e.get("hora") or "", time.strftime("%Y-%m-%d"), "", e.get("desde"), "timer")
    try:
        _, iid, quando = chave.split("@", 2)
        dia, hora = quando.split("T")
    except ValueError:
        return None
    item = next((i for i in d["itens"] if i["id"] == iid), None)
    if item is None:
        return None
    return _publico_toque(chave, item["rotulo"], hora, dia, item.get("notas", ""), e.get("desde"), "despertador")


def tocando():
    with _trava:
        d = _ler()
        saida = []
        for chave, e in d["estado"].items():
            if e.get("estado") == "tocando":
                t = _toque_de(d, chave, e)
                if t:
                    saida.append(t)
        return saida


def e_chave(chave):
    return isinstance(chave, str) and (chave.startswith("d@") or chave.startswith("t@"))


def responder(chave, acao, minutos=10):
    if acao not in ("dispensar", "soneca"):
        raise DespertadorErro("ação inválida")
    if acao == "soneca" and (isinstance(minutos, bool) or not isinstance(minutos, int) or not 1 <= minutos <= 60):
        raise DespertadorErro("soneca de 1 a 60 minutos")
    with _trava:
        d = _ler()
        e = d["estado"].get(chave)
        if e is None or e.get("estado") not in ("tocando", "soneca"):
            raise KeyError(chave)
        if acao == "dispensar":
            novo = {"estado": "dispensado", "quando": time.time()}
        else:
            novo = {"estado": "soneca", "ate": time.time() + minutos * 60, "quando": time.time()}
        for k in ("titulo", "hora"):
            if k in e:
                novo[k] = e[k]
        d["estado"][chave] = novo
        _gravar(d)
    return True


def proximos(horas=24, agora=None):
    """Próximos toques nas próximas `horas` (para o briefing e o painel)."""
    agora = agora or datetime.now()
    fim = agora + timedelta(hours=horas)
    saida = []
    for i in listar():
        if not i["ligado"]:
            continue
        for delta in range(0, 2):
            dia = (agora + timedelta(days=delta)).date()
            if dia.weekday() not in i["dias"]:
                continue
            for h in i["horas"]:
                hh, mm = map(int, h.split(":"))
                q = datetime(dia.year, dia.month, dia.day, hh, mm)
                if agora <= q <= fim:
                    saida.append({"quando": q.isoformat(timespec="minutes"), "rotulo": i["rotulo"], "tipo": i["tipo"], "fixo": i["fixo"]})
    return sorted(saida, key=lambda x: x["quando"])
