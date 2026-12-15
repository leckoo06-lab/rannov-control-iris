"""Programas abertos (janelas visíveis), processos em segundo plano e fechar com segurança.

Regras (sempre checadas no servidor, nunca confiando no navegador):
  * só processos do MESMO usuário do Windows que roda o Rannov;
  * nunca processos de sessão 0 (serviços), do sistema ou da lista PROTEGIDOS;
  * nunca o próprio servidor do Rannov (nem quem o iniciou);
  * o PID vem junto com o instante de criação do processo, para não fechar
    outro programa que tenha reaproveitado o mesmo PID.
"""
import concurrent.futures
import os
import sys
import threading
import time

import psutil

from server import telemetria
from server.plataforma import E_WINDOWS, SIMULAR

PROTEGIDOS = {
    "explorer.exe", "csrss.exe", "winlogon.exe", "lsass.exe", "services.exe", "svchost.exe", "dwm.exe",
    "system", "system idle process", "registry", "memory compression", "secure system", "smss.exe",
    "wininit.exe", "fontdrvhost.exe", "sihost.exe", "ctfmon.exe", "taskhostw.exe", "conhost.exe",
    "runtimebroker.exe", "startmenuexperiencehost.exe", "shellexperiencehost.exe", "searchhost.exe",
    "searchapp.exe", "textinputhost.exe", "lockapp.exe", "logonui.exe", "userinit.exe", "dllhost.exe",
    "securityhealthsystray.exe", "securityhealthservice.exe", "msmpeng.exe", "audiodg.exe",
    "applicationframehost.exe", "wudfhost.exe", "spoolsv.exe",
}
MARCA_SIMULADA = "rannov-sim-janela"     # só em testes (RANNOV_SIMULAR=1 fora do Windows)
SIM_FRENTE = {"pid": None}               # só em testes: qual janela simulada está "na frente"


class ErroProg(Exception):
    def __init__(self, status, mensagem):
        super().__init__(mensagem)
        self.status = status
        self.mensagem = mensagem


def _usuario_atual():
    try:
        return psutil.Process(os.getpid()).username()
    except psutil.Error:
        return None


USUARIO = _usuario_atual()


def _pids_do_servidor():
    pids = {os.getpid()}
    try:
        for p in psutil.Process(os.getpid()).parents():
            pids.add(p.pid)
    except psutil.Error:
        pass
    return pids


PIDS_SERVIDOR = _pids_do_servidor()


def _sessao_windows(pid):
    import ctypes
    from ctypes import wintypes
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.ProcessIdToSessionId.argtypes = [wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)]
    sess = wintypes.DWORD()
    if not k32.ProcessIdToSessionId(pid, ctypes.byref(sess)):
        return None
    return sess.value


def motivo_protecao(proc):
    """None se pode ser fechado/alterado; senão o motivo (texto curto)."""
    pid = proc.pid
    if pid in (0, 4) or pid in PIDS_SERVIDOR:
        return "sistema" if pid in (0, 4) else "servidor do Rannov"
    try:
        nome = (proc.name() or "").lower()
        if nome in PROTEGIDOS:
            return "processo do Windows"
        try:
            cmd = " ".join(proc.cmdline()).lower()
        except psutil.AccessDenied:
            cmd = ""
        if "server.main" in cmd or "iniciar.ps1" in cmd or "iniciar.vbs" in cmd:
            return "servidor do Rannov"
        try:
            dono = proc.username()
        except psutil.AccessDenied:
            return "processo do sistema"
        if USUARIO is None or dono != USUARIO:
            return "outro usuário / sistema"
        if E_WINDOWS:
            sess = _sessao_windows(pid)
            if sess is None or sess == 0:
                return "sessão 0 (serviço)"
    except psutil.NoSuchProcess:
        return "já foi fechado"
    except psutil.Error:
        return "sem acesso"
    return None


