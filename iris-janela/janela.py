"""RANNOV CONTROL v13.2 — JANELA PRÓPRIA DA ÍRIS.

Uma janela sem borda, em tela cheia NO MONITOR ESCOLHIDO (padrão: o secundário, o HP) e sempre por cima,
que começa ESCONDIDA. A página (dashboard/iris-janela.html) acompanha o estado real da Íris e pede para
aparecer quando você a chama pela voz no PC, e para sumir quando a conversa acaba.

Regras para NÃO atrapalhar (jogo, trabalho):
  * aparece SEM roubar o foco (o teclado/mouse continuam no que você estava usando);
  * ao sumir, devolve o foco para a janela onde você estava, se ela tiver pego o foco num clique;
  * não aparece se houver um programa em TELA CHEIA (jogo, vídeo) no mesmo monitor dela.
Config: iris-janela/config.json  {"monitor": "secundario" | "principal" | "<parte do nome, ex. DISPLAY1>",
                                  "nao_cobrir_tela_cheia": true}
Entra sem senha só deste PC: lê o código de dados/janela.token (novo a cada subida do servidor).
Uma única cópia por vez (trava na porta local 8767). Log: logs/janela-iris.log
"""
import ctypes
import json
import os
import socket
import sys
import time
import urllib.request
from ctypes import wintypes

import webview

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ARQ_TOKEN = os.path.join(RAIZ, "dados", "janela.token")
ARQ_CONFIG = os.path.join(os.path.dirname(os.path.abspath(__file__)), "config.json")
SERVIDOR = "http://127.0.0.1:8765"
LOG = os.path.join(RAIZ, "logs", "janela-iris.log")
TITULO = "Íris — RANNOV"

user32 = ctypes.windll.user32
HWND_TOPMOST = -1
SWP_NOACTIVATE, SWP_SHOWWINDOW, SWP_NOMOVE, SWP_NOSIZE = 0x0010, 0x0040, 0x0002, 0x0001
SW_HIDE, SW_SHOWNOACTIVATE = 0, 4
GWL_EXSTYLE, WS_EX_NOACTIVATE, WS_EX_TOOLWINDOW = -20, 0x08000000, 0x00000080
MONITOR_DEFAULTTONEAREST = 2


class MONITORINFOEXW(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT), ("rcWork", wintypes.RECT),
                ("dwFlags", wintypes.DWORD), ("szDevice", wintypes.WCHAR * 32)]


def log(msg):
    try:
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + msg + "\n")
    except OSError:
        pass


def config():
    c = {"monitor": "secundario", "nao_cobrir_tela_cheia": True}
    try:
        with open(ARQ_CONFIG, encoding="utf-8") as f:
            c.update(json.load(f))
    except (OSError, ValueError):
        pass
    return c


def info_monitor(hmon):
    mi = MONITORINFOEXW()
    mi.cbSize = ctypes.sizeof(MONITORINFOEXW)
    user32.GetMonitorInfoW(hmon, ctypes.byref(mi))
    r = mi.rcMonitor
    return {"h": hmon, "nome": mi.szDevice, "principal": bool(mi.dwFlags & 1),
            "x": r.left, "y": r.top, "w": r.right - r.left, "hgt": r.bottom - r.top}


def monitores():
    lista = []
    PROC = ctypes.WINFUNCTYPE(ctypes.c_int, wintypes.HMONITOR, wintypes.HDC, ctypes.POINTER(wintypes.RECT), wintypes.LPARAM)

    def cb(hmon, _hdc, _r, _l):
        lista.append(info_monitor(hmon))
        return 1
    user32.EnumDisplayMonitors(None, None, PROC(cb), 0)
    return lista


def monitor_alvo():
    """SÓ um monitor que NÃO é o principal (o Dell é o principal: lá ela nunca abre sozinha).
    Só o principal ligado -> None -> a janela não aparece (fica em segundo plano; no principal ela
    só aparece dentro do painel RANNOV CONTROL, se ele estiver aberto)."""
    quer = str(config().get("monitor", "secundario")).lower()
    sec = [m for m in monitores() if not m["principal"]]
    if not sec:
        return None
    return next((m for m in sec if quer in m["nome"].lower()), sec[0])


def tela_cheia_em(mon):
    """Há um programa em tela cheia (jogo, vídeo) no monitor `mon`?"""
    fg = user32.GetForegroundWindow()
    if not fg:
        return False
    cls = ctypes.create_unicode_buffer(64)
    user32.GetClassNameW(fg, cls, 64)
    if cls.value in ("Progman", "WorkerW", "Shell_TrayWnd"):
        return False
    m = info_monitor(user32.MonitorFromWindow(fg, MONITOR_DEFAULTTONEAREST))
    if m["nome"] != mon["nome"]:
        return False
    r = wintypes.RECT()
    user32.GetWindowRect(fg, ctypes.byref(r))
    return r.left <= m["x"] and r.top <= m["y"] and r.right >= m["x"] + m["w"] and r.bottom >= m["y"] + m["hgt"]


