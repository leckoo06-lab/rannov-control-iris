"""Ver a tela do PC no celular — RANNOV CONTROL v7 (sem pacotes novos).

Captura sob demanda com a GDI do Windows (ctypes): BitBlt/StretchBlt já reduzindo para o
tamanho do celular, e codifica em PNG com zlib (biblioteca padrão). Se o Pillow estiver
instalado, usa JPEG (arquivo menor) — opcional.
  * monitor: "todos" (área de trabalho inteira) ou 1, 2, ... (ordem do Windows; 1 = principal)
  * nada é guardado em disco; resposta sempre com Cache-Control: no-store
  * jogos em TELA CHEIA EXCLUSIVA podem sair pretos (o Windows não entrega a imagem)
"""
import struct
import threading
import zlib

from server.plataforma import E_WINDOWS, SIMULAR

LARGURA_PADRAO, LARGURA_MAX = 1600, 3840
_trava = threading.Lock()


class TelaErro(Exception):
    def __init__(self, mensagem, status=500):
        super().__init__(mensagem)
        self.mensagem, self.status = mensagem, status


def _png(largura, altura, rgb):
    """PNG RGB 8 bits a partir de bytes RGB (linhas de cima para baixo)."""
    linha = largura * 3
    cru = b"".join(b"\x00" + rgb[y * linha:(y + 1) * linha] for y in range(altura))

    def bloco(tipo, dados):
        return struct.pack(">I", len(dados)) + tipo + dados + struct.pack(">I", zlib.crc32(tipo + dados) & 0xFFFFFFFF)
    return (b"\x89PNG\r\n\x1a\n" + bloco(b"IHDR", struct.pack(">IIBBBBB", largura, altura, 8, 2, 0, 0, 0))
            + bloco(b"IDAT", zlib.compress(cru, 6)) + bloco(b"IEND", b""))


def _codificar(largura, altura, rgb, formato):
    if formato == "jpeg":
        try:
            from PIL import Image
            import io
            buf = io.BytesIO()
            Image.frombytes("RGB", (largura, altura), bytes(rgb)).save(buf, "JPEG", quality=72, optimize=True)
            return buf.getvalue(), "image/jpeg"
        except Exception:
            pass
    return _png(largura, altura, bytes(rgb)), "image/png"


# ---------------------------------------------------------------- Windows (GDI)
def _monitores_windows():
    import ctypes
    from ctypes import wintypes
    u32 = ctypes.windll.user32
    saida = []

    class MONITORINFOEX(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT), ("rcWork", wintypes.RECT),
                    ("dwFlags", wintypes.DWORD), ("szDevice", wintypes.WCHAR * 32)]
    PROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HMONITOR, wintypes.HDC, ctypes.POINTER(wintypes.RECT), wintypes.LPARAM)

    def cb(hmon, hdc, prect, lp):
        info = MONITORINFOEX()
        info.cbSize = ctypes.sizeof(MONITORINFOEX)
        u32.GetMonitorInfoW(hmon, ctypes.byref(info))
        r = info.rcMonitor
        saida.append({"x": r.left, "y": r.top, "largura": r.right - r.left, "altura": r.bottom - r.top,
                      "principal": bool(info.dwFlags & 1), "nome": info.szDevice})
        return True
    u32.EnumDisplayMonitors(None, None, PROC(cb), 0)
    saida.sort(key=lambda m: (not m["principal"], m["x"], m["y"]))
    return saida


def _dpi_por_thread():
    """Coordenadas reais em telas com escala (125%, 150%) — só nesta thread."""
    try:
        import ctypes
        ctypes.windll.user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))   # PER_MONITOR_AWARE_V2
    except Exception:
        pass


