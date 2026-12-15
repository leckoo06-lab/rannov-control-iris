"""Jogos fora da Steam: Epic Games, GOG, Ubisoft Connect e jogos adicionados à mão.

Segurança: o navegador só envia um *id* para abrir. O que é executado vem
deste PC (manifestos da Epic, registro do Windows ou config/jogos_manuais.json).
Um caminho só entra em jogos_manuais.json depois de validado aqui: absoluto,
local (sem rede), existente e com extensão .exe, .lnk ou .url.
"""
import glob
import hashlib
import json
import os
import re
import secrets
import subprocess
import sys
import tempfile
import threading
import time

from server.plataforma import DESANEXADO, E_WINDOWS, PASTA_CONFIG, PASTA_PROJETO, SEM_JANELA, SIMULAR

ARQUIVO_MANUAIS = os.path.join(PASTA_CONFIG, "jogos_manuais.json")
EXTENSOES = (".exe", ".lnk", ".url")
MAX_MANUAIS = 100
RE_MANUAL = re.compile(r"^manual_[0-9a-f]{8}$")

CHAVE_GOG = r"SOFTWARE\WOW6432Node\GOG.com\Games"
CHAVE_UBI = r"SOFTWARE\WOW6432Node\Ubisoft\Launcher\Installs"


class JogoInvalido(Exception):
    pass


# ---------------------------------------------------------------- registro do Windows (ou arquivo de teste)
def _registro(caminho):
    """{subchave: {valor: dado}} de HKLM\\caminho. Em testes: RANNOV_REG_JSON."""
    teste = os.environ.get("RANNOV_REG_JSON")
    if teste:
        try:
            with open(teste, encoding="utf-8") as f:
                dados = json.load(f).get(caminho) or {}
            return {str(k): v for k, v in dados.items() if isinstance(v, dict)}
        except (OSError, ValueError, AttributeError):
            return {}
    if not E_WINDOWS:
        return {}
    import winreg
    saida = {}
    try:
        raiz = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, caminho)
    except OSError:
        return {}
    with raiz:
        i = 0
        while True:
            try:
                nome = winreg.EnumKey(raiz, i)
            except OSError:
                break
            i += 1
            valores = {}
            try:
                with winreg.OpenKey(raiz, nome) as sub:
                    j = 0
                    while True:
                        try:
                            vn, vd, _ = winreg.EnumValue(sub, j)
                        except OSError:
                            break
                        j += 1
                        if isinstance(vd, str):
                            valores[vn] = vd
            except OSError:
                continue
            saida[nome] = valores
            if len(saida) >= 500:
                break
    return saida


# ---------------------------------------------------------------- detecção
def _pasta_epic():
    teste = os.environ.get("RANNOV_EPIC_DIR")
    if teste:
        return teste
    if not E_WINDOWS:
        return None
    base = os.environ.get("ProgramData", r"C:\ProgramData")
    return os.path.join(base, "Epic", "EpicGamesLauncher", "Data", "Manifests")


def _epic():
    pasta = _pasta_epic()
    if not pasta or not os.path.isdir(pasta):
        return [], False
    jogos = []
    for arq in glob.glob(os.path.join(pasta, "*.item"))[:500]:
        try:
            with open(arq, encoding="utf-8", errors="replace") as f:
                m = json.load(f)
        except (OSError, ValueError):
            continue
        if not isinstance(m, dict) or m.get("bIsIncompleteInstall"):
            continue
        cats = m.get("AppCategories")
        if isinstance(cats, list) and cats and "games" not in cats:
            continue                                # Unreal Engine, plugins etc.
        nome, local = m.get("DisplayName"), m.get("InstallLocation")
        ns, item, app = m.get("CatalogNamespace"), m.get("CatalogItemId"), m.get("AppName")
        if not all(isinstance(x, str) and x for x in (nome, local, ns, item, app)):
            continue
        if not all(re.match(r"^[A-Za-z0-9._-]{1,120}$", x) for x in (ns, item, app)):
            continue
        if not os.path.isdir(local):
            continue
        exe = m.get("LaunchExecutable")
        icone = os.path.join(local, exe) if isinstance(exe, str) and exe and ".." not in exe else None
        jogos.append({
            "id": "epic_" + hashlib.sha1(app.encode()).hexdigest()[:12], "nome": nome.strip()[:60], "origem": "epic",
            "_uri": "com.epicgames.launcher://apps/%s%%3A%s%%3A%s?action=launch&silent=true" % (ns, item, app),
            "_icone": icone, "_pasta": local,
        })
    return jogos, True


