"""Diagnóstico de falhas — RANNOV CONTROL v12.1.

  * faulthandler: se o Python cair por erro NATIVO (ex.: 0xc0000005 numa DLL), a pilha de TODAS as threads vai para
    logs/falha_nativa.log (o servidor roda oculto pelo iniciar.vbs, sem janela: sem isso não sobra nenhuma pista).
  * threading.excepthook e sys.unraisablehook: erro solto numa thread ou num __del__ vai para logs/acoes.log
    (falha_thread / falha_unraisable) em vez de sumir.
  * Na subida, se a sessão anterior terminou com falha nativa, registra servidor_falha_anterior com a 1ª linha.
Nada disso muda o comportamento normal; só registra.
"""
import faulthandler
import os
import sys
import threading
import time
import traceback

from server.plataforma import PASTA_LOGS
from server.registro import registrar

ARQUIVO = os.path.join(PASTA_LOGS, "falha_nativa.log")
MAX_BYTES = 1_000_000
_arq = [None]
_instalado = [False]
_fila = None                     # registros das ganchos vão por uma fila (nunca trava quem está segurando o log)
_MARCAS = ("Fatal Python error", "Windows fatal exception", "Segmentation fault", "access violation")


def _sessao_anterior():
    """Texto da última sessão gravada no arquivo (depois do último cabeçalho)."""
    try:
        with open(ARQUIVO, "r", encoding="utf-8", errors="replace") as f:
            t = f.read()
    except OSError:
        return ""
    i = t.rfind("=== RANNOV início")
    return t[i:] if i >= 0 else t


def _encurtar():
    try:
        if os.path.getsize(ARQUIVO) > MAX_BYTES:
            with open(ARQUIVO, "rb") as f:
                f.seek(-200_000, os.SEEK_END)
                resto = f.read()
            with open(ARQUIVO, "wb") as f:
                f.write(resto)
    except OSError:
        pass


def falha_anterior():
    """1ª linha útil da falha nativa da sessão anterior, ou ""."""
    s = _sessao_anterior()
    if not any(m in s for m in _MARCAS):
        return ""
    linhas = [l.strip() for l in s.splitlines() if l.strip() and not l.startswith("===")]
    marca = next((l for l in linhas if any(m in l for m in _MARCAS)), "")
    # a thread que caiu vem logo depois ("Current thread ..." / "Thread 0x... (most recent call first)")
    i = linhas.index(marca) if marca in linhas else 0
    pilha = [l for l in linhas[i + 1:i + 8] if l.startswith("File ")][:3]
    return (marca + (" | " + " | ".join(pilha) if pilha else ""))[:300]


def _registrar_depois(*args):
    """Põe o registro numa fila tratada por outra thread: um __del__ que falhe DENTRO do registrar() não trava o log."""
    global _fila
    try:
        if _fila is None:
            import queue
            _fila = queue.SimpleQueue()

            def laco():
                while True:
                    a = _fila.get()
                    try:
                        registrar(*a)
                    except Exception:
                        pass
            threading.Thread(target=laco, daemon=True, name="rannov-diag-log").start()
        _fila.put(args)
    except Exception:
        pass


def instalar():
    if _instalado[0]:
        return
    _instalado[0] = True
    anterior = ""
    try:
        os.makedirs(PASTA_LOGS, exist_ok=True)
        anterior = falha_anterior()
        _encurtar()
        f = open(ARQUIVO, "a", encoding="utf-8", buffering=1)
        f.write("\n=== RANNOV início pid %d em %s ===\n" % (os.getpid(), time.strftime("%Y-%m-%d %H:%M:%S")))
        f.flush()
        _arq[0] = f
        faulthandler.enable(file=f, all_threads=True)
    except Exception as e:
        registrar("diagnostico", "", "faulthandler não ligou (%s)" % e.__class__.__name__, "falhou")
    if anterior:
        registrar("servidor_falha_anterior", "", "a sessão anterior caiu: " + anterior, "falhou")

    antigo_thread = threading.excepthook

    def ao_erro_thread(args):
        try:
            if args.exc_type is SystemExit:
                return
            nome = getattr(args.thread, "name", "?")
            ult = traceback.extract_tb(args.exc_traceback)[-1:] if args.exc_traceback else []
            onde = ("%s:%d" % (os.path.basename(ult[0].filename), ult[0].lineno)) if ult else "-"
            _registrar_depois("falha_thread", "", "thread %s: %s: %s (em %s)" % (nome, args.exc_type.__name__, str(args.exc_value)[:120], onde), "falhou")
        except Exception:
            pass
        try:
            antigo_thread(args)
        except Exception:
            pass
    threading.excepthook = ao_erro_thread

    antigo_unr = sys.unraisablehook

    def ao_unraisable(u):
        try:
            _registrar_depois("falha_unraisable", "", "%s: %s (%s)" % (getattr(u.exc_type, "__name__", "?"), str(u.exc_value)[:120],
                                                              str(u.err_msg or "")[:60] + " " + repr(u.object)[:60]), "falhou")
        except Exception:
            pass
        try:
            antigo_unr(u)
        except Exception:
            pass
    sys.unraisablehook = ao_unraisable


def parando():
    """Chamado no desligamento normal (Ctrl+C, botão, Stop-Process não chega aqui)."""
    registrar("servidor_parando", "", "desligamento normal (pid %d, no ar há %d s)" % (os.getpid(), int(time.time() - _inicio)))
    try:
        if _arq[0] is not None:
            _arq[0].write("=== RANNOV parou normalmente pid %d em %s ===\n" % (os.getpid(), time.strftime("%Y-%m-%d %H:%M:%S")))
            _arq[0].flush()
    except Exception:
        pass


_inicio = time.time()