def esperar_servidor():
    while True:
        try:
            urllib.request.urlopen(SERVIDOR + "/assets/iris-janela.html", timeout=3).close()
            if os.path.exists(ARQ_TOKEN):
                return
        except Exception:
            pass
        time.sleep(3)


def url_entrada():
    with open(ARQ_TOKEN, encoding="utf-8") as f:
        return SERVIDOR + "/janela-entrar?t=" + f.read().strip()


class Api:
    _janela = None
    _hwnd = 0
    _antes = 0          # janela que estava em foco quando a Íris apareceu

    def _handle(self):
        if not self._hwnd:
            self._hwnd = user32.FindWindowW(None, TITULO)
        return self._hwnd

    def _form(self):
        from webview.platforms.winforms import BrowserView
        return BrowserView.instances.get(self._janela.uid) if self._janela else None

    def _na_tela(self, fn):
        """Roda `fn` na linha da janela (mexer nela de outra linha trava o Windows Forms)."""
        from System import Action
        f = self._form()
        if f is None:
            return False
        f.Invoke(Action(fn))
        return True

    def mostrar(self):
        mon = monitor_alvo()
        if not mon:
            log("mostrar: só o monitor principal ligado — fica em segundo plano")
            return False
        if mon["principal"]:                          # trava de segurança: nunca no principal
            return False
        if config().get("nao_cobrir_tela_cheia", True) and tela_cheia_em(mon):
            log("mostrar: tela cheia no monitor %s — não aparece" % mon["nome"])
            return False
        self._antes = user32.GetForegroundWindow()

        res = {"ok": False}

        def ui():
            from System.Windows.Forms import FormStartPosition
            f = self._form()
            h = int(f.Handle.ToInt64())
            self._hwnd = h
            # 1) posiciona AINDA ESCONDIDA no monitor secundário
            f.StartPosition = FormStartPosition.Manual
            f.SetBounds(mon["x"], mon["y"], mon["w"], mon["hgt"])
            user32.SetWindowPos(h, HWND_TOPMOST, mon["x"], mon["y"], mon["w"], mon["hgt"], SWP_NOACTIVATE)
            # 2) confere: o centro da janela tem que estar no monitor alvo — senão NÃO aparece
            r = wintypes.RECT()
            user32.GetWindowRect(h, ctypes.byref(r))
            onde = info_monitor(user32.MonitorFromWindow(h, MONITOR_DEFAULTTONEAREST))
            if onde["nome"] != mon["nome"] or onde["principal"]:
                log("mostrar: janela ficou em %s (%d,%d,%d,%d) — cancelado" % (onde["nome"], r.left, r.top, r.right, r.bottom))
                return
            # 3) mostra sem Activate(): não pega o foco
            user32.ShowWindow(h, SW_SHOWNOACTIVATE)
            user32.SetWindowPos(h, HWND_TOPMOST, 0, 0, 0, 0, SWP_NOACTIVATE | SWP_NOMOVE | SWP_NOSIZE)
            res["ok"] = True
        ok = self._na_tela(ui) and res["ok"]
        log("mostrar em %s (%d,%d %dx%d) ok=%s" % (mon["nome"], mon["x"], mon["y"], mon["w"], mon["hgt"], ok))
        return ok

    def esconder(self):
        def ui():
            h = int(self._form().Handle.ToInt64())
            tinha_foco = user32.GetForegroundWindow() == h
            user32.ShowWindow(h, SW_HIDE)
            if tinha_foco and self._antes and user32.IsWindow(self._antes):
                user32.SetForegroundWindow(self._antes)      # volta para onde você estava
        self._na_tela(ui)
        log("esconder")

    def relogar(self):
        """O servidor reiniciou (sessões zeradas): entra de novo com o código novo."""
        log("relogar")
        time.sleep(2)
        esperar_servidor()
        if self._janela:
            self._janela.load_url(url_entrada())


def main():
    trava = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        trava.bind(("127.0.0.1", 8767))
    except OSError:
        log("já existe uma janela da Íris aberta; saindo")
        return
    esperar_servidor()
    api = Api()
    janela = webview.create_window(
        TITULO, url_entrada(), js_api=api, frameless=True, on_top=True, hidden=True,
        width=640, height=480, background_color="#000000", easy_drag=False, focus=False,
    )
    api._janela = janela
    log("janela pronta; monitor alvo: %s" % (monitor_alvo() or {}).get("nome"))
    webview.start(gui="edgechromium", private_mode=True)


if __name__ == "__main__":
    try:
        main()
    except Exception as e:  # nunca derruba nada do painel
        log("erro: %r" % (e,))
        sys.exit(1)