def _gog():
    jogos = []
    for gid, v in _registro(CHAVE_GOG).items():
        if not gid.isdigit() or len(gid) > 20:
            continue
        nome, exe = v.get("gameName") or v.get("GAMENAME"), v.get("exe") or v.get("EXE")
        if not isinstance(nome, str) or not nome.strip() or not isinstance(exe, str) or not exe.lower().endswith(".exe"):
            continue
        if not os.path.isfile(exe):
            continue
        pasta = v.get("workingDir") or v.get("path") or os.path.dirname(exe)
        jogos.append({"id": "gog_" + gid, "nome": nome.strip()[:60], "origem": "gog",
                      "_exe": exe, "_cwd": pasta if isinstance(pasta, str) and os.path.isdir(pasta) else os.path.dirname(exe),
                      "_icone": exe, "_pasta": os.path.dirname(exe)})
    return jogos


def _ubisoft():
    jogos = []
    for uid, v in _registro(CHAVE_UBI).items():
        if not uid.isdigit() or len(uid) > 10:
            continue
        pasta = v.get("InstallDir")
        if not isinstance(pasta, str) or not os.path.isdir(pasta):
            continue
        nome = os.path.basename(os.path.normpath(pasta)) or ("Ubisoft %s" % uid)
        jogos.append({"id": "ubi_" + uid, "nome": nome[:60], "origem": "ubisoft",
                      "_uri": "uplay://launch/%s/0" % uid, "_icone": None, "_pasta": pasta})
    return jogos


_cache = {"quando": 0.0, "jogos": [], "fontes": {}}
_trava = threading.Lock()


def detectados(forcar=False):
    with _trava:
        if not forcar and time.time() - _cache["quando"] < 60:
            return [dict(j) for j in _cache["jogos"]], dict(_cache["fontes"])
    epic, tem_epic = _epic()
    gog, ubi = _gog(), _ubisoft()
    vistos, lista = set(), []
    for j in sorted(epic + gog + ubi, key=lambda j: j["nome"].lower()):
        if j["id"] not in vistos:
            vistos.add(j["id"])
            lista.append(j)
    fontes = {"epic": tem_epic, "gog": bool(gog), "ubisoft": bool(ubi)}
    with _trava:
        _cache.update(quando=time.time(), jogos=lista, fontes=fontes)
    return [dict(j) for j in lista], fontes


# ---------------------------------------------------------------- jogos manuais
def _ler_manuais():
    try:
        with open(ARQUIVO_MANUAIS, encoding="utf-8") as f:
            dados = json.load(f)
    except (OSError, ValueError):
        return []
    saida = []
    for j in (dados.get("jogos") if isinstance(dados, dict) else None) or []:
        if (isinstance(j, dict) and isinstance(j.get("id"), str) and RE_MANUAL.match(j["id"])
                and isinstance(j.get("nome"), str) and isinstance(j.get("caminho"), str)):
            saida.append({"id": j["id"], "nome": j["nome"][:40], "caminho": j["caminho"]})
    return saida[:MAX_MANUAIS]


