"""Jogo em primeiro plano (Modo Jogar, v5).

Como decide, em ordem:
  1. Janela em primeiro plano no PC (GetForegroundWindow -> PID).
  2. O executável desse PID fica dentro da pasta de um jogo conhecido
     (Steam - todas as bibliotecas -, Epic, GOG, Ubisoft ou um jogo adicionado com +)?
     -> jogo conhecido.
  3. Qualquer pasta "steamapps\\common\\<jogo>" -> jogo da Steam (nome da pasta).
  4. Nome do processo / título da janela igual ao nome de um jogo conhecido -> conhecido.
  5. Janela ocupando o monitor inteiro (tela cheia) -> PALPITE (marcado como palpite).
  Se a janela da frente deixar de ser jogo, mas o último jogo detectado continua
  rodando (mesmo PID e mesma hora de criação), ele continua aparecendo, marcado
  como "em segundo plano".

Só lê informações; não altera nada no PC.
"""
import glob
import os
import re
import threading
import time
import unicodedata

import psutil

from server import atalhos, jogos, programas, telemetria
from server.plataforma import E_WINDOWS, SIMULAR

_trava = threading.Lock()
_cache = {"carimbo": None, "pastas": [], "nomes": {}, "exes": {}}
_ultimo = {}

CLASSES_IGNORADAS = {"progman", "workerw", "shell_traywnd", "shell_secondarytraywnd", "windows.ui.core.corewindow"}


