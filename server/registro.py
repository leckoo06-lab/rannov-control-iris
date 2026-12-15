"""Registro de ações em logs/acoes.log (uma linha JSON por ação)."""
import json
import logging
import os
import threading
from datetime import datetime
from collections import deque
from logging.handlers import RotatingFileHandler

from server.plataforma import PASTA_LOGS

ARQUIVO_LOG = os.path.join(PASTA_LOGS, "acoes.log")
_trava = threading.Lock()
_logger = None


def _obter_logger():
    global _logger
    if _logger is None:
        os.makedirs(PASTA_LOGS, exist_ok=True)
        lg = logging.getLogger("rannov.acoes")
        lg.setLevel(logging.INFO)
        lg.propagate = False
        manipulador = RotatingFileHandler(ARQUIVO_LOG, maxBytes=1_000_000, backupCount=3, encoding="utf-8")
        manipulador.setFormatter(logging.Formatter("%(message)s"))
        lg.addHandler(manipulador)
        _logger = lg
    return _logger


def registrar(acao, ip="", detalhe="", resultado="ok"):
    """Grava uma ação. Nunca grava senhas, tokens ou nonces."""
    linha = {
        "quando": datetime.now().astimezone().isoformat(timespec="seconds"),
        "ip": str(ip or "")[:64],
        "acao": str(acao)[:64],
        "detalhe": str(detalhe or "")[:300],
        "resultado": str(resultado)[:120],
    }
    with _trava:
        _obter_logger().info(json.dumps(linha, ensure_ascii=False))


def limpar(dias):
    """Apaga registros com mais de `dias` dias (0 = todos) e os arquivos antigos (.1 .2 .3).
    Devolve quantas linhas foram removidas."""
    global _logger
    from datetime import timedelta
    limite = datetime.now().astimezone() - timedelta(days=dias)
    removidas = 0
    with _trava:
        if _logger is not None:            # fecha o arquivo (no Windows não dá para trocar arquivo aberto)
            for h in list(_logger.handlers):
                h.close()
                _logger.removeHandler(h)
            _logger = None
        for i in range(1, 10):
            antigo = "%s.%d" % (ARQUIVO_LOG, i)
            if os.path.exists(antigo):
                try:
                    with open(antigo, encoding="utf-8", errors="replace") as f:
                        removidas += sum(1 for _ in f)
                except OSError:
                    pass
                os.remove(antigo)
        if os.path.exists(ARQUIVO_LOG):
            manter = []
            with open(ARQUIVO_LOG, encoding="utf-8", errors="replace") as f:
                for linha in f:
                    try:
                        quando = datetime.fromisoformat(json.loads(linha)["quando"])
                    except (ValueError, KeyError, TypeError):
                        quando = None
                    if dias > 0 and quando is not None and quando >= limite:
                        manter.append(linha)
                    else:
                        removidas += 1
            tmp = ARQUIVO_LOG + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                f.writelines(manter)
            os.replace(tmp, ARQUIVO_LOG)
    return removidas


def ler_ultimas(limite=50):
    """Últimas `limite` ações, mais recentes primeiro."""
    limite = max(1, min(int(limite), 500))
    if not os.path.exists(ARQUIVO_LOG):
        return []
    with _trava, open(ARQUIVO_LOG, encoding="utf-8", errors="replace") as f:
        linhas = deque(f, maxlen=limite)
    itens = []
    for linha in reversed(linhas):
        try:
            itens.append(json.loads(linha))
        except ValueError:
            continue
    return itens
