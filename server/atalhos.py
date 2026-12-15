"""Atalhos (config/atalhos.json), jogos da Steam e (v5) outros jogos via server/jogos.py.

Segurança: o navegador só envia um *id*. O que é executado vem sempre deste
computador (atalhos.json ou manifestos da Steam) — nunca um caminho ou
comando vindo da rede.
"""
import glob
import json
import os
import re
import subprocess
import threading
import time

from server import jogos as outros_jogos
from server.plataforma import DESANEXADO, E_WINDOWS, PASTA_CONFIG, SIMULAR

ARQUIVO_ATALHOS = os.path.join(PASTA_CONFIG, "atalhos.json")
RE_ID = re.compile(r"^[a-z0-9][a-z0-9_-]{0,39}$")
# ferramentas que a Steam instala e não são jogos
NAO_JOGOS = {228980, 1070560, 1391110, 1628350, 1493710, 1826330, 2180100, 250820, 1007, 2371090}
# v5: a calculadora saiu dos atalhos (pedido do usuário). Também é filtrada de
# atalhos.json já existentes, para não precisar editar o arquivo à mão.
IDS_REMOVIDOS = {"calc", "calculadora"}
PALAVRAS_NAO_JOGO = ("redistributable", "steamworks common", "proton", "steam linux runtime", "steamvr")

ESPECIAIS = {
    "steam_bigpicture": {"id": "steam_bigpicture", "nome": "Steam Big Picture", "tipo": "steam_especial", "uri": "steam://open/bigpicture"},
    "steam_biblioteca": {"id": "steam_biblioteca", "nome": "Biblioteca Steam", "tipo": "steam_especial", "uri": "steam://open/games"},
}


class AtalhoInvalido(Exception):
    pass


# ---------------------------------------------------------------- atalhos.json
def ler_atalhos():
    """Lista validada de atalhos do usuário. Itens inválidos são ignorados (com motivo)."""
    try:
        with open(ARQUIVO_ATALHOS, encoding="utf-8") as f:
            dados = json.load(f)
    except FileNotFoundError:
        return [], []
    except (OSError, ValueError) as erro:
        return [], ["atalhos.json inválido: %s" % erro]
    itens, avisos, ids = [], [], set()
    for bruto in (dados.get("atalhos") if isinstance(dados, dict) else None) or []:
        if not isinstance(bruto, dict):
            continue
        if bruto.get("id") in IDS_REMOVIDOS or str(bruto.get("caminho") or "").lower().replace("/", "\\").endswith(("\\calc.exe",)) or str(bruto.get("caminho") or "").lower() == "calc.exe":
            continue
        aid, nome, tipo = bruto.get("id"), bruto.get("nome"), bruto.get("tipo")
        if not isinstance(aid, str) or not RE_ID.match(aid) or aid in ids or aid.startswith(("steam_", "epic_", "gog_", "ubi_", "manual_")):
            avisos.append("id inválido ou repetido: %r" % (aid,))
            continue
        if not isinstance(nome, str) or not nome.strip():
            avisos.append("%s: falta nome" % aid)
            continue
        item = {"id": aid, "nome": nome.strip()[:40], "tipo": tipo, "grupo": str(bruto.get("grupo") or "Apps")[:24]}
        if tipo == "programa":
            caminho = bruto.get("caminho")
            args = bruto.get("argumentos", [])
            if not isinstance(caminho, str) or not caminho or not isinstance(args, list) or not all(isinstance(a, str) for a in args):
                avisos.append("%s: caminho/argumentos inválidos" % aid)
                continue
            item["_caminho"], item["_argumentos"] = caminho, args
        elif tipo == "uri":
            uri = bruto.get("uri")
            if not isinstance(uri, str) or not re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:", uri) or uri.lower().startswith(("file:", "javascript:")):
                avisos.append("%s: uri inválida" % aid)
                continue
            item["_uri"] = uri
        else:
            avisos.append("%s: tipo deve ser 'programa' ou 'uri'" % aid)
            continue
        ids.add(aid)
        itens.append(item)
    return itens, avisos


# ---------------------------------------------------------------- Steam
def pasta_steam():
    teste = os.environ.get("RANNOV_STEAM_DIR")       # só para testes
    if teste:
        return teste if os.path.isdir(teste) else None
    if not E_WINDOWS:
        return None
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as chave:
            caminho, _ = winreg.QueryValueEx(chave, "SteamPath")
            caminho = os.path.normpath(caminho)
            if os.path.isdir(caminho):
                return caminho
    except OSError:
        pass
    for p in (r"C:\Program Files (x86)\Steam", r"C:\Program Files\Steam"):
        if os.path.isdir(p):
            return p
    return None


def _bibliotecas(steam):
    libs = [steam]
    vdf = os.path.join(steam, "steamapps", "libraryfolders.vdf")
    try:
        texto = open(vdf, encoding="utf-8", errors="replace").read()
    except OSError:
        return libs
    achados = re.findall(r'"path"\s+"([^"]+)"', texto) or re.findall(r'^\s*"\d+"\s+"([^"]+)"', texto, re.M)
    for c in achados:
        c = os.path.normpath(c.replace("\\\\", "\\"))
        if c not in libs and os.path.isdir(c):
            libs.append(c)
    return libs


