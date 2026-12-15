"""v6: saber se um jogo/atalho já está aberto antes de abrir de novo.

Um id (steam_<appid>, epic_/gog_/ubi_/manual_..., ou atalho do tipo programa) é
considerado ABERTO quando existe um processo:
  * com o .exe exato do atalho/jogo adicionado com +; ou
  * cujo .exe fica dentro da pasta de instalação do jogo (installdir da Steam, Epic, GOG,
    Ubisoft, pasta do .exe adicionado); ou
  * cujo nome do .exe é igual ao nome do jogo;
ou quando o mesmo id foi aberto pelo Rannov há menos de 60 s (o jogo ainda está carregando).
Processos do Windows (explorer.exe etc.) nunca contam, para não bloquear atalhos como
"Explorador de arquivos".
"""
import json
import os
import re
import threading
import time

import psutil

from server.plataforma import PASTA_CONFIG

JANELA_LANCAMENTO = 60.0
ARQUIVO_HISTORICO = os.path.join(PASTA_CONFIG, "historico_jogos.json")
RE_JOGO = re.compile(r"^(steam_\d{1,10}|(epic|gog|ubi|manual)_[A-Za-z0-9_.-]{1,40})$")

_trava = threading.Lock()
_lancados = {}                         # id -> time.time() do último "abrir" pelo Rannov
_cache = {"quando": 0.0, "mapa": {}}


def _norm(caminho):
    return os.path.normcase(os.path.normpath(caminho)) if caminho else ""


def _exes_de_atalhos():
    from server import atalhos
    itens, _ = atalhos.ler_atalhos()
    saida = {}
    for i in itens:
        if i.get("tipo") == "programa" and i.get("_caminho"):
            saida[_norm(os.path.expandvars(i["_caminho"]))] = i["id"]
    return saida


def mapa_rodando(forcar=False):
    """{id: [(pid, criado), ...]} dos jogos/atalhos com processo rodando agora (cache 3 s)."""
    agora = time.time()
    with _trava:
        if not forcar and agora - _cache["quando"] < 3.0:
            return _cache["mapa"]
    from server import jogo_atual, programas
    try:
        exes_at = _exes_de_atalhos()
    except Exception:
        exes_at = {}
    try:
        conhecidos = jogo_atual._conhecidos()
    except Exception:
        conhecidos = ([], {}, {})
    mapa = {}
    for proc in psutil.process_iter(["pid", "exe", "name", "create_time"]):
        inf = proc.info
        nome = (inf.get("name") or "").lower()
        if nome in programas.PROTEGIDOS or inf["pid"] in programas.PIDS_SERVIDOR or inf["pid"] in (0, 4):
            continue
        exe = inf.get("exe") or ""
        aid = exes_at.get(_norm(exe)) if exe else None
        if aid is None:
            try:
                info = jogo_atual.jogo_do_exe(exe, inf.get("name"), conhecidos)
            except Exception:
                info = None
            aid = info.get("id") if info else None
        if aid:
            mapa.setdefault(aid, []).append((inf["pid"], inf.get("create_time")))
    with _trava:
        _cache.update(quando=time.time(), mapa=mapa)
    return mapa


def verificar(aid):
    """None se pode abrir; senão {"pids": [...]} (já rodando) ou {"abrindo": s} (aberto há < 60 s)."""
    if not isinstance(aid, str) or aid.startswith("steam_bigpicture") or aid == "steam_biblioteca":
        return None
    procs = mapa_rodando(forcar=True).get(aid)
    if procs:
        return {"pids": [p for p, _ in procs]}
    with _trava:
        t = _lancados.get(aid)
    if t is not None and time.time() - t < JANELA_LANCAMENTO:
        return {"abrindo": int(JANELA_LANCAMENTO - (time.time() - t)) + 1}
    return None


def esquecer(aid):
    """Libera um novo 'abrir' antes dos 60 s (o usuário pediu para tentar de novo)."""
    with _trava:
        _lancados.pop(aid, None)


def marcar_aberto(aid):
    agora = time.time()
    with _trava:
        _lancados[aid] = agora
        _cache["quando"] = 0.0
    if RE_JOGO.match(aid or ""):
        _salvar_historico(aid, agora)


# ---------------------------------------------------------------- histórico (último jogo aberto primeiro)
def historico():
    try:
        with open(ARQUIVO_HISTORICO, encoding="utf-8") as f:
            dados = json.load(f)
    except (OSError, ValueError):
        return {}
    if not isinstance(dados, dict):
        return {}
    return {k: float(v) for k, v in dados.items() if isinstance(k, str) and RE_JOGO.match(k)
            and isinstance(v, (int, float)) and not isinstance(v, bool)}


def _salvar_historico(aid, quando):
    with _trava:
        dados = historico()
        dados[aid] = round(quando, 1)
        dados = dict(sorted(dados.items(), key=lambda kv: -kv[1])[:200])
        tmp = ARQUIVO_HISTORICO + ".tmp"
        try:
            os.makedirs(PASTA_CONFIG, exist_ok=True)
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(dados, f, ensure_ascii=False, indent=1)
            os.replace(tmp, ARQUIVO_HISTORICO)
        except OSError:
            pass