# ---------------------------------------------------------------- janelas
def _janelas_windows():
    """[(hwnd, pid, titulo)] das janelas top-level visíveis, com título, que aparecem na barra de tarefas."""
    import ctypes
    from ctypes import wintypes
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    try:
        dwm = ctypes.WinDLL("dwmapi")
    except OSError:
        dwm = None
    WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    user32.EnumWindows.argtypes = [WNDENUMPROC, wintypes.LPARAM]
    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
    user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user32.GetWindow.argtypes = [wintypes.HWND, wintypes.UINT]
    user32.GetWindow.restype = wintypes.HWND
    user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.GetWindowLongW.restype = wintypes.LONG
    saida = []

    def visitar(hwnd, _):
        try:
            if not user32.IsWindowVisible(hwnd):
                return True
            tam = user32.GetWindowTextLengthW(hwnd)
            if tam <= 0:
                return True
            if user32.GetWindow(hwnd, 4):                      # GW_OWNER: janela secundária/diálogo
                return True
            if user32.GetWindowLongW(hwnd, -20) & 0x00000080:  # GWL_EXSTYLE & WS_EX_TOOLWINDOW
                return True
            if dwm is not None:                                # janelas "fantasma" de apps UWP
                oculta = ctypes.c_int(0)
                if dwm.DwmGetWindowAttribute(hwnd, 14, ctypes.byref(oculta), ctypes.sizeof(oculta)) == 0 and oculta.value:
                    return True
            buf = ctypes.create_unicode_buffer(tam + 1)
            user32.GetWindowTextW(hwnd, buf, tam + 1)
            pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            saida.append((hwnd, pid.value, buf.value))
        except Exception:
            pass
        return True

    cb = WNDENUMPROC(visitar)
    user32.EnumWindows(cb, 0)
    return saida


def _janelas_simuladas():
    saida = []
    for p in psutil.process_iter(["pid", "cmdline"]):
        cmd = p.info["cmdline"] or []
        if MARCA_SIMULADA in cmd:
            i = cmd.index(MARCA_SIMULADA)
            titulo = cmd[i + 1] if i + 1 < len(cmd) else "Janela"
            saida.append((None, p.info["pid"], titulo))
    return saida


def suportado():
    return E_WINDOWS or SIMULAR


def janelas():
    if E_WINDOWS:
        return _janelas_windows()
    if SIMULAR:
        return _janelas_simuladas()
    return []


def _nome_amigavel(nome):
    return nome[:-4] if nome.lower().endswith(".exe") else nome


def _info(proc, cpu_map):
    with proc.oneshot():
        nome = proc.name() or "?"
        criado = round(proc.create_time(), 3)
        try:
            ram = round(proc.memory_info().rss / 1024 / 1024)
        except psutil.AccessDenied:
            ram = None
    cpu = cpu_map.get(proc.pid, {}).get("cpu")
    return {"pid": proc.pid, "criado": criado, "nome": _nome_amigavel(nome)[:60], "executavel": nome[:80],
            "memoria_mb": ram, "cpu": cpu}


def _chave_grupo(proc):
    """Agrupa o que é o MESMO programa: processos de um jogo conhecido (ex.: REDprelauncher +
    Cyberpunk2077, da mesma pasta de instalação) ou várias instâncias do mesmo .exe."""
    try:
        exe = proc.exe() or ""
    except psutil.Error:
        exe = ""
    if exe:
        try:
            from server import jogo_atual       # import tardio (jogo_atual importa este módulo)
            info = jogo_atual.jogo_do_exe(exe)
        except Exception:
            info = None
        if info:
            return "jogo:" + (info.get("id") or info["nome"]), info
        if SIMULAR and os.path.realpath(exe) == os.path.realpath(sys.executable):
            return "pid:%d" % proc.pid, None    # em teste, cada janela simulada é um programa
        return "exe:" + os.path.normcase(os.path.normpath(exe)), None
    return "pid:%d" % proc.pid, None