def _campo(texto, nome):
    m = re.search(r'"%s"\s+"([^"]*)"' % nome, texto, re.IGNORECASE)
    return m.group(1) if m else None


_cache = {"quando": 0.0, "jogos": [], "steam": None}
_trava = threading.Lock()


def jogos_steam(forcar=False):
    with _trava:
        if not forcar and time.time() - _cache["quando"] < 60:
            return _cache["steam"], [dict(j) for j in _cache["jogos"]]
    steam = pasta_steam()
    jogos = {}
    if steam:
        for lib in _bibliotecas(steam):
            for manifesto in glob.glob(os.path.join(lib, "steamapps", "appmanifest_*.acf")):
                try:
                    texto = open(manifesto, encoding="utf-8", errors="replace").read()
                except OSError:
                    continue
                appid, nome, flags = _campo(texto, "appid"), _campo(texto, "name"), _campo(texto, "StateFlags")
                if not appid or not appid.isdigit() or not nome:
                    continue
                appid = int(appid)
                if appid in NAO_JOGOS or any(p in nome.lower() for p in PALAVRAS_NAO_JOGO):
                    continue
                ultimo = _campo(texto, "LastPlayed") or "0"
                jogos[appid] = {"id": "steam_%d" % appid, "appid": appid, "nome": nome[:60],
                                "instalado": flags is not None and flags.isdigit() and int(flags) & 4 == 4,
                                "ultimo_jogo": int(ultimo) if ultimo.isdigit() else 0,
                                "capa": _capa(steam, appid) is not None}
    lista = sorted(jogos.values(), key=lambda j: (-j["ultimo_jogo"], j["nome"].lower()))
    with _trava:
        _cache.update(quando=time.time(), jogos=lista, steam=steam)
    return steam, [dict(j) for j in lista]


def _capa(steam, appid):
    base = os.path.join(steam, "appcache", "librarycache")
    candidatos = [os.path.join(base, "%d_library_600x900.jpg" % appid),
                  os.path.join(base, str(appid), "library_600x900.jpg")]
    candidatos += glob.glob(os.path.join(base, str(appid), "*", "library_600x900.jpg"))
    candidatos += [os.path.join(base, "%d_header.jpg" % appid), os.path.join(base, str(appid), "header.jpg")]
    candidatos += glob.glob(os.path.join(base, str(appid), "*", "header.jpg"))
    for c in candidatos:
        if os.path.isfile(c):
            return c
    return None


def caminho_capa(appid):
    steam, jogos = jogos_steam()
    if not steam or not any(j["appid"] == appid for j in jogos):
        return None
    return _capa(steam, appid)


# ---------------------------------------------------------------- abrir
def publico():
    """O que o navegador pode ver (sem caminhos do disco)."""
    itens, avisos = ler_atalhos()
    steam, jogos = jogos_steam()
    return {
        "atalhos": [{k: v for k, v in i.items() if not k.startswith("_")} for i in itens],
        "avisos": avisos,
        "steam": {"disponivel": steam is not None, "jogos": jogos,
                  "especiais": [dict(e) for e in ESPECIAIS.values()] if steam else []},
        "jogos": outros_jogos.publico(),
    }


def _abrir_uri(uri):
    if SIMULAR:
        return
    if not E_WINDOWS:
        raise AtalhoInvalido("Abrir aplicativos só funciona no Windows")
    os.startfile(uri)  # noqa: S606 — uri vem deste PC


def abrir(aid):
    """Abre pelo id. Retorna o nome aberto. KeyError = id desconhecido."""
    if not isinstance(aid, str) or len(aid) > 48:
        raise KeyError(aid)
    if outros_jogos.eh_id(aid):
        try:
            return outros_jogos.abrir(aid)
        except outros_jogos.JogoInvalido as erro:
            raise AtalhoInvalido(str(erro))
    if aid in ESPECIAIS:
        if not pasta_steam():
            raise KeyError(aid)
        _abrir_uri(ESPECIAIS[aid]["uri"])
        return ESPECIAIS[aid]["nome"]
    m = re.match(r"^steam_(\d{1,10})$", aid)
    if m:
        appid = int(m.group(1))
        _, jogos = jogos_steam()
        jogo = next((j for j in jogos if j["appid"] == appid), None)
        if jogo is None:
            raise KeyError(aid)
        _abrir_uri("steam://rungameid/%d" % appid)
        return jogo["nome"]
    itens, _ = ler_atalhos()
    item = next((i for i in itens if i["id"] == aid), None)
    if item is None:
        raise KeyError(aid)
    if item["tipo"] == "uri":
        _abrir_uri(item["_uri"])
    else:
        caminho = os.path.expandvars(item["_caminho"])
        if not os.path.isfile(caminho):
            raise AtalhoInvalido("Programa não encontrado neste PC: %s" % os.path.basename(caminho))
        if not SIMULAR:
            if not E_WINDOWS:
                raise AtalhoInvalido("Abrir aplicativos só funciona no Windows")
            subprocess.Popen([caminho] + item["_argumentos"], cwd=os.path.dirname(caminho) or None,
                             creationflags=DESANEXADO, close_fds=True,
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return item["nome"]
