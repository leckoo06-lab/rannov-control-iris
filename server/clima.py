"""Clima (Open-Meteo, grátis, sem chave) e cotação de moedas (AwesomeAPI; reserva ER-API) — RANNOV CONTROL v12.

Só funciona com a integração ligada em CONFIGURAÇÕES > ROTINA > INTEGRAÇÕES. Sem internet ou com a
integração desligada devolve "indisponível" (nunca inventa número). Cache curto para não repetir chamadas.
"""
import json
import os
import ssl
import threading
import time
import urllib.parse
import urllib.request

from server import integracoes

URL_CLIMA = os.environ.get("RANNOV_CLIMA_URL", "https://api.open-meteo.com/v1/forecast")
URL_COTACAO = os.environ.get("RANNOV_COTACAO_URL", "https://economia.awesomeapi.com.br/json/last/")
URL_COTACAO_RESERVA = os.environ.get("RANNOV_COTACAO_RESERVA_URL", "https://open.er-api.com/v6/latest/")
CACHE_CLIMA_S, CACHE_COTACAO_S = 600, 600
_cache = {}
_trava = threading.Lock()
CODIGOS = {0: "céu limpo", 1: "quase limpo", 2: "parcialmente nublado", 3: "nublado", 45: "neblina", 48: "neblina com geada",
           51: "garoa fraca", 53: "garoa", 55: "garoa forte", 56: "garoa congelante", 57: "garoa congelante forte",
           61: "chuva fraca", 63: "chuva", 65: "chuva forte", 66: "chuva congelante", 67: "chuva congelante forte",
           71: "neve fraca", 73: "neve", 75: "neve forte", 77: "grãos de neve", 80: "pancadas de chuva fracas",
           81: "pancadas de chuva", 82: "pancadas de chuva fortes", 85: "pancadas de neve", 86: "pancadas de neve fortes",
           95: "trovoada", 96: "trovoada com granizo", 99: "trovoada forte com granizo"}
MOEDAS = {"dolar": "USD", "dólar": "USD", "usd": "USD", "euro": "EUR", "eur": "EUR", "libra": "GBP", "gbp": "GBP",
          "peso argentino": "ARS", "ars": "ARS", "bitcoin": "BTC", "btc": "BTC", "iene": "JPY", "jpy": "JPY",
          "franco suico": "CHF", "chf": "CHF", "dolar canadense": "CAD", "cad": "CAD"}


class Indisponivel(Exception):
    def __init__(self, motivo):
        super().__init__(motivo)
        self.motivo = motivo


def _get(url, timeout=8):
    req = urllib.request.Request(url, headers={"user-agent": "rannov-control/12", "accept": "application/json"})
    ctx = ssl.create_default_context() if url.startswith("https") else None
    with urllib.request.urlopen(req, timeout=timeout, context=ctx) as r:
        return json.loads(r.read(500_000).decode("utf-8"))


def _cacheado(chave, validade, funcao):
    with _trava:
        c = _cache.get(chave)
        if c and time.time() - c[0] < validade:
            return c[1]
    v = funcao()
    with _trava:
        _cache[chave] = (time.time(), v)
    return v


def limpar_cache():
    with _trava:
        _cache.clear()