def _pid_frente():
    if E_WINDOWS:
        import ctypes
        from ctypes import wintypes
        u32 = ctypes.WinDLL("user32")
        u32.GetForegroundWindow.restype = wintypes.HWND
        u32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
        hwnd = u32.GetForegroundWindow()
        if not hwnd:
            return None
        pid = wintypes.DWORD()
        u32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        return pid.value
    if SIMULAR:
        js = _janelas_simuladas()
        pids = [p for _, p, _ in js]
        if SIM_FRENTE["pid"] in pids:
            return SIM_FRENTE["pid"]
        return pids[0] if pids else None
    return None


def abertos():
    """Programas com janela visível. Um item por programa: processos do mesmo jogo
    (launcher + jogo) ou instâncias do mesmo .exe viram UMA linha."""
    por_pid = {}
    for hwnd, pid, titulo in janelas():
        por_pid.setdefault(pid, []).append((hwnd, titulo))
    cpu_map = telemetria.mapa_processos()
    frente = _pid_frente()
    try:
        mapa_mon = _nomes_monitores() if E_WINDOWS else {}
    except Exception:
        mapa_mon = {}
    grupos = {}
    for pid, jans in por_pid.items():
        try:
            proc = psutil.Process(pid)
            item = _info(proc, cpu_map)
            chave, info = _chave_grupo(proc)
        except psutil.Error:
            continue
        item["titulos"] = [t[:120] for _, t in jans[:5]]
        item["janelas"] = len(jans)
        item["hwnd"] = jans[0][0]
        item["monitor"] = monitor_da_janela(jans[0][0], mapa_mon) if E_WINDOWS else SIM_MONITOR.get(pid)   # v13.5: em qual tela está
        item["protegido"] = motivo_protecao(proc)
        grupos.setdefault(chave, {"info": info, "itens": []})["itens"].append(item)
    itens = []
    for chave, g in grupos.items():
        membros = sorted(g["itens"], key=lambda i: -(i["memoria_mb"] or 0))
        prim = dict(membros[0])
        if g["info"]:
            prim["nome"] = g["info"]["nome"][:60]
            prim["jogo_id"] = g["info"].get("id")
        if len(membros) > 1:
            titulos = []
            for m in membros:
                titulos += [t for t in m["titulos"] if t not in titulos]
            prim["titulos"] = titulos[:5]
            prim["janelas"] = sum(m["janelas"] for m in membros)
            ram = [m["memoria_mb"] for m in membros if m["memoria_mb"] is not None]
            cpu = [m["cpu"] for m in membros if m["cpu"] is not None]
            prim["memoria_mb"] = sum(ram) if ram else None
            prim["cpu"] = round(sum(cpu), 1) if cpu else None
        prim["processos"] = [{"pid": m["pid"], "criado": m["criado"], "executavel": m["executavel"],
                              "memoria_mb": m["memoria_mb"]} for m in membros]
        prim["frente"] = any(m["pid"] == frente for m in membros)
        itens.append(prim)
    itens.sort(key=lambda i: (i["protegido"] is not None, -(i["memoria_mb"] or 0)))
    return itens


def segundo_plano(limite=15):
    """Processos do usuário SEM janela visível, que podem ser fechados, ordenados por RAM."""
    com_janela = {pid for _, pid, _ in janelas()}
    cpu_map = telemetria.mapa_processos()
    itens = []
    for proc in psutil.process_iter():
        if proc.pid in com_janela:
            continue
        try:
            if motivo_protecao(proc):
                continue
            item = _info(proc, cpu_map)
        except psutil.Error:
            continue
        if not E_WINDOWS:
            # fora do Windows (só testes) mostramos apenas processos criados pelo próprio teste
            try:
                if "rannov-sim-bg" not in proc.cmdline():
                    continue
            except psutil.Error:
                continue
        itens.append(item)
    itens.sort(key=lambda i: -(i["memoria_mb"] or 0))
    return itens[:max(1, min(int(limite), 50))]


