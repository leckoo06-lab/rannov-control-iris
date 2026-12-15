"""Ícones de programas (.exe/.lnk/.url) como PNG, extraídos em processo separado.

Cache em disco (cache/icones) e em memória. Se não der para extrair, o painel
mostra a inicial do nome.
"""
import hashlib
import os
import subprocess
import sys
import threading
import time

from server.plataforma import E_WINDOWS, PASTA_PROJETO, SEM_JANELA

PASTA_CACHE = os.path.join(PASTA_PROJETO, "cache", "icones")
_falhas = {}          # chave -> instante da falha (não tenta de novo por 10 min)
_limite = threading.Semaphore(2)


def _chave(caminho):
    try:
        st = os.stat(caminho)
    except OSError:
        return None
    bruto = "%s|%d|%d" % (os.path.normcase(os.path.abspath(caminho)), int(st.st_mtime), st.st_size)
    return hashlib.sha1(bruto.encode("utf-8", "replace")).hexdigest()


def png(caminho):
    """Bytes PNG do ícone ou None."""
    if not E_WINDOWS or not caminho or not os.path.isfile(caminho):
        return None
    if not caminho.lower().endswith((".exe", ".lnk", ".url")):
        return None
    chave = _chave(caminho)
    if chave is None:
        return None
    arquivo = os.path.join(PASTA_CACHE, chave + ".png")
    if os.path.isfile(arquivo):
        with open(arquivo, "rb") as f:
            return f.read()
    if time.time() - _falhas.get(chave, 0) < 600:
        return None
    os.makedirs(PASTA_CACHE, exist_ok=True)
    tmp = arquivo + ".%d.tmp" % threading.get_ident()
    with _limite:
        try:
            r = subprocess.run([sys.executable, "-m", "server.ferramenta_windows", "icone", caminho, tmp],
                               cwd=PASTA_PROJETO, capture_output=True, timeout=8, creationflags=SEM_JANELA)
            ok = r.returncode == 0 and os.path.isfile(tmp) and os.path.getsize(tmp) > 0
        except (OSError, subprocess.SubprocessError):
            ok = False
    if not ok:
        _falhas[chave] = time.time()
        if os.path.exists(tmp):
            os.remove(tmp)
        return None
    os.replace(tmp, arquivo)
    with open(arquivo, "rb") as f:
        return f.read()