def previsao(forcar_ligado=False):
    """Clima de agora + próximas horas + hoje/amanhã. Levanta Indisponivel."""
    if not forcar_ligado and not integracoes.ligada("clima"):
        raise Indisponivel("integração de clima desligada (ligue em Configurações > Rotina > Integrações)")
    loc = integracoes.ler()["local"]

    def buscar():
        q = urllib.parse.urlencode({
            "latitude": loc["lat"], "longitude": loc["lon"], "timezone": "America/Sao_Paulo", "forecast_days": 2,
            "current": "temperature_2m,apparent_temperature,relative_humidity_2m,precipitation,weather_code,wind_speed_10m",
            "hourly": "precipitation_probability,precipitation,temperature_2m",
            "daily": "temperature_2m_max,temperature_2m_min,precipitation_probability_max,weather_code"})
        try:
            d = _get(URL_CLIMA + "?" + q)
        except Exception as e:
            raise Indisponivel("sem resposta do Open-Meteo (%s)" % e.__class__.__name__)
        cur = d.get("current") or {}
        if cur.get("temperature_2m") is None:
            raise Indisponivel("o Open-Meteo não mandou a temperatura")
        hourly = d.get("hourly") or {}
        horas = hourly.get("time") or []
        agora = time.strftime("%Y-%m-%dT%H:00")
        prox = []
        for i, h in enumerate(horas):
            if h >= agora and len(prox) < 6:
                prox.append({"hora": h[11:16], "chuva_prob_pct": (hourly.get("precipitation_probability") or [None] * len(horas))[i],
                             "chuva_mm": (hourly.get("precipitation") or [None] * len(horas))[i],
                             "temperatura_c": (hourly.get("temperature_2m") or [None] * len(horas))[i]})
        daily = d.get("daily") or {}
        dias = []
        for i, dia in enumerate((daily.get("time") or [])[:2]):
            def g(k):
                v = daily.get(k) or []
                return v[i] if i < len(v) else None
            dias.append({"dia": dia, "min_c": g("temperature_2m_min"), "max_c": g("temperature_2m_max"),
                         "chuva_prob_max_pct": g("precipitation_probability_max"), "condicao": CODIGOS.get(g("weather_code"), "?")})
        return {"cidade": loc["cidade"], "fonte": "Open-Meteo", "lido_em": time.strftime("%H:%M"),
                "agora": {"temperatura_c": cur.get("temperature_2m"), "sensacao_c": cur.get("apparent_temperature"),
                          "umidade_pct": cur.get("relative_humidity_2m"), "chuva_mm": cur.get("precipitation"),
                          "vento_kmh": cur.get("wind_speed_10m"), "condicao": CODIGOS.get(cur.get("weather_code"), "?")},
                "proximas_horas": prox, "dias": dias}
    return _cacheado("clima:%s:%s" % (loc["lat"], loc["lon"]), CACHE_CLIMA_S, buscar)


def chuva_proxima(horas=2, limite_pct=60):
    """(hora, prob) da primeira hora com chance de chuva >= limite nas próximas `horas`, ou None. Indisponivel se não der para ler."""
    p = previsao()
    for h in p["proximas_horas"][:horas + 1]:
        prob = h.get("chuva_prob_pct")
        if isinstance(prob, (int, float)) and prob >= limite_pct:
            return h["hora"], prob
    return None


def _codigo(moeda):
    m = str(moeda or "").strip().lower()
    if m.upper() in MOEDAS.values():
        return m.upper()
    import unicodedata
    m2 = "".join(c for c in unicodedata.normalize("NFD", m) if unicodedata.category(c) != "Mn")
    return MOEDAS.get(m) or MOEDAS.get(m2)


def cotacao(moedas=("USD", "EUR")):
    """Quanto vale 1 unidade de cada moeda em reais. Levanta Indisponivel."""
    if not integracoes.ligada("cotacao"):
        raise Indisponivel("integração de cotação desligada (ligue em Configurações > Rotina > Integrações)")
    if isinstance(moedas, str):
        moedas = [moedas]
    cods = []
    for m in list(moedas)[:5]:
        c = _codigo(m)
        if not c:
            raise ValueError("moeda desconhecida: %s" % str(m)[:20])
        if c not in cods:
            cods.append(c)

    def buscar():
        try:
            d = _get(URL_COTACAO + ",".join("%s-BRL" % c for c in cods))
            saida = []
            for c in cods:
                x = d.get(c + "BRL") or {}
                if x.get("bid") is None:
                    raise ValueError(c)
                saida.append({"moeda": c, "em_reais": round(float(x["bid"]), 4), "variacao_pct": _f(x.get("pctChange")),
                              "atualizado": str(x.get("create_date") or "")[:19]})
            return {"fonte": "AwesomeAPI", "cotacoes": saida}
        except Exception:
            pass
        saida = []
        try:
            for c in cods:
                d = _get(URL_COTACAO_RESERVA + c)
                v = (d.get("rates") or {}).get("BRL")
                if v is None:
                    raise ValueError(c)
                saida.append({"moeda": c, "em_reais": round(float(v), 4), "variacao_pct": None,
                              "atualizado": str(d.get("time_last_update_utc") or "")[:30]})
        except Exception as e:
            raise Indisponivel("sem resposta das APIs de cotação (%s)" % e.__class__.__name__)
        return {"fonte": "ExchangeRate-API", "cotacoes": saida}
    return _cacheado("cot:" + ",".join(cods), CACHE_COTACAO_S, buscar)


def _f(v):
    try:
        return round(float(v), 2)
    except (TypeError, ValueError):
        return None