# ---------------------------------------------------------------- validar e fechar
def alvo(pid, criado):
    """Processo validado para ação. Levanta ErroProg."""
    if isinstance(pid, bool) or not isinstance(pid, int) or pid <= 0:
        raise ErroProg(400, "PID inválido")
    if isinstance(criado, bool) or not isinstance(criado, (int, float)):
        raise ErroProg(400, "Faltou o instante de criação do processo")
    try:
        proc = psutil.Process(pid)
        if abs(proc.create_time() - criado) > 0.01:
            raise ErroProg(409, "Esse programa já foi fechado (o PID agora é de outro processo)")
    except psutil.NoSuchProcess:
        raise ErroProg(404, "Esse programa já foi fechado")
    except psutil.Error:
        raise ErroProg(403, "Sem acesso a esse processo")
    motivo = motivo_protecao(proc)
    if motivo:
        raise ErroProg(403, "Protegido: %s" % motivo)
    return proc


def _postar_wm_close(pid):
    import ctypes
    from ctypes import wintypes
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    n = 0
    for hwnd, wpid, _ in _janelas_windows():
        if wpid == pid:
            user32.PostMessageW(hwnd, 0x0010, 0, 0)    # WM_CLOSE
            n += 1
    return n


_trava_fechar = threading.Lock()


def _esperar(proc, tempo):
    """Espera o processo sair. Um "zumbi" (só existe fora do Windows) conta como fechado."""
    import time
    limite = time.time() + tempo
    while time.time() < limite:
        try:
            if not proc.is_running() or proc.status() == psutil.STATUS_ZOMBIE:
                return True
        except psutil.NoSuchProcess:
            return True
        time.sleep(0.1)
    raise psutil.TimeoutExpired(tempo, proc.pid)


def fechar(pid, criado, forcar=False, espera=5.0):
    """'Fechar': pede para as janelas fecharem (WM_CLOSE) e, se o programa não sair em
    `espera` segundos, encerra o processo. 'Forçar': encerra na hora.
    Devolve (nome, como) onde como ∈ {"janela", "encerrado", "forcado"}."""
    with _trava_fechar:
        proc = alvo(pid, criado)
        nome = proc.name()
        if forcar:
            proc.kill()
            _esperar(proc, 5)
            return nome, "forcado"
        enviadas = 0
        if E_WINDOWS:
            enviadas = _postar_wm_close(pid)
        elif SIMULAR:
            proc.terminate()          # em teste: SIGTERM faz o papel do WM_CLOSE
            enviadas = 1
        if enviadas:
            try:
                _esperar(proc, espera)
                return nome, "janela"
            except psutil.TimeoutExpired:
                pass
        try:
            if proc.is_running() and abs(proc.create_time() - criado) <= 0.01:
                proc.terminate()
                _esperar(proc, 5)
        except psutil.NoSuchProcess:
            return nome, "janela"
        return nome, "encerrado"


def primeiro_plano():
    """Processo da janela em primeiro plano no PC (normalmente o jogo), ou None."""
    if E_WINDOWS:
        import ctypes
        from ctypes import wintypes
        user32 = ctypes.WinDLL("user32")
        user32.GetForegroundWindow.restype = wintypes.HWND
        user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
        hwnd = user32.GetForegroundWindow()
        if not hwnd:
            return None
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        pid = pid.value
    elif SIMULAR:
        pid = _pid_frente()
        if pid is None:
            return None
    else:
        return None
    try:
        proc = psutil.Process(pid)
        item = _info(proc, telemetria.mapa_processos())
    except psutil.Error:
        return None
    item["protegido"] = motivo_protecao(proc)
    return item



# ---------------------------------------------------------------- trazer janela para a frente (v6)
_foco = concurrent.futures.ThreadPoolExecutor(max_workers=1, thread_name_prefix="rannov-foco")


def _tela_cheia_windows(u32, hwnd):
    import ctypes
    from ctypes import wintypes

    class MONITORINFO(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT),
                    ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD)]

    r, mi = wintypes.RECT(), MONITORINFO()
    mi.cbSize = ctypes.sizeof(MONITORINFO)
    mon = u32.MonitorFromWindow(hwnd, 2)
    if not (u32.GetWindowRect(hwnd, ctypes.byref(r)) and mon and u32.GetMonitorInfoW(mon, ctypes.byref(mi))):
        return False
    m = mi.rcMonitor
    return r.left <= m.left and r.top <= m.top and r.right >= m.right and r.bottom >= m.bottom


