"""Ferramentas do Windows que rodam em um PROCESSO SEPARADO do servidor.

Assim, se algo nativo travar ou falhar, o servidor continua de pé.
Chamado só pelo próprio servidor (sem janela de console):

    python -m server.ferramenta_windows icone  <arquivo .exe/.lnk/.url> <saida.png>
    python -m server.ferramenta_windows escolher

`escolher` abre a janela "Abrir arquivo" do Windows NA TELA DO PC e imprime
uma linha JSON: {"caminho": "..."} ou {"cancelado": true}.
"""
import json
import struct
import sys
import zlib


# ---------------------------------------------------------------- PNG sem dependências
def png_rgba(largura, altura, rgba):
    """Codifica pixels RGBA (bytes, linha a linha, de cima para baixo) em PNG."""
    linhas = b"".join(b"\x00" + rgba[y * largura * 4:(y + 1) * largura * 4] for y in range(altura))

    def bloco(tipo, dados):
        return struct.pack(">I", len(dados)) + tipo + dados + struct.pack(">I", zlib.crc32(tipo + dados) & 0xFFFFFFFF)

    return (b"\x89PNG\r\n\x1a\n" + bloco(b"IHDR", struct.pack(">IIBBBBB", largura, altura, 8, 6, 0, 0, 0))
            + bloco(b"IDAT", zlib.compress(linhas, 9)) + bloco(b"IEND", b""))


# ---------------------------------------------------------------- ícones (Windows)
def _icone_para_png(hicon):
    import ctypes
    from ctypes import wintypes
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)

    class ICONINFO(ctypes.Structure):
        _fields_ = [("fIcon", wintypes.BOOL), ("xHotspot", wintypes.DWORD), ("yHotspot", wintypes.DWORD),
                    ("hbmMask", wintypes.HBITMAP), ("hbmColor", wintypes.HBITMAP)]

    class BITMAP(ctypes.Structure):
        _fields_ = [("bmType", wintypes.LONG), ("bmWidth", wintypes.LONG), ("bmHeight", wintypes.LONG),
                    ("bmWidthBytes", wintypes.LONG), ("bmPlanes", wintypes.WORD), ("bmBitsPixel", wintypes.WORD),
                    ("bmBits", ctypes.c_void_p)]

    class BITMAPINFOHEADER(ctypes.Structure):
        _fields_ = [("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG), ("biHeight", wintypes.LONG),
                    ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
                    ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", wintypes.LONG),
                    ("biYPelsPerMeter", wintypes.LONG), ("biClrUsed", wintypes.DWORD), ("biClrImportant", wintypes.DWORD)]

    user32.GetIconInfo.argtypes = [wintypes.HICON, ctypes.POINTER(ICONINFO)]
    gdi32.GetObjectW.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p]
    gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
    gdi32.CreateCompatibleDC.restype = wintypes.HDC
    gdi32.GetDIBits.argtypes = [wintypes.HDC, wintypes.HBITMAP, wintypes.UINT, wintypes.UINT,
                                ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT]
    gdi32.DeleteObject.argtypes = [wintypes.HANDLE]
    gdi32.DeleteDC.argtypes = [wintypes.HDC]

    info = ICONINFO()
    if not user32.GetIconInfo(hicon, ctypes.byref(info)):
        return None
    hdc = gdi32.CreateCompatibleDC(None)
    try:
        if not info.hbmColor:
            return None
        bm = BITMAP()
        gdi32.GetObjectW(info.hbmColor, ctypes.sizeof(bm), ctypes.byref(bm))
        w, h = bm.bmWidth, bm.bmHeight
        if not (0 < w <= 256 and 0 < h <= 256):
            return None

        def ler(hbmp):
            bih = BITMAPINFOHEADER(ctypes.sizeof(BITMAPINFOHEADER), w, -h, 1, 32, 0, 0, 0, 0, 0, 0)
            buf = ctypes.create_string_buffer(w * h * 4)
            if gdi32.GetDIBits(hdc, hbmp, 0, h, buf, ctypes.byref(bih), 0) != h:
                return None
            return bytearray(buf.raw)

        bgra = ler(info.hbmColor)
        if bgra is None:
            return None
        if not any(bgra[3::4]):                       # ícone antigo sem alfa: usa a máscara
            mascara = ler(info.hbmMask) if info.hbmMask else None
            for i in range(0, len(bgra), 4):
                transparente = mascara is not None and mascara[i] > 127
                bgra[i + 3] = 0 if transparente else 255
        rgba = bytearray(len(bgra))
        rgba[0::4], rgba[1::4], rgba[2::4], rgba[3::4] = bgra[2::4], bgra[1::4], bgra[0::4], bgra[3::4]
        return png_rgba(w, h, bytes(rgba))
    finally:
        gdi32.DeleteDC(hdc)
        if info.hbmColor:
            gdi32.DeleteObject(info.hbmColor)
        if info.hbmMask:
            gdi32.DeleteObject(info.hbmMask)


