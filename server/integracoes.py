"""Integrações externas com liga/desliga no painel — RANNOV CONTROL v12.

config/integracoes.json (tudo começa DESLIGADO):
  apis: clima (Open-Meteo), cotacao (AwesomeAPI/ER-API), busca_web (web_search + web_fetch da Anthropic; v12.2: LIGADA),
        especialista (perguntas difíceis para um modelo Claude mais forte)
  limites: busca_web_por_dia, especialista_por_dia (contados em dados/uso_v12.json)
  local: cidade e coordenadas do clima (padrão: Sobradinho-DF)
  mcp: servidores MCP {"nome", "tipo": "stdio"|"http", "comando": [...], "url", "ligado"}.
       O painel só LIGA/DESLIGA; o comando/endereço é escrito no arquivo, no próprio PC (nada de rodar
       programa definido pela rede). Ligar um MCP exige segurar o botão (confirmação de uso único).
"""
import json
import os
import re
import threading
import time

from server.configuracao import _ler_json, _gravar_json
from server.plataforma import PASTA_CONFIG, PASTA_DADOS

ARQUIVO = os.path.join(PASTA_CONFIG, "integracoes.json")
ARQ_USO = os.path.join(PASTA_DADOS, "uso_v12.json")
APIS = ("clima", "cotacao", "busca_web", "especialista")
PADRAO = {
    # v12.2: a internet (busca + leitura de página) começa LIGADA, a pedido do dono; o resto continua desligado
    "apis": {k: (k == "busca_web") for k in APIS},
    "limites": {"busca_web_por_dia": 50, "especialista_por_dia": 10},
    "local": {"cidade": "Sobradinho - DF", "lat": -15.6536, "lon": -47.7914},
    "modelo_especialista": "claude-sonnet-5-5",
    "mcp": [],
}
LIMITES_FAIXA = {"busca_web_por_dia": (0, 200), "especialista_por_dia": (0, 100)}
_RE_NOME = re.compile(r"^[a-z0-9_-]{1,20}$")
_trava = threading.RLock()


def _mcp_valido(m):
    if not isinstance(m, dict) or not _RE_NOME.match(str(m.get("nome") or "")):
        return None
    tipo = m.get("tipo")
    if tipo == "stdio":
        cmd = m.get("comando")
        if not isinstance(cmd, list) or not cmd or not all(isinstance(c, str) and 0 < len(c) < 400 for c in cmd) or len(cmd) > 30:
            return None
        env = m.get("env") if isinstance(m.get("env"), dict) else {}
        env = {str(k)[:60]: str(v)[:400] for k, v in env.items()}
        return {"nome": m["nome"], "tipo": "stdio", "comando": cmd, "env": env, "ligado": m.get("ligado") is True,
                "descricao": str(m.get("descricao") or "")[:120]}
    if tipo == "http":
        url = str(m.get("url") or "")
        if not re.match(r"^https?://[^\s]{3,300}$", url):
            return None
        return {"nome": m["nome"], "tipo": "http", "url": url, "ligado": m.get("ligado") is True,
                "descricao": str(m.get("descricao") or "")[:120]}
    return None


def _migrar_v122(d):
    """Uma vez só: liga a internet (o dono pediu na v12.2) e sobe o limite antigo de 20 para 50. Depois disso, o que
    ele escolher no painel vale (o arquivo ganha "v122": true)."""
    if not isinstance(d, dict) or not d or d.get("v122") is True:
        return d
    d.setdefault("apis", {})
    if isinstance(d["apis"], dict):
        d["apis"]["busca_web"] = True
    lim = d.get("limites")
    if isinstance(lim, dict) and lim.get("busca_web_por_dia") == 20:
        lim["busca_web_por_dia"] = 50
    d["v122"] = True
    try:
        _gravar_json(ARQUIVO, d)
        from server.registro import registrar
        registrar("integracao_alterada", "", "v12.2: internet da Íris (busca e leitura de páginas) ligada; limite %s buscas/dia"
                  % ((d.get("limites") or {}).get("busca_web_por_dia", 50)))
    except Exception:
        pass
    return d