def _focar_windows(hwnd):
    """Restaura (se minimizada) e põe a janela na frente. O Windows bloqueia
    SetForegroundWindow vindo de um processo em segundo plano; por isso tentamos, em ordem:
    AttachThreadInput + SetForegroundWindow; um evento de mouse "parado" (0,0) para o
    Rannov contar como último a receber entrada; o truque da tecla ALT; e, se a janela da
    frente for um jogo em tela cheia exclusiva, minimizar esse jogo antes."""
    import ctypes
    from ctypes import wintypes
    u32 = ctypes.WinDLL("user32", use_last_error=True)
    k32 = ctypes.WinDLL("kernel32")
    H = wintypes.HWND
    u32.IsWindow.argtypes = [H]
    u32.IsIconic.argtypes = [H]
    u32.ShowWindow.argtypes = [H, ctypes.c_int]
    u32.GetForegroundWindow.restype = H
    u32.SetForegroundWindow.argtypes = [H]
    u32.BringWindowToTop.argtypes = [H]
    u32.SetActiveWindow.argtypes = [H]
    u32.GetWindowThreadProcessId.argtypes = [H, ctypes.POINTER(wintypes.DWORD)]
    u32.GetWindowThreadProcessId.restype = wintypes.DWORD
    u32.AttachThreadInput.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL]
    u32.AllowSetForegroundWindow.argtypes = [wintypes.DWORD]
    u32.keybd_event.argtypes = [wintypes.BYTE, wintypes.BYTE, wintypes.DWORD, ctypes.c_size_t]
    u32.mouse_event.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, ctypes.c_size_t]
    u32.GetWindowRect.argtypes = [H, ctypes.POINTER(wintypes.RECT)]
    u32.MonitorFromWindow.argtypes = [H, wintypes.DWORD]
    u32.MonitorFromWindow.restype = wintypes.HANDLE
    u32.PeekMessageW.argtypes = [ctypes.c_void_p, H, wintypes.UINT, wintypes.UINT, wintypes.UINT]
    msg = ctypes.create_string_buffer(64)
    u32.PeekMessageW(msg, None, 0, 0, 0)          # garante fila de mensagens nesta thread

    if not u32.IsWindow(hwnd):
        raise ErroProg(404, "Essa janela já foi fechada")
    if u32.IsIconic(hwnd):
        u32.ShowWindow(hwnd, 9)                    # SW_RESTORE

    def na_frente():
        return (u32.GetForegroundWindow() or 0) == hwnd

    def tentar():
        atual = u32.GetForegroundWindow()
        eu = k32.GetCurrentThreadId()
        tids = {u32.GetWindowThreadProcessId(atual, None) if atual else 0, u32.GetWindowThreadProcessId(hwnd, None)}
        anexadas = [t for t in tids if t and t != eu and u32.AttachThreadInput(eu, t, True)]
        try:
            u32.AllowSetForegroundWindow(0xFFFFFFFF)       # ASFW_ANY
            u32.BringWindowToTop(hwnd)
            u32.SetForegroundWindow(hwnd)
            u32.SetActiveWindow(hwnd)
        finally:
            for t in anexadas:
                u32.AttachThreadInput(eu, t, False)
        time.sleep(0.08)
        return na_frente()

    if na_frente() or tentar():
        return {"ok": True, "como": "direto", "minimizou": False}
    u32.mouse_event(0x0001, 0, 0, 0, 0)            # MOUSEEVENTF_MOVE de 0,0: entrada inofensiva
    if tentar():
        return {"ok": True, "como": "entrada", "minimizou": False}
    u32.keybd_event(0x12, 0, 0x0001, 0)            # ALT pressionado...
    try:
        ok = tentar()
    finally:
        u32.keybd_event(0x12, 0, 0x0001 | 0x0002, 0)   # ...e solto
    if ok:
        return {"ok": True, "como": "alt", "minimizou": False}
    atual = u32.GetForegroundWindow()
    if atual and atual != hwnd and _tela_cheia_windows(u32, atual):
        u32.ShowWindow(atual, 6)                   # SW_MINIMIZE (jogo em tela cheia exclusiva)
        time.sleep(0.4)
        if u32.IsIconic(hwnd):
            u32.ShowWindow(hwnd, 9)
        if tentar():
            return {"ok": True, "como": "minimizou_tela_cheia", "minimizou": True}
    return {"ok": False, "como": "bloqueado", "minimizou": False}