def icone(caminho, saida):
    import ctypes
    from ctypes import wintypes
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    shell32 = ctypes.WinDLL("shell32", use_last_error=True)
    user32.DestroyIcon.argtypes = [wintypes.HICON]
    hicon = None
    if caminho.lower().endswith(".exe"):            # ícone grande (64 px) direto do executável
        user32.PrivateExtractIconsW.argtypes = [wintypes.LPCWSTR, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                                ctypes.POINTER(wintypes.HICON), ctypes.POINTER(wintypes.UINT),
                                                wintypes.UINT, wintypes.UINT]
        h = wintypes.HICON()
        ident = wintypes.UINT()
        n = user32.PrivateExtractIconsW(caminho, 0, 64, 64, ctypes.byref(h), ctypes.byref(ident), 1, 0)
        if n and n != 0xFFFFFFFF and h:
            hicon = h.value
    if not hicon:                                    # .lnk/.url ou exe sem recurso: ícone do Explorer (32 px)
        class SHFILEINFOW(ctypes.Structure):
            _fields_ = [("hIcon", wintypes.HICON), ("iIcon", ctypes.c_int), ("dwAttributes", wintypes.DWORD),
                        ("szDisplayName", wintypes.WCHAR * 260), ("szTypeName", wintypes.WCHAR * 80)]
        shell32.SHGetFileInfoW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, ctypes.POINTER(SHFILEINFOW),
                                           wintypes.UINT, wintypes.UINT]
        shell32.SHGetFileInfoW.restype = ctypes.c_size_t
        sfi = SHFILEINFOW()
        if shell32.SHGetFileInfoW(caminho, 0, ctypes.byref(sfi), ctypes.sizeof(sfi), 0x100 | 0x0) and sfi.hIcon:
            hicon = sfi.hIcon                       # SHGFI_ICON | SHGFI_LARGEICON
    if not hicon:
        return 2
    try:
        dados = _icone_para_png(hicon)
    finally:
        user32.DestroyIcon(hicon)
    if not dados:
        return 3
    with open(saida, "wb") as f:
        f.write(dados)
    return 0


# ---------------------------------------------------------------- escolher arquivo
TITULO = "Rannov Control - escolha o jogo (.exe, .lnk ou .url)"


def _escolher_tk():
    import tkinter
    from tkinter import filedialog
    raiz = tkinter.Tk()
    raiz.withdraw()
    raiz.attributes("-topmost", True)
    raiz.lift()
    raiz.focus_force()
    try:
        caminho = filedialog.askopenfilename(
            parent=raiz, title=TITULO,
            filetypes=[("Jogos e atalhos", "*.exe *.lnk *.url"), ("Programas", "*.exe"), ("Atalhos", "*.lnk *.url")])
    finally:
        raiz.destroy()
    return caminho or None


def _escolher_comdlg():
    import ctypes
    from ctypes import wintypes

    class OPENFILENAMEW(ctypes.Structure):
        _fields_ = [("lStructSize", wintypes.DWORD), ("hwndOwner", wintypes.HWND), ("hInstance", wintypes.HINSTANCE),
                    ("lpstrFilter", wintypes.LPCWSTR), ("lpstrCustomFilter", wintypes.LPWSTR),
                    ("nMaxCustFilter", wintypes.DWORD), ("nFilterIndex", wintypes.DWORD), ("lpstrFile", wintypes.LPWSTR),
                    ("nMaxFile", wintypes.DWORD), ("lpstrFileTitle", wintypes.LPWSTR), ("nMaxFileTitle", wintypes.DWORD),
                    ("lpstrInitialDir", wintypes.LPCWSTR), ("lpstrTitle", wintypes.LPCWSTR), ("Flags", wintypes.DWORD),
                    ("nFileOffset", wintypes.WORD), ("nFileExtension", wintypes.WORD), ("lpstrDefExt", wintypes.LPCWSTR),
                    ("lCustData", wintypes.LPARAM), ("lpfnHook", ctypes.c_void_p), ("lpTemplateName", wintypes.LPCWSTR),
                    ("pvReserved", ctypes.c_void_p), ("dwReserved", wintypes.DWORD), ("FlagsEx", wintypes.DWORD)]

    comdlg = ctypes.WinDLL("comdlg32")
    comdlg.GetOpenFileNameW.argtypes = [ctypes.POINTER(OPENFILENAMEW)]
    buf = ctypes.create_unicode_buffer(1024)
    filtro = "Jogos e atalhos\0*.exe;*.lnk;*.url\0Programas\0*.exe\0\0"
    ofn = OPENFILENAMEW()
    ofn.lStructSize = ctypes.sizeof(OPENFILENAMEW)
    ofn.lpstrFilter = filtro
    ofn.lpstrFile = ctypes.cast(buf, wintypes.LPWSTR)
    ofn.nMaxFile = len(buf)
    ofn.lpstrTitle = TITULO
    # OFN_FILEMUSTEXIST | OFN_PATHMUSTEXIST | OFN_NODEREFERENCELINKS (devolve o próprio .lnk) | OFN_NOCHANGEDIR
    ofn.Flags = 0x1000 | 0x800 | 0x100000 | 0x8
    if comdlg.GetOpenFileNameW(ctypes.byref(ofn)):
        return buf.value
    return None


def escolher():
    try:
        caminho = _escolher_tk()
    except Exception:
        caminho = _escolher_comdlg()
    print(json.dumps({"caminho": caminho} if caminho else {"cancelado": True}))
    return 0


def main(argv):
    if len(argv) == 3 and argv[0] == "icone":
        return icone(argv[1], argv[2])
    if len(argv) == 1 and argv[0] == "escolher":
        return escolher()
    print("uso: icone <arquivo> <saida.png> | escolher", file=sys.stderr)
    return 64


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