def ler():
    with _trava:
        d = _migrar_v122(_ler_json(ARQUIVO) or {})
    cfg = json.loads(json.dumps(PADRAO))
    if isinstance(d.get("apis"), dict):
        for k in APIS:
            if isinstance(d["apis"].get(k), bool):
                cfg["apis"][k] = d["apis"][k]
    if isinstance(d.get("limites"), dict):
        for k, (a, b) in LIMITES_FAIXA.items():
            v = d["limites"].get(k)
            if isinstance(v, int) and not isinstance(v, bool) and a <= v <= b:
                cfg["limites"][k] = v
    loc = d.get("local")
    if isinstance(loc, dict):
        try:
            lat, lon = float(loc.get("lat")), float(loc.get("lon"))
            if -90 <= lat <= 90 and -180 <= lon <= 180:
                cfg["local"] = {"cidade": str(loc.get("cidade") or "")[:60] or "?", "lat": lat, "lon": lon}
        except (TypeError, ValueError):
            pass
    if isinstance(d.get("modelo_especialista"), str) and re.fullmatch(r"[a-z0-9.\-]{3,60}", d["modelo_especialista"]):
        cfg["modelo_especialista"] = d["modelo_especialista"]
    if isinstance(d.get("mcp"), list):
        cfg["mcp"] = [m for m in (_mcp_valido(x) for x in d["mcp"][:10]) if m]
    return cfg


def _gravar(cfg):
    with _trava:
        bruto = _ler_json(ARQUIVO) or {}
        bruto.update({k: cfg[k] for k in ("apis", "limites", "local", "modelo_especialista")})
        bruto["v122"] = True
        # mcp: mantém o que está no arquivo (comandos), muda só "ligado"
        ligados = {m["nome"]: m["ligado"] for m in cfg["mcp"]}
        if isinstance(bruto.get("mcp"), list):
            for m in bruto["mcp"]:
                if isinstance(m, dict) and m.get("nome") in ligados:
                    m["ligado"] = ligados[m["nome"]]
        else:
            bruto["mcp"] = []
        _gravar_json(ARQUIVO, bruto)


def ligada(api):
    return bool(ler()["apis"].get(api))


def alterar_api(api, ligado):
    if api not in APIS or not isinstance(ligado, bool):
        raise ValueError("integração inválida")
    cfg = ler()
    cfg["apis"][api] = ligado
    _gravar(cfg)
    return cfg


def alterar_limite(chave, valor):
    if chave not in LIMITES_FAIXA or isinstance(valor, bool) or not isinstance(valor, int):
        raise ValueError("limite inválido")
    a, b = LIMITES_FAIXA[chave]
    if not a <= valor <= b:
        raise ValueError("limite de %d a %d" % (a, b))
    cfg = ler()
    cfg["limites"][chave] = valor
    _gravar(cfg)
    return cfg


def alterar_mcp(nome, ligado):
    cfg = ler()
    alvo = next((m for m in cfg["mcp"] if m["nome"] == nome), None)
    if alvo is None or not isinstance(ligado, bool):
        raise KeyError(nome)
    alvo["ligado"] = ligado
    _gravar(cfg)
    return cfg


def publico():
    cfg = ler()
    return {"apis": cfg["apis"], "limites": cfg["limites"], "local": cfg["local"], "modelo_especialista": cfg["modelo_especialista"],
            "mcp": [{"nome": m["nome"], "tipo": m["tipo"], "ligado": m["ligado"], "descricao": m.get("descricao", ""),
                     "alvo": (m.get("url") if m["tipo"] == "http" else os.path.basename(m["comando"][0]))} for m in cfg["mcp"]],
            "uso_hoje": uso_hoje(), "arquivo": "config\\integracoes.json"}


# ---------------------------------------------------------------- uso diário (limites)
def _uso():
    d = _ler_json(ARQ_USO) or {}
    hoje = time.strftime("%Y-%m-%d")
    if d.get("dia") != hoje:
        d = {"dia": hoje}
    return d


def uso_hoje():
    d = _uso()
    return {k: int(d.get(k) or 0) for k in ("busca_web", "especialista")}


def pode_usar(tipo):
    lim = ler()["limites"].get(tipo + "_por_dia", 0)
    return uso_hoje().get(tipo, 0) < lim


def resta(tipo):
    lim = ler()["limites"].get(tipo + "_por_dia", 0)
    return max(0, lim - uso_hoje().get(tipo, 0))


def contar(tipo, n=1):
    with _trava:
        d = _uso()
        d[tipo] = int(d.get(tipo) or 0) + int(n)
        _gravar_json(ARQ_USO, d)
        return d[tipo]