def _gravar_manuais(jogos):
    os.makedirs(PASTA_CONFIG, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=PASTA_CONFIG, prefix="jogos-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump({"jogos": jogos}, f, ensure_ascii=False, indent=2)
        os.replace(tmp, ARQUIVO_MANUAIS)
    except Exception:
        if os.path.exists(tmp):
            os.remove(tmp)
        raise


def validar_caminho(caminho):
    """Caminho normalizado ou JogoInvalido com o motivo."""
    if not isinstance(caminho, str):
        raise JogoInvalido("Informe o caminho do arquivo")
    c = caminho.strip().strip('"').strip("'").strip()
    if not c or len(c) > 400 or "\x00" in c or any(ord(ch) < 32 for ch in c):
        raise JogoInvalido("Caminho inválido")
    if c.startswith(("\\\\", "//")):
        raise JogoInvalido("Caminhos de rede não são aceitos; use um arquivo deste PC")
    if E_WINDOWS:
        if not re.match(r"^[A-Za-z]:[\\/]", c):
            raise JogoInvalido("Use o caminho completo, ex.: C:\\Jogos\\Jogo\\jogo.exe")
    elif not os.path.isabs(c):
        raise JogoInvalido("Use o caminho completo do arquivo")
    c = os.path.normpath(c)
    if not c.lower().endswith(EXTENSOES):
        raise JogoInvalido("O arquivo precisa ser .exe, .lnk ou .url")
    if not os.path.isfile(c):
        raise JogoInvalido("Arquivo não encontrado neste PC")
    return c


def _nome_padrao(caminho):
    base = os.path.splitext(os.path.basename(caminho))[0]
    return base.replace("_", " ").strip()[:40] or "Jogo"


def _validar_nome(nome, caminho):
    if nome is None or (isinstance(nome, str) and not nome.strip()):
        return _nome_padrao(caminho)
    if not isinstance(nome, str) or len(nome.strip()) > 40 or any(ord(ch) < 32 for ch in nome):
        raise JogoInvalido("Nome deve ter de 1 a 40 caracteres")
    return nome.strip()


def adicionar_manual(caminho, nome=None):
    c = validar_caminho(caminho)
    with _trava:
        jogos = _ler_manuais()
        if any(os.path.normcase(j["caminho"]) == os.path.normcase(c) for j in jogos):
            raise JogoInvalido("Esse arquivo já está na lista")
        if len(jogos) >= MAX_MANUAIS:
            raise JogoInvalido("Limite de %d jogos adicionados" % MAX_MANUAIS)
        ids = {j["id"] for j in jogos}
        novo_id = "manual_" + secrets.token_hex(4)
        while novo_id in ids:
            novo_id = "manual_" + secrets.token_hex(4)
        jogo = {"id": novo_id, "nome": _validar_nome(nome, c), "caminho": c}
        jogos.append(jogo)
        _gravar_manuais(jogos)
    return _publico_manual(jogo)


def renomear_manual(jid, nome):
    with _trava:
        jogos = _ler_manuais()
        jogo = next((j for j in jogos if j["id"] == jid), None)
        if jogo is None:
            raise KeyError(jid)
        if not isinstance(nome, str) or not nome.strip():
            raise JogoInvalido("Nome deve ter de 1 a 40 caracteres")
        jogo["nome"] = _validar_nome(nome, jogo["caminho"])
        _gravar_manuais(jogos)
    return _publico_manual(jogo)


def remover_manual(jid):
    with _trava:
        jogos = _ler_manuais()
        jogo = next((j for j in jogos if j["id"] == jid), None)
        if jogo is None:
            raise KeyError(jid)
        _gravar_manuais([j for j in jogos if j["id"] != jid])
    return jogo["nome"]


def _publico_manual(j):
    return {"id": j["id"], "nome": j["nome"], "origem": "manual",
            "arquivo": os.path.basename(j["caminho"]), "existe": os.path.isfile(j["caminho"])}


# ---------------------------------------------------------------- lista pública, ícones e abrir
def publico():
    det, fontes = detectados()
    return {
        "detectados": [{"id": j["id"], "nome": j["nome"], "origem": j["origem"], "icone": E_WINDOWS and bool(j.get("_icone"))} for j in det],
        "manuais": [dict(m, icone=E_WINDOWS and m["existe"]) for m in (_publico_manual(j) for j in _ler_manuais())],
        "fontes": fontes,
        "suporte_seletor": publico_seletor(),
    }


def caminho_icone(jid):
    if isinstance(jid, str) and RE_MANUAL.match(jid):
        j = next((j for j in _ler_manuais() if j["id"] == jid), None)
        return j["caminho"] if j else None
    det, _ = detectados()
    j = next((j for j in det if j["id"] == jid), None)
    return j.get("_icone") if j else None


def eh_id(aid):
    return isinstance(aid, str) and aid.startswith(("epic_", "gog_", "ubi_", "manual_"))


def _iniciar(caminho, cwd=None):
    if SIMULAR:
        return
    if not E_WINDOWS:
        raise JogoInvalido("Abrir jogos só funciona no Windows")
    if caminho.lower().endswith(".exe"):
        subprocess.Popen([caminho], cwd=cwd or os.path.dirname(caminho) or None, creationflags=DESANEXADO,
                         close_fds=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    else:
        os.startfile(caminho)  # noqa: S606 — .lnk/.url validado e salvo neste PC


def abrir(aid):
    """Abre pelo id. Devolve o nome. KeyError = id desconhecido."""
    if RE_MANUAL.match(aid):
        j = next((j for j in _ler_manuais() if j["id"] == aid), None)
        if j is None:
            raise KeyError(aid)
        if not os.path.isfile(j["caminho"]) or not j["caminho"].lower().endswith(EXTENSOES):
            raise JogoInvalido("Arquivo não encontrado neste PC: %s" % os.path.basename(j["caminho"]))
        _iniciar(j["caminho"])
        return j["nome"]
    det, _ = detectados()
    j = next((j for j in det if j["id"] == aid), None)
    if j is None:
        raise KeyError(aid)
    if "_uri" in j:
        if not SIMULAR:
            if not E_WINDOWS:
                raise JogoInvalido("Abrir jogos só funciona no Windows")
            os.startfile(j["_uri"])  # noqa: S606 — uri montada aqui a partir do manifesto
    else:
        if not os.path.isfile(j["_exe"]):
            raise JogoInvalido("Jogo não encontrado neste PC")
        _iniciar(j["_exe"], j.get("_cwd"))
    return j["nome"]


# ---------------------------------------------------------------- janela "Abrir arquivo" no PC
_seletor = {"estado": "parado", "mensagem": "", "jogo": None, "inicio": 0.0}
_trava_sel = threading.Lock()
TEMPO_SELETOR = 300


def estado_seletor():
    with _trava_sel:
        return {k: v for k, v in _seletor.items() if k != "inicio"}


def _executar_seletor():
    teste = os.environ.get("RANNOV_SELETOR_SIM") if SIMULAR else None
    try:
        if teste is not None:
            time.sleep(1.0)
            saida = {"cancelado": True} if teste == "cancelar" else {"caminho": teste}
        else:
            r = subprocess.run([sys.executable, "-m", "server.ferramenta_windows", "escolher"], cwd=PASTA_PROJETO,
                               capture_output=True, text=True, timeout=TEMPO_SELETOR, creationflags=SEM_JANELA,
                               errors="replace")
            linhas = [l for l in r.stdout.splitlines() if l.strip().startswith("{")]
            saida = json.loads(linhas[-1]) if linhas else {"erro": "A janela de escolha falhou"}
    except subprocess.TimeoutExpired:
        saida = {"erro": "Tempo esgotado (5 min) — escolha de novo"}
    except (OSError, ValueError) as e:
        saida = {"erro": "A janela de escolha falhou: %s" % e.__class__.__name__}
    novo = {"estado": "erro", "mensagem": "", "jogo": None}
    if saida.get("cancelado"):
        novo.update(estado="cancelado", mensagem="Escolha cancelada no PC")
    elif isinstance(saida.get("caminho"), str):
        try:
            novo.update(estado="ok", jogo=adicionar_manual(saida["caminho"]), mensagem="Jogo adicionado")
        except JogoInvalido as e:
            novo.update(mensagem=str(e))
    else:
        novo.update(mensagem=str(saida.get("erro") or "Falha desconhecida"))
    with _trava_sel:
        _seletor.update(novo)


def abrir_seletor():
    """Abre a janela de escolha no PC (uma por vez). Devolve False se já há uma aberta."""
    if not publico_seletor():
        raise JogoInvalido("A janela de escolha só abre no Windows")
    with _trava_sel:
        if _seletor["estado"] == "aberto" and time.time() - _seletor["inicio"] < TEMPO_SELETOR + 10:
            return False
        _seletor.update(estado="aberto", mensagem="Escolha o arquivo na tela do PC", jogo=None, inicio=time.time())
    threading.Thread(target=_executar_seletor, name="rannov-seletor", daemon=True).start()
    return True


def publico_seletor():
    return E_WINDOWS or (SIMULAR and os.environ.get("RANNOV_SELETOR_SIM") is not None)