def _capturar_windows(x, y, w, h, largura):
    import ctypes
    from ctypes import wintypes
    u32, g32 = ctypes.windll.user32, ctypes.windll.gdi32
    escala = min(1.0, largura / float(w))
    lw, lh = max(1, int(w * escala)), max(1, int(h * escala))
    tela = u32.GetDC(None)
    mem = g32.CreateCompatibleDC(tela)
    bmp = g32.CreateCompatibleBitmap(tela, lw, lh)
    antigo = g32.SelectObject(mem, bmp)
    try:
        g32.SetStretchBltMode(mem, 4)               # HALFTONE (redução com qualidade)
        g32.SetBrushOrgEx(mem, 0, 0, None)
        SRCCOPY, CAPTUREBLT = 0x00CC0020, 0x40000000
        if not g32.StretchBlt(mem, 0, 0, lw, lh, tela, x, y, w, h, SRCCOPY | CAPTUREBLT):
            raise TelaErro("O Windows recusou a captura da tela", 500)

        class BITMAPINFOHEADER(ctypes.Structure):
            _fields_ = [("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG), ("biHeight", wintypes.LONG),
                        ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
                        ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", wintypes.LONG), ("biYPelsPerMeter", wintypes.LONG),
                        ("biClrUsed", wintypes.DWORD), ("biClrImportant", wintypes.DWORD)]
        bi = BITMAPINFOHEADER()
        bi.biSize, bi.biWidth, bi.biHeight, bi.biPlanes, bi.biBitCount = ctypes.sizeof(bi), lw, -lh, 1, 32
        buf = ctypes.create_string_buffer(lw * lh * 4)
        if not g32.GetDIBits(mem, bmp, 0, lh, buf, ctypes.byref(bi), 0):
            raise TelaErro("Falha ao ler a imagem da tela", 500)
    finally:
        g32.SelectObject(mem, antigo)
        g32.DeleteObject(bmp)
        g32.DeleteDC(mem)
        u32.ReleaseDC(None, tela)
    bgra = buf.raw
    rgb = bytearray(lw * lh * 3)
    rgb[0::3], rgb[1::3], rgb[2::3] = bgra[2::4], bgra[1::4], bgra[0::4]
    return lw, lh, rgb


# ---------------------------------------------------------------- simulado (testes)
_SIM_MONITORES = [{"x": 0, "y": 0, "largura": 2560, "altura": 1440, "principal": True, "nome": "\\\\.\\DISPLAY1"},
                  {"x": 2560, "y": 180, "largura": 1920, "altura": 1080, "principal": False, "nome": "\\\\.\\DISPLAY2"}]


def _capturar_sim(x, y, w, h, largura):
    escala = min(1.0, largura / float(w))
    lw, lh = max(1, int(w * escala)), max(1, int(h * escala))
    linha = bytearray()
    for i in range(lw):            # degradê horizontal com a cor dependendo do monitor
        linha += bytes(((x // 10 + i * 255 // lw) % 256, 40 + (y // 4) % 120, 200 - i * 150 // lw))
    faixa = bytes(linha)
    escura = bytes(b // 2 for b in faixa)
    rgb = bytearray()
    for j in range(lh):
        rgb += escura if (j // 24) % 2 else faixa
    return lw, lh, rgb


# ---------------------------------------------------------------- API
def suportado():
    return E_WINDOWS or SIMULAR


def monitores():
    if E_WINDOWS:
        ms = _monitores_windows()
    elif SIMULAR:
        ms = [dict(m) for m in _SIM_MONITORES]
    else:
        return []
    for n, m in enumerate(ms, 1):
        m["numero"] = n
    return ms


_FABRICANTES = {"DEL": "Dell", "HWP": "HP", "SAM": "Samsung", "GSM": "LG", "ACR": "Acer", "AUS": "ASUS", "LEN": "Lenovo",
                "AOC": "AOC", "PHL": "Philips", "BNQ": "BenQ", "MSI": "MSI", "VSC": "ViewSonic", "SNY": "Sony", "TCL": "TCL"}


def _nome_do_monitor(dispositivo):
    """v13.5: nome que a pessoa reconhece ("Dell U2713H", "HP"), pelo EnumDisplayDevices; se o Windows só
    souber "Generic PnP Monitor", usa o fabricante do código PnP (HWP = HP)."""
    try:
        import ctypes
        from ctypes import wintypes

        class DD(ctypes.Structure):
            _fields_ = [("cb", wintypes.DWORD), ("DeviceName", wintypes.WCHAR * 32), ("DeviceString", wintypes.WCHAR * 128),
                        ("StateFlags", wintypes.DWORD), ("DeviceID", wintypes.WCHAR * 128), ("DeviceKey", wintypes.WCHAR * 128)]
        d = DD()
        d.cb = ctypes.sizeof(DD)
        if not ctypes.windll.user32.EnumDisplayDevicesW(dispositivo, 0, ctypes.byref(d), 0):
            return None
        nome = d.DeviceString.strip()
        nome = nome.split("(")[0].strip() if "(" in nome else nome
        if nome and "generic" not in nome.lower() and "genérico" not in nome.lower():
            return nome[:40]
        partes = d.DeviceID.split("\\")
        if len(partes) > 1 and len(partes[1]) >= 3:
            return _FABRICANTES.get(partes[1][:3].upper(), partes[1][:7])
    except Exception:
        pass
    return None


def monitores_com_nome():
    ms = monitores()
    for m in ms:
        m["rotulo"] = (_nome_do_monitor(m["nome"]) if E_WINDOWS else None) or ("Tela %d" % m["numero"])
    return ms


def capturar(monitor="todos", largura=LARGURA_PADRAO, formato="jpeg"):
    """Devolve (bytes, tipo_mime, info). monitor = "todos" ou número (1..)."""
    if not suportado():
        raise TelaErro("Ver a tela só funciona com o servidor no Windows", 501)
    if isinstance(largura, bool) or not isinstance(largura, int) or not 320 <= largura <= LARGURA_MAX:
        raise TelaErro("largura deve ser de 320 a %d" % LARGURA_MAX, 400)
    with _trava:
        if E_WINDOWS:
            _dpi_por_thread()
        ms = monitores()
        if not ms:
            raise TelaErro("Nenhum monitor encontrado", 500)
        if monitor in ("todos", None, ""):
            x0, y0 = min(m["x"] for m in ms), min(m["y"] for m in ms)
            x1, y1 = max(m["x"] + m["largura"] for m in ms), max(m["y"] + m["altura"] for m in ms)
            area, nome = (x0, y0, x1 - x0, y1 - y0), "todos"
        else:
            try:
                m = ms[int(monitor) - 1]
                if int(monitor) < 1:
                    raise IndexError
            except (ValueError, IndexError, TypeError):
                raise TelaErro("Monitor inexistente (este PC tem %d)" % len(ms), 404)
            area, nome = (m["x"], m["y"], m["largura"], m["altura"]), str(monitor)
        lw, lh, rgb = (_capturar_windows if E_WINDOWS else _capturar_sim)(*area, largura)
        dados, mime = _codificar(lw, lh, rgb, formato)
    return dados, mime, {"monitor": nome, "largura": lw, "altura": lh, "original": "%dx%d" % area[2:], "simulado": not E_WINDOWS}