def janelas_do_grupo(pid, criado):
    """Valida pid+criado contra a lista REAL de programas abertos. Devolve (item, [hwnd...])."""
    if isinstance(pid, bool) or not isinstance(pid, int) or pid <= 0:
        raise ErroProg(400, "PID inválido")
    if isinstance(criado, bool) or not isinstance(criado, (int, float)):
        raise ErroProg(400, "Faltou o instante de criação do processo")
    for item in abertos():
        procs = item.get("processos") or [{"pid": item["pid"], "criado": item["criado"]}]
        if any(p["pid"] == pid and abs(p["criado"] - criado) <= 0.01 for p in procs):
            pids = {p["pid"] for p in procs}
            js = [(h, p) for h, p, _ in janelas() if p in pids]
            js.sort(key=lambda hp: 0 if hp[1] == item["pid"] else 1)    # janela do processo principal primeiro
            return item, [h for h, _ in js]
    raise ErroProg(404, "Esse programa não está mais aberto")


def focar(pid, criado, hwnd=None):
    """Traz para a frente a janela (validada) do programa. Devolve dict com ok/nome/como."""
    item, hwnds = janelas_do_grupo(pid, criado)
    if hwnd is not None:
        if isinstance(hwnd, bool) or not isinstance(hwnd, int) or hwnd not in hwnds:
            raise ErroProg(400, "Essa janela não é desse programa")
        alvo_hwnd = hwnd
    else:
        alvo_hwnd = hwnds[0] if hwnds else None
    if E_WINDOWS:
        if not alvo_hwnd:
            raise ErroProg(404, "Esse programa não tem janela para mostrar")
        r = _foco.submit(_focar_windows, alvo_hwnd).result(timeout=8)
    elif SIMULAR:
        SIM_FRENTE["pid"] = item["pid"]
        r = {"ok": True, "como": "simulado", "minimizou": False}
    else:
        raise ErroProg(501, "Mostrar janelas só funciona no Windows")
    r["nome"] = item["nome"]
    return r


# ---------------------------------------------------------------- v13.5: em qual tela, e mover de tela
SIM_MONITOR = {}                         # só em testes: pid -> número da tela


def _nomes_monitores():
    from server import tela
    return {m["nome"]: m["numero"] for m in tela.monitores()}


def monitor_da_janela(hwnd, mapa=None):
    """Número da tela (o mesmo da aba TELA DO PC: 1 = principal) onde está a maior parte da janela."""
    if not E_WINDOWS or not hwnd:
        return None
    try:
        import ctypes
        from ctypes import wintypes

        class MONITORINFOEX(ctypes.Structure):
            _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT), ("rcWork", wintypes.RECT),
                        ("dwFlags", wintypes.DWORD), ("szDevice", wintypes.WCHAR * 32)]
        u32 = ctypes.windll.user32
        u32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
        u32.MonitorFromWindow.restype = wintypes.HANDLE
        mon = u32.MonitorFromWindow(hwnd, 2)                   # MONITOR_DEFAULTTONEAREST
        mi = MONITORINFOEX()
        mi.cbSize = ctypes.sizeof(MONITORINFOEX)
        if not mon or not u32.GetMonitorInfoW(mon, ctypes.byref(mi)):
            return None
        return (mapa if mapa is not None else _nomes_monitores()).get(mi.szDevice)
    except Exception:
        return None