def _norm_nome(texto):
    texto = unicodedata.normalize("NFKD", str(texto or ""))
    texto = "".join(c for c in texto if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", "", texto.lower())


def _norm_pasta(caminho):
    return os.path.normcase(os.path.normpath(caminho)).rstrip("\\/") + os.sep


def _pasta_especifica(caminho):
    """Evita casar pastas largas demais (raiz do disco, C:\\Games, Desktop...)."""
    partes = [p for p in re.split(r"[\\/]+", os.path.normpath(caminho)) if p and not p.endswith(":")]
    if len(partes) < 2:
        return False
    return partes[-1].lower() not in ("desktop", "área de trabalho", "downloads", "documents", "documentos", "games", "jogos")


def _steam_pastas():
    """[(pasta, appid, nome)] lendo o installdir dos appmanifest de todas as bibliotecas."""
    steam = atalhos.pasta_steam()
    if not steam:
        return []
    saida = []
    for lib in atalhos._bibliotecas(steam):
        for manifesto in glob.glob(os.path.join(lib, "steamapps", "appmanifest_*.acf"))[:2000]:
            try:
                texto = open(manifesto, encoding="utf-8", errors="replace").read()
            except OSError:
                continue
            appid, nome, inst = atalhos._campo(texto, "appid"), atalhos._campo(texto, "name"), atalhos._campo(texto, "installdir")
            if appid and appid.isdigit() and nome and inst and ".." not in inst:
                saida.append((os.path.join(lib, "steamapps", "common", inst), int(appid), nome[:60]))
    return saida


def _carimbo():
    """Muda quando a lista de jogos muda (Steam/lojas relidas ou jogo adicionado com +)."""
    try:
        mt = os.path.getmtime(jogos.ARQUIVO_MANUAIS)
    except OSError:
        mt = 0
    return (atalhos._cache.get("quando"), jogos._cache.get("quando"), mt)


def _conhecidos():
    atalhos.jogos_steam()
    jogos.detectados()
    carimbo = _carimbo()
    with _trava:
        if _cache.get("carimbo") == carimbo:
            return _cache["pastas"], _cache["nomes"], _cache["exes"]
    pastas, nomes, exes = [], {}, {}

    def junta(info, pasta=None, exe=None):
        if pasta and _pasta_especifica(pasta):
            pastas.append((_norm_pasta(pasta), info))
        if exe:
            exes[os.path.normcase(os.path.normpath(exe))] = info
        n = _norm_nome(info["nome"])
        if len(n) >= 3:
            nomes.setdefault(n, info)

    _, steam = atalhos.jogos_steam()          # já sem Proton, redistribuíveis etc.
    por_appid = {j["appid"]: {"id": j["id"], "nome": j["nome"], "origem": "steam", "appid": j["appid"], "capa": bool(j.get("capa"))}
                 for j in steam}
    for pasta, appid, _nome in _steam_pastas():
        if appid in por_appid:
            junta(por_appid[appid], pasta)
    for info in por_appid.values():
        junta(info)
    det, _ = jogos.detectados()
    for j in det:
        junta({"id": j["id"], "nome": j["nome"], "origem": j["origem"], "icone": bool(j.get("_icone"))}, j.get("_pasta"))
    for j in jogos._ler_manuais():
        info = {"id": j["id"], "nome": j["nome"], "origem": "manual", "icone": True}
        c = j["caminho"]
        if c.lower().endswith(".exe"):
            junta(info, os.path.dirname(c), c)
        else:
            junta(info)                    # .lnk / .url: só pelo nome
            stem = _norm_nome(os.path.splitext(os.path.basename(c))[0])
            if len(stem) >= 3:
                nomes.setdefault(stem, info)
    pastas.sort(key=lambda p: -len(p[0]))      # pasta mais específica primeiro
    with _trava:
        _cache.update(carimbo=_carimbo(), pastas=pastas, nomes=nomes, exes=exes)
    return pastas, nomes, exes


def _janela_frente():
    """(pid, título, tela_cheia) da janela em primeiro plano, ou None."""
    if E_WINDOWS:
        import ctypes
        from ctypes import wintypes
        u32 = ctypes.WinDLL("user32")
        try:   # coordenadas reais mesmo com escala de tela (só nesta thread)
            u32.SetThreadDpiAwarenessContext.restype = ctypes.c_void_p
            u32.SetThreadDpiAwarenessContext.argtypes = [ctypes.c_void_p]
            u32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))
        except AttributeError:
            pass
        u32.GetForegroundWindow.restype = wintypes.HWND
        u32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
        u32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
        u32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
        u32.MonitorFromWindow.restype = wintypes.HANDLE

        class MONITORINFO(ctypes.Structure):
            _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT),
                        ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD)]

        u32.GetMonitorInfoW.argtypes = [wintypes.HANDLE, ctypes.POINTER(MONITORINFO)]
        hwnd = u32.GetForegroundWindow()
        if not hwnd:
            return None
        pid = wintypes.DWORD()
        u32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        classe = ctypes.create_unicode_buffer(256)
        u32.GetClassNameW(hwnd, classe, 256)
        titulo = ctypes.create_unicode_buffer(512)
        u32.GetWindowTextW(hwnd, titulo, 512)
        cheia = False
        if classe.value.lower() not in CLASSES_IGNORADAS:
            r, mi = wintypes.RECT(), MONITORINFO()
            mi.cbSize = ctypes.sizeof(MONITORINFO)
            mon = u32.MonitorFromWindow(hwnd, 2)          # MONITOR_DEFAULTTONEAREST
            if u32.GetWindowRect(hwnd, ctypes.byref(r)) and mon and u32.GetMonitorInfoW(mon, ctypes.byref(mi)):
                m = mi.rcMonitor
                cheia = r.left <= m.left and r.top <= m.top and r.right >= m.right and r.bottom >= m.bottom
        return pid.value, titulo.value, cheia
    if SIMULAR:
        js = programas._janelas_simuladas()
        if not js:
            return None
        pid = programas._pid_frente()
        titulo = next((t for _, p, t in js if p == pid), js[0][2])
        return pid, titulo, True          # em teste a janela "da frente" finge estar em tela cheia
    return None


def _exe(proc):
    try:
        return proc.exe() or ""
    except psutil.Error:
        return ""


def jogo_do_exe(exe, nome_proc=None, conhecidos=None):
    """Info do jogo conhecido dono deste executável (pelo .exe adicionado com +, pela pasta
    de instalação, pela pasta steamapps/common ou pelo nome do .exe igual ao do jogo), ou None."""
    pastas, nomes, exes = conhecidos or _conhecidos()
    if exe:
        alvo = os.path.normcase(os.path.normpath(exe))
        if alvo in exes:
            return exes[alvo]
        for pasta, info in pastas:
            if alvo.startswith(pasta):
                return info
        m = re.search(r"[\\/]steamapps[\\/]common[\\/]([^\\/]+)[\\/]", exe, re.IGNORECASE)
        if m:
            return {"id": None, "nome": m.group(1)[:60], "origem": "steam"}
        if not nome_proc:
            nome_proc = os.path.basename(exe)
    n = _norm_nome(os.path.splitext(nome_proc or "")[0])
    if len(n) >= 4 and n in nomes:
        return nomes[n]
    return None


