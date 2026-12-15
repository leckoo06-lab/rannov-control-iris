"""MINHAS IAs — RANNOV CONTROL v12.2.

Quem fez o quê (Claude na nuvem, Ollama no PC, tarefas em segundo plano), com status, tokens e custo ESTIMADO.
Tudo vem do logs/acoes.log (linhas ia_chat, ia_especialista, ia_tarefa, ia_local, luther_busca_web...).
  * Custo: ESTIMATIVA pela tabela pública de preços da Anthropic (abaixo, com data). Escrita de cache é contada como
    entrada normal; o valor real está na fatura (console.anthropic.com).
  * Saldo/créditos restantes: a API da Anthropic NÃO informa saldo com a chave normal. Mostramos "indisponível" e o link
    do console. Nada inventado.
  * Orçamento mensal (opcional, em US$) definido pelo dono em config/ias.json, só para comparar.
"""
import glob
import json
import os
import re
import threading
from datetime import datetime, timedelta

from server.configuracao import _ler_json, _gravar_json
from server.plataforma import PASTA_CONFIG, PASTA_LOGS

ARQUIVO = os.path.join(PASTA_CONFIG, "ias.json")
LINK_SALDO = "https://console.anthropic.com/settings/billing"
PRECOS_FONTE = "tabela pública da Anthropic (docs: About Claude > Pricing), conferida em 23/11/2026"
# US$ por milhão de tokens: entrada, leitura de cache, saída
PRECOS = {
    "claude-haiku-5-5": (0.10, 0.01, 0.50),
    "claude-sonnet-5-5": (2.00, 0.10, 10.00),
    "claude-sonnet-5": (2.00, 0.20, 10.00),
    "claude-opus-5-5": (4.00, 0.20, 20.00),
    "claude-opus-5": (5.00, 0.50, 25.00),
    "claude-haiku-4-5": (1.00, 0.10, 5.00),
    "claude-sonnet-4-6": (3.00, 0.30, 15.00),
    "claude-sonnet-4-5": (3.00, 0.30, 15.00),
}
PRECO_BUSCA = 0.01                 # US$ 10 por 1.000 buscas
ACOES_IA = ("ia_chat", "ia_especialista", "ia_tarefa", "ia_local", "luther_busca_web", "luther_leitura_web", "memoria_resumo")
_trava = threading.Lock()
_RE = {k: re.compile(v) for k, v in {
    "modelo": r"modelo=([^;\s]+)", "origem": r"origem=([^;]+)", "ent": r"tokens entrada=(\d+)", "cache": r"\(cache (\d+)\)",
    "sai": r"saída=(\d+)", "buscas": r"buscas web=(\d+)", "ferr": r"ferramentas=([^;]+)", "tarefa": r"tarefa=([^;]+)",
    "local": r"cerebro=local", "segundos": r"; ([\d.]+) s;", "consulta": r"consulta='([^']*)'", "pagina": r"página=([^;\s]+)"}.items()}


def _preco(modelo):
    m = (modelo or "").lower()
    if m in PRECOS:
        return PRECOS[m]
    base = re.sub(r"-\d{8}$", "", m)                    # tira data do fim (claude-...-20261001)
    return PRECOS.get(base)


def custo(modelo, entrada, cache, saida, buscas=0):
    """US$ estimado (None se o modelo não está na tabela)."""
    p = _preco(modelo)
    if p is None:
        return None if not buscas else round(buscas * PRECO_BUSCA, 6)
    pin, pcache, pout = p
    normal = max(0, entrada - cache)
    return round((normal * pin + cache * pcache + saida * pout) / 1e6 + buscas * PRECO_BUSCA, 6)


def _linhas():
    arqs = sorted(glob.glob(os.path.join(PASTA_LOGS, "acoes.log.*")), reverse=True) + [os.path.join(PASTA_LOGS, "acoes.log")]
    for a in arqs:
        try:
            with open(a, encoding="utf-8", errors="replace") as f:
                for l in f:
                    if '"ia_' in l or '"luther_busca_web"' in l or '"luther_leitura_web"' in l or '"memoria_resumo"' in l:
                        try:
                            yield json.loads(l)
                        except ValueError:
                            continue
        except OSError:
            continue


def _g(chave, texto, conv=str):
    m = _RE[chave].search(texto or "")
    if not m:
        return None
    try:
        return conv(m.group(1))
    except ValueError:
        return None


def _evento(x):
    acao, d = x.get("acao"), x.get("detalhe") or ""
    res = str(x.get("resultado") or "")
    ev = {"quando": x.get("quando"), "acao": acao, "status": "ok" if res.startswith("ok") else ("falhou" if res.startswith("falhou") else res[:20]),
          "resultado": res[:80], "tokens_entrada": 0, "tokens_cache": 0, "tokens_saida": 0, "buscas": 0, "custo_usd": None}
    modelo = _g("modelo", d)
    if acao == "ia_chat":
        local = bool(_RE["local"].search(d))
        ev.update(quem=("Ollama (no PC)" if local else "Claude (nuvem)"), modelo=modelo, cerebro="local" if local else "nuvem",
                  o_que="conversa (%s)%s" % ((_g("origem", d) or "?").strip(), "" if (_g("ferr", d) or "-").strip() == "-" else
                                              "; ferramentas: " + (_g("ferr", d) or "").strip()[:80]))
    elif acao == "ia_especialista":
        ev.update(quem="Claude especialista (nuvem)", modelo=modelo, cerebro="nuvem", o_que="pergunta difícil consultada pela Íris")
    elif acao == "ia_tarefa":
        ev.update(quem="Tarefa em segundo plano", modelo=modelo, cerebro="nuvem", o_que=(_g("tarefa", d) or "tarefa").strip())
    elif acao == "memoria_resumo":
        ev.update(quem="Tarefa em segundo plano", modelo=None, cerebro=None, o_que="memória: " + d[:80])
    elif acao == "ia_local":
        ev.update(quem="PC (sem IA)", modelo=None, cerebro="pc", o_que=d.replace("origem=", "")[:90])
    elif acao == "luther_busca_web":
        ev.update(quem="Busca na web (Anthropic)", modelo=None, cerebro="nuvem", o_que="busca: " + (_g("consulta", d) or "?")[:80])
    elif acao == "luther_leitura_web":
        ev.update(quem="Leitura de página (Anthropic)", modelo=None, cerebro="nuvem", o_que="página: " + (_g("pagina", d) or "?")[:80])
    else:
        return None
    ent, cache, sai = _g("ent", d, int) or 0, _g("cache", d, int) or 0, _g("sai", d, int) or 0
    bus = _g("buscas", d, int) or 0
    ev.update(tokens_entrada=ent, tokens_cache=cache, tokens_saida=sai, buscas=bus)
    if ev.get("cerebro") == "local" or acao == "ia_local":
        ev["custo_usd"] = 0.0
    elif modelo and (ent or sai or bus):
        ev["custo_usd"] = custo(modelo, ent, cache, sai, bus)
    return ev