def _mover_windows(hwnd, numero):
    """Leva a janela para a tela `numero` e a faz ocupar a área útil dela, SEM ativar a janela
    (não rouba o foco nem tira um jogo da frente). Devolve o retângulo final."""
    import ctypes
    from ctypes import wintypes
    from server import tela
    tela._dpi_por_thread()                                     # coordenadas reais com escala 125%/150%

    class MONITORINFO(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT), ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD)]
    u32 = ctypes.WinDLL("user32", use_last_error=True)
    H = wintypes.HWND
    u32.IsWindow.argtypes = [H]
    u32.IsZoomed.argtypes = [H]
    u32.IsIconic.argtypes = [H]
    u32.ShowWindow.argtypes = [H, ctypes.c_int]
    u32.SetWindowPos.argtypes = [H, H, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.UINT]
    u32.GetWindowRect.argtypes = [H, ctypes.POINTER(wintypes.RECT)]
    u32.MonitorFromPoint.argtypes = [wintypes.POINT, wintypes.DWORD]
    u32.MonitorFromPoint.restype = wintypes.HANDLE
    if not u32.IsWindow(hwnd):
        raise ErroProg(404, "Essa janela já foi fechada")
    ms = tela.monitores()
    if not 1 <= numero <= len(ms):
        raise ErroProg(400, "Essa tela não existe (o PC tem %d)" % len(ms))
    m = ms[numero - 1]
    mon = u32.MonitorFromPoint(wintypes.POINT(m["x"] + m["largura"] // 2, m["y"] + m["altura"] // 2), 2)
    mi = MONITORINFO()
    mi.cbSize = ctypes.sizeof(MONITORINFO)
    if not mon or not u32.GetMonitorInfoW(mon, ctypes.byref(mi)):
        raise ErroProg(500, "Não consegui ler o tamanho da tela %d" % numero)
    w = mi.rcWork
    if u32.IsZoomed(hwnd) or u32.IsIconic(hwnd):
        u32.ShowWindow(hwnd, 4)                                # SW_SHOWNOACTIVATE: desmaximiza sem ativar
        time.sleep(0.05)
    SWP = 0x0004 | 0x0010 | 0x0040                             # NOZORDER | NOACTIVATE | SHOWWINDOW
    for _ in range(2):                                         # 2x: ao mudar de tela com escala diferente a janela se reajusta
        u32.SetWindowPos(hwnd, None, w.left, w.top, w.right - w.left, w.bottom - w.top, SWP)
        time.sleep(0.05)
    r = wintypes.RECT()
    u32.GetWindowRect(hwnd, ctypes.byref(r))
    return {"x": r.left, "y": r.top, "largura": r.right - r.left, "altura": r.bottom - r.top}


def mover_para_tela(pid, criado, numero, hwnd=None):
    """Valida o programa (pid + criado) e leva a janela principal dele para a tela `numero`."""
    if isinstance(numero, bool) or not isinstance(numero, int):
        raise ErroProg(400, "Tela inválida")
    item, hwnds = janelas_do_grupo(pid, criado)
    if hwnd is not None:
        if isinstance(hwnd, bool) or not isinstance(hwnd, int) or hwnd not in hwnds:
            raise ErroProg(400, "Essa janela não é desse programa")
        alvo_hwnd = hwnd
    else:
        alvo_hwnd = hwnds[0] if hwnds else None
    if E_WINDOWS:
        if not alvo_hwnd:
            raise ErroProg(404, "Esse programa não tem janela para mover")
        ret = _foco.submit(_mover_windows, alvo_hwnd, numero).result(timeout=8)
    elif SIMULAR:
        SIM_MONITOR[item["pid"]] = numero
        ret = {"simulado": True}
    else:
        raise ErroProg(501, "Mover janelas só funciona no Windows")
    return {"ok": True, "nome": item["nome"], "tela": numero, "retangulo": ret}


def focar_pids(pids):
    """Usado ao tocar num jogo que já está aberto: procura a janela de qualquer um dos PIDs."""
    pids = set(pids)
    for item in abertos():
        if any(p["pid"] in pids for p in item.get("processos") or []):
            return focar(item["pid"], item["criado"])
    return {"ok": False, "como": "sem_janela", "minimizou": False, "nome": None}