def _classificar(proc, titulo, cheia):
    """(info_do_jogo, como, palpite) ou None."""
    pastas, nomes, exes = _conhecidos()
    exe = _exe(proc)
    if exe:
        alvo = os.path.normcase(os.path.normpath(exe))
        if alvo in exes:
            return exes[alvo], "arquivo adicionado com +", False
        for pasta, info in pastas:
            if alvo.startswith(pasta):
                return info, "pasta do jogo (%s)" % ORIGEM.get(info["origem"], info["origem"]), False
        m = re.search(r"[\\/]steamapps[\\/]common[\\/]([^\\/]+)[\\/]", exe, re.IGNORECASE)
        if m:
            return {"id": None, "nome": m.group(1)[:60], "origem": "steam"}, "pasta da Steam", False
    try:
        nome_proc = os.path.splitext(proc.name() or "")[0]
    except psutil.Error:
        nome_proc = ""
    for candidato in (titulo, nome_proc):
        n = _norm_nome(candidato)
        if len(n) >= 3 and n in nomes:
            return nomes[n], "nome da janela", False
    if cheia:
        if programas.motivo_protecao(proc):
            return None
        nome = programas._nome_amigavel(proc.name() or "?")
        return {"id": None, "nome": (titulo or nome or "?")[:60], "origem": "palpite"}, "tela cheia", True
    return None


ORIGEM = {"steam": "Steam", "epic": "Epic", "gog": "GOG", "ubisoft": "Ubisoft", "manual": "adicionado por você", "palpite": "tela cheia"}


def _montar(proc, info, como, palpite, titulo, em_frente):
    mapa = telemetria.mapa_processos().get(proc.pid, {})
    try:
        criado = proc.create_time()
        ram = proc.memory_info().rss / 1024 / 1024
        threads = proc.num_threads()
    except psutil.Error:
        return None
    return {
        "nome": info["nome"], "id": info.get("id"), "origem": info["origem"],
        "origem_nome": ORIGEM.get(info["origem"], info["origem"]),
        "appid": info.get("appid"), "capa": bool(info.get("capa")), "icone_jogo": bool(info.get("icone")) and E_WINDOWS,
        "palpite": palpite, "como": como, "em_frente": em_frente,
        "titulo": (titulo or "")[:120], "pid": proc.pid, "criado": round(criado, 3),
        "executavel": (proc.name() or "")[:80],
        "rodando_s": max(0, int(time.time() - criado)),
        "cpu": mapa.get("cpu"), "memoria_mb": round(ram), "threads": threads,
    }


def detectar():
    """{"jogo": {...} | None, "frente": {"nome", "pid"} | None}"""
    frente = _janela_frente()
    resumo = None
    if frente:
        pid, titulo, cheia = frente
        try:
            proc = psutil.Process(pid)
            resumo = {"nome": programas._nome_amigavel(proc.name() or "?")[:60],
                      "pid": pid, "titulo": (titulo or "")[:120], "tela_cheia": bool(cheia)}
            achado = _classificar(proc, titulo, cheia)
        except psutil.Error:
            achado = None
        if achado:
            info, como, palpite = achado
            jogo = _montar(proc, info, como, palpite, titulo, True)
            if jogo:
                with _trava:
                    _ultimo.clear()
                    _ultimo.update(pid=jogo["pid"], criado=jogo["criado"], info=info, como=como, palpite=palpite, titulo=titulo)
                return {"jogo": jogo, "frente": resumo}
    with _trava:
        ult = dict(_ultimo)
    if ult:
        try:
            proc = psutil.Process(ult["pid"])
            if abs(proc.create_time() - ult["criado"]) < 0.01:
                jogo = _montar(proc, ult["info"], ult["como"], ult["palpite"], ult["titulo"], False)
                if jogo:
                    return {"jogo": jogo, "frente": resumo}
        except psutil.Error:
            pass
        with _trava:
            _ultimo.clear()
    return {"jogo": None, "frente": resumo}


def suportado():
    return E_WINDOWS or SIMULAR