def _vazio():
    return {"pedidos": 0, "falhas": 0, "tokens_entrada": 0, "tokens_cache": 0, "tokens_saida": 0, "buscas": 0,
            "custo_usd": 0.0, "sem_preco": 0, "por_modelo": {}}


def _somar(t, ev):
    if ev["acao"] in ("luther_busca_web", "luther_leitura_web", "memoria_resumo"):
        return                                       # as buscas já vêm somadas na linha ia_chat (buscas web=N)
    t["pedidos"] += 1
    t["falhas"] += ev["status"] == "falhou"
    for k in ("tokens_entrada", "tokens_cache", "tokens_saida", "buscas"):
        t[k] += ev[k]
    if ev["custo_usd"] is None:
        if ev["tokens_entrada"] or ev["tokens_saida"]:
            t["sem_preco"] += 1
    else:
        t["custo_usd"] = round(t["custo_usd"] + ev["custo_usd"], 6)
    m = ev.get("modelo") or ev.get("quem")
    pm = t["por_modelo"].setdefault(m, {"pedidos": 0, "tokens_entrada": 0, "tokens_saida": 0, "custo_usd": 0.0})
    pm["pedidos"] += 1
    pm["tokens_entrada"] += ev["tokens_entrada"]
    pm["tokens_saida"] += ev["tokens_saida"]
    pm["custo_usd"] = round(pm["custo_usd"] + (ev["custo_usd"] or 0.0), 6)


def ler_cfg():
    d = _ler_json(ARQUIVO) or {}
    v = d.get("orcamento_mensal_usd")
    return {"orcamento_mensal_usd": float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and 0 < v <= 10000 else None}


def definir_orcamento(valor):
    if valor is not None and (isinstance(valor, bool) or not isinstance(valor, (int, float)) or not 0 < valor <= 10000):
        raise ValueError("orçamento: de 0,01 a 10.000 dólares, ou vazio para tirar")
    with _trava:
        _gravar_json(ARQUIVO, {"orcamento_mensal_usd": round(float(valor), 2) if valor is not None else None})
    return ler_cfg()


def _modelos():
    saida = {"nuvem": None, "especialista": None, "local": None, "cerebro": None}
    try:
        from server import ia, integracoes
        c = ia.ler_cfg()
        saida.update(nuvem=c.get("modelo"), local=c.get("modelo_local"), especialista=integracoes.ler().get("modelo_especialista"))
        est = ia.estado().get("cerebro") or {}
        saida["cerebro"] = {"modo": est.get("modo"), "ativo": est.get("ativo"), "motivo": est.get("motivo")}
    except Exception:
        pass
    return saida


def relatorio(n_recentes=40, agora=None):
    agora = agora or datetime.now().astimezone()
    hoje = agora.date()
    ini_semana = hoje - timedelta(days=6)
    ini_mes = hoje.replace(day=1)
    tot = {"hoje": _vazio(), "7_dias": _vazio(), "mes": _vazio()}
    recentes = []
    for x in _linhas():
        ev = _evento(x)
        if ev is None:
            continue
        try:
            dia = datetime.fromisoformat(str(ev["quando"])).astimezone(agora.tzinfo).date()
        except ValueError:
            continue
        if dia == hoje:
            _somar(tot["hoje"], ev)
        if ini_semana <= dia <= hoje:
            _somar(tot["7_dias"], ev)
        if ini_mes <= dia <= hoje:
            _somar(tot["mes"], ev)
        recentes.append(ev)
    recentes = recentes[-n_recentes:][::-1]
    cfg = ler_cfg()
    orc = cfg["orcamento_mensal_usd"]
    gasto = tot["mes"]["custo_usd"]
    return {"modelos": _modelos(), "recentes": recentes, "totais": tot,
            "saldo": {"disponivel": False, "texto": "indisponível",
                      "motivo": "A API da Anthropic não informa o saldo/créditos com a chave normal. Veja no console.",
                      "link": LINK_SALDO},
            "orcamento": {"mensal_usd": orc, "gasto_estimado_mes_usd": gasto,
                          "percentual": round(100 * gasto / orc, 1) if orc else None},
            "precos": {"fonte": PRECOS_FONTE, "por_milhao_usd": {k: {"entrada": a, "cache": b, "saida": c} for k, (a, b, c) in PRECOS.items()},
                       "busca_web_usd": PRECO_BUSCA, "observacao": "ESTIMATIVA: escrita de cache contada como entrada normal; "
                                                                  "o valor real é o da fatura."}}
