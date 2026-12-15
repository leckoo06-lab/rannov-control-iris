"""config/painel.json (opções do servidor) e config/preferencias.json (opções da tela).

Desde a v5 as opções podem ser alteradas pelo painel (com login, cabeçalho
X-Rannov, confirmação de uso único e registro). Valores inválidos no arquivo
são ignorados e o padrão é usado.
"""
import json
import os
import tempfile
import threading

from server.plataforma import PASTA_CONFIG

ARQUIVO_PAINEL = os.path.join(PASTA_CONFIG, "painel.json")
ARQUIVO_PREFERENCIAS = os.path.join(PASTA_CONFIG, "preferencias.json")
_trava = threading.Lock()

PAINEL_PADRAO = {
    "energia_habilitada": False,          # desligar/reiniciar/suspender/bloquear pelo painel
    "energia_atraso_segundos": 10,        # janela para cancelar antes de executar
    "fechar_programas_habilitado": True,  # aba ABERTOS / Liberar recursos
    "ping_alvo": "8.8.8.8",               # endereço medido pela latência
    "ping_intervalo_segundos": 3,
}

CARDS_HOME = ["cpu-usage", "cpu-temperature", "ram", "gpu-usage", "gpu-temperature", "vram"]
INTERVALOS_MS = [1000, 2000, 3000, 5000, 10000]
PREFERENCIAS_PADRAO = {"intervalo_ms": 2000, "cards_home": list(CARDS_HOME)}
OPCIONAIS = {"mostrar_fans_rgb": True}      # v6: aba Ventoinhas/RGB (arquivos antigos não têm)


def _alvo_valido(v):
    return isinstance(v, str) and 0 < len(v) <= 253 and all(c.isalnum() or c in ".-:" for c in v) and not v.startswith("-")


def _int_entre(v, a, b):
    return isinstance(v, int) and not isinstance(v, bool) and a <= v <= b


VALIDADORES = {
    "energia_habilitada": lambda v: isinstance(v, bool),
    "fechar_programas_habilitado": lambda v: isinstance(v, bool),
    "energia_atraso_segundos": lambda v: _int_entre(v, 3, 120),
    "ping_alvo": _alvo_valido,
    "ping_intervalo_segundos": lambda v: _int_entre(v, 1, 60),
}


def _ler_json(caminho):
    try:
        with open(caminho, encoding="utf-8") as f:
            dados = json.load(f)
    except (OSError, ValueError):
        return None
    return dados if isinstance(dados, dict) else None


def _gravar_json(caminho, dados):
    pasta = os.path.dirname(caminho)
    os.makedirs(pasta, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=pasta, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(dados, f, ensure_ascii=False, indent=2)
        os.replace(tmp, caminho)
    except Exception:
        if os.path.exists(tmp):
            os.remove(tmp)
        raise


def ler_painel():
    cfg = dict(PAINEL_PADRAO)
    dados = _ler_json(ARQUIVO_PAINEL) or {}
    for chave, valido in VALIDADORES.items():
        if chave in dados and valido(dados[chave]):
            cfg[chave] = dados[chave]
    return cfg


def alterar_painel(chave, valor):
    """Grava uma opção (já validada). Mantém o resto do arquivo como está."""
    if chave not in VALIDADORES or not VALIDADORES[chave](valor):
        raise ValueError("valor inválido para " + str(chave))
    with _trava:
        dados = _ler_json(ARQUIVO_PAINEL) or {}
        dados[chave] = valor
        _gravar_json(ARQUIVO_PAINEL, dados)
    return ler_painel()


def validar_preferencias(p):
    if not isinstance(p, dict) or not set(PREFERENCIAS_PADRAO) <= set(p) <= set(PREFERENCIAS_PADRAO) | set(OPCIONAIS):
        return "Formato de preferências inválido"
    if "mostrar_fans_rgb" in p and not isinstance(p["mostrar_fans_rgb"], bool):
        return "Opção da aba Ventoinhas/RGB inválida"
    if p["intervalo_ms"] not in INTERVALOS_MS or isinstance(p["intervalo_ms"], bool):
        return "Intervalo inválido"
    cards = p["cards_home"]
    if not isinstance(cards, list) or not cards or len(set(cards)) != len(cards) or any(c not in CARDS_HOME for c in cards):
        return "Escolha ao menos um cartão válido"
    return None


def ler_preferencias():
    dados = _ler_json(ARQUIVO_PREFERENCIAS)
    if dados is None or validar_preferencias(dados):
        return {"intervalo_ms": PREFERENCIAS_PADRAO["intervalo_ms"], "cards_home": list(CARDS_HOME), **OPCIONAIS}
    # mantém a ordem original dos cartões
    return {"intervalo_ms": dados["intervalo_ms"], "cards_home": [c for c in CARDS_HOME if c in dados["cards_home"]],
            "mostrar_fans_rgb": dados.get("mostrar_fans_rgb", OPCIONAIS["mostrar_fans_rgb"])}


def salvar_preferencias(p):
    motivo = validar_preferencias(p)
    if motivo:
        raise ValueError(motivo)
    with _trava:
        atual = _ler_json(ARQUIVO_PREFERENCIAS) or {}
        fans = p.get("mostrar_fans_rgb", atual.get("mostrar_fans_rgb", OPCIONAIS["mostrar_fans_rgb"]))
        _gravar_json(ARQUIVO_PREFERENCIAS, {"intervalo_ms": p["intervalo_ms"], "cards_home": [c for c in CARDS_HOME if c in p["cards_home"]],
                                            "mostrar_fans_rgb": fans if isinstance(fans, bool) else True})
    return ler_preferencias()
