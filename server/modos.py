"""Modos da Íris e rotinas do usuário — RANNOV CONTROL v12.

Modos (dados/modo.json): normal | trabalho | dormir.
  * dormir: sem check-ins nem briefing, lembretes (tipo "lembrete") não tocam; despertadores tocam.
  * trabalho: check-ins focados (água e "como está o trabalho"), sem papo de descanso antes das 23h.
Rotinas (config/rotinas.json): nome + frases que disparam + lista de ações. Cada ação é UMA ferramenta
da Íris da lista ROTINA_PERMITIDAS (nada destrutivo: sem fechar programa, energia, arquivos ou tela).
Executar uma rotina registra no log cada passo.
"""
import os
import re
import threading
import time
import unicodedata

from server.configuracao import _ler_json, _gravar_json
from server.plataforma import PASTA_CONFIG, PASTA_DADOS
from server.registro import registrar

MODOS = ("normal", "trabalho", "dormir")
ARQ_MODO = os.path.join(PASTA_DADOS, "modo.json")
ARQ_ROTINAS = os.path.join(PASTA_CONFIG, "rotinas.json")
MAX_ROTINAS, MAX_ACOES = 20, 8
ROTINA_PERMITIDAS = {"modo_definir", "volume_definir", "volume_mudo", "midia", "audio_trocar_saida", "janela_mostrar",
                     "jogo_abrir", "abrir_site", "abrir_app", "casa_comando", "timer_criar", "nota_criar", "briefing_matinal",
                     "clima_agora"}
ROTINAS_PADRAO = [
    {"nome": "Modo trabalho", "frases": ["modo trabalho", "bora trabalhar", "hora de trabalhar"],
     "acoes": [{"ferramenta": "modo_definir", "entrada": {"modo": "trabalho"}}]},
    {"nome": "Boa noite", "frases": ["boa noite luther", "modo dormir", "vou dormir"],
     "acoes": [{"ferramenta": "modo_definir", "entrada": {"modo": "dormir"}}, {"ferramenta": "midia", "entrada": {"acao": "parar"}}]},
    {"nome": "Bom dia", "frases": ["bom dia luther", "modo normal"],
     "acoes": [{"ferramenta": "modo_definir", "entrada": {"modo": "normal"}}, {"ferramenta": "briefing_matinal", "entrada": {}}]},
]
_trava = threading.RLock()


def _norm(t):
    t = "".join(c for c in unicodedata.normalize("NFD", str(t or "").lower()) if unicodedata.category(c) != "Mn")
    return " ".join(re.sub(r"[^a-z0-9 ]+", " ", t).split())


# ---------------------------------------------------------------- modo
def atual():
    d = _ler_json(ARQ_MODO) or {}
    m = d.get("modo")
    return m if m in MODOS else "normal"


def definir(modo, origem="painel", ip=""):
    if modo not in MODOS:
        raise ValueError("modo deve ser normal, trabalho ou dormir")
    with _trava:
        _gravar_json(ARQ_MODO, {"modo": modo, "desde": time.time(), "origem": str(origem)[:30]})
    registrar("modo_definido", ip, "%s (por %s)" % (modo, origem))
    return {"modo": modo}


def estado():
    d = _ler_json(ARQ_MODO) or {}
    return {"modo": atual(), "desde": d.get("desde"), "modos": list(MODOS)}


# ---------------------------------------------------------------- rotinas
def _validar_rotina(r):
    if not isinstance(r, dict):
        raise ValueError("rotina inválida")
    nome = " ".join(str(r.get("nome") or "").split())[:40]
    if not nome:
        raise ValueError("dê um nome à rotina")
    frases = r.get("frases") or []
    if isinstance(frases, str):
        frases = [f for f in frases.split(",")]
    if not isinstance(frases, list) or len(frases) > 5:
        raise ValueError("até 5 frases")
    frases = [_norm(f)[:40] for f in frases if _norm(f)]
    acoes = r.get("acoes")
    if not isinstance(acoes, list) or not 1 <= len(acoes) <= MAX_ACOES:
        raise ValueError("de 1 a %d ações" % MAX_ACOES)
    limpas = []
    for a in acoes:
        if not isinstance(a, dict) or a.get("ferramenta") not in ROTINA_PERMITIDAS:
            raise ValueError("ação não permitida em rotina: %s" % str((a or {}).get("ferramenta"))[:30])
        ent = a.get("entrada") or {}
        if not isinstance(ent, dict) or len(str(ent)) > 400:
            raise ValueError("entrada inválida")
        limpas.append({"ferramenta": a["ferramenta"], "entrada": ent})
    return {"nome": nome, "frases": frases, "acoes": limpas}


def rotinas():
    d = _ler_json(ARQ_ROTINAS)
    if d is None:
        return [dict(r) for r in ROTINAS_PADRAO]
    saida = []
    for r in d.get("rotinas") or []:
        try:
            saida.append(_validar_rotina(r))
        except ValueError:
            continue
    return saida


def salvar_rotinas(lista):
    if not isinstance(lista, list) or len(lista) > MAX_ROTINAS:
        raise ValueError("até %d rotinas" % MAX_ROTINAS)
    limpas = [_validar_rotina(r) for r in lista]
    nomes = [_norm(r["nome"]) for r in limpas]
    if len(set(nomes)) != len(nomes):
        raise ValueError("nomes de rotina repetidos")
    with _trava:
        _gravar_json(ARQ_ROTINAS, {"rotinas": limpas})
    return limpas


def achar(nome_ou_frase):
    alvo = _norm(nome_ou_frase)
    if not alvo:
        return None
    for r in rotinas():
        if _norm(r["nome"]) == alvo or alvo in r["frases"]:
            return r
    parc = [r for r in rotinas() if alvo in _norm(r["nome"])]
    return parc[0] if len(parc) == 1 else None


def por_frase(texto):
    """Rotina cuja frase é EXATAMENTE o que foi dito (sem "Ei, Íris"). Usado como atalho local (sem IA)."""
    t = _norm(texto)
    for r in rotinas():
        if t and t in r["frases"]:
            return r
    return None


def executar(rotina, ctx):
    """Roda as ações em ordem pela mesma função das ferramentas da Íris. Devolve a lista de resultados."""
    from server import luther_ferramentas as ferr
    import json
    resultados = []
    registrar("rotina_iniciada", ctx.get("ip", ""), "%s (%d ações, por %s)" % (rotina["nome"], len(rotina["acoes"]), ctx.get("origem", "")))
    for a in rotina["acoes"]:
        if a["ferramenta"] not in ROTINA_PERMITIDAS:
            resultados.append({"ferramenta": a["ferramenta"], "erro": "não permitida"})
            continue
        conteudo, erro = ferr.executar(a["ferramenta"], dict(a["entrada"]), dict(ctx, pedidos_painel=ctx.get("pedidos_painel", [])))
        try:
            c = json.loads(conteudo) if isinstance(conteudo, str) else {"ok": True}
        except ValueError:
            c = {"texto": str(conteudo)[:200]}
        resultados.append({"ferramenta": a["ferramenta"], "ok": not erro, "resultado": c})
    falhas = sum(1 for r in resultados if not r.get("ok"))
    registrar("rotina_concluida", ctx.get("ip", ""), "%s: %d ok, %d falharam" % (rotina["nome"], len(resultados) - falhas, falhas),
              "ok" if not falhas else "parcial")
    return resultados
