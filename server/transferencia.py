# v13.9 — REFORÇO DO FONE (Equalizer APO) + ÁREA DE TRANSFERÊNCIA celular <-> PC.
import ctypes
import ctypes.wintypes as wt
import io
import os
import re
import time

# ------------------------------------------------------------------ reforço do fone
CONFIG_APO = r"C:\Program Files\EqualizerAPO\config\config.txt"
FONE_GUID = "{f60fe5b5-0e14-426d-938b-ad0ef2fd089c}"   # "Had fone" (Alto-falantes High Definition Audio Device)
MAX_DB = 15


def reforco():
    if not os.path.exists(CONFIG_APO):
        return {"instalado": False, "db": 0}
    try:
        txt = open(CONFIG_APO, encoding="utf-8-sig", errors="replace").read()
        m = re.search(r"^\s*Preamp:\s*([+-]?\d+(?:\.\d+)?)\s*dB", txt, re.M)
        return {"instalado": True, "db": float(m.group(1)) if m else 0.0, "max": MAX_DB}
    except OSError as e:
        return {"instalado": True, "db": 0, "erro": str(e)}


def definir_reforco(db):
    db = max(0.0, min(float(MAX_DB), round(float(db) * 2) / 2))
    with open(CONFIG_APO, "w", encoding="ascii") as f:     # o Equalizer APO relê sozinho ao salvar
        f.write("# RANNOV CONTROL - reforco de volume do fone (o painel ajusta este valor)\n"
                "Device: %s\nPreamp: %s dB\n" % (FONE_GUID, ("%g" % db)))
    return reforco()


# ------------------------------------------------------------------ área de transferência do Windows
_u, _k = ctypes.windll.user32, ctypes.windll.kernel32
_u.OpenClipboard.argtypes = [wt.HWND]; _u.SetClipboardData.argtypes = [wt.UINT, wt.HANDLE]
_u.SetClipboardData.restype = wt.HANDLE; _u.GetClipboardData.restype = wt.HANDLE
_u.GetClipboardData.argtypes = [wt.UINT]; _u.IsClipboardFormatAvailable.argtypes = [wt.UINT]
_k.GlobalAlloc.restype = wt.HGLOBAL; _k.GlobalAlloc.argtypes = [wt.UINT, ctypes.c_size_t]
_k.GlobalLock.restype = ctypes.c_void_p; _k.GlobalLock.argtypes = [wt.HGLOBAL]
_k.GlobalUnlock.argtypes = [wt.HGLOBAL]; _k.GlobalSize.argtypes = [wt.HGLOBAL]; _k.GlobalSize.restype = ctypes.c_size_t
_s = ctypes.windll.shell32
_s.DragQueryFileW.argtypes = [wt.HANDLE, wt.UINT, wt.LPWSTR, wt.UINT]; _s.DragQueryFileW.restype = wt.UINT
CF_UNICODETEXT, CF_DIB, CF_HDROP = 13, 8, 15
PASTA_RECEBIDOS = os.path.join(os.path.expanduser("~"), "Downloads", "Do celular")


def _abrir():
    for _ in range(20):
        if _u.OpenClipboard(None):
            return
        time.sleep(0.05)
    raise RuntimeError("área de transferência ocupada por outro programa")


def _por(formato, dados):
    h = _k.GlobalAlloc(0x0042, len(dados))      # GMEM_MOVEABLE | GMEM_ZEROINIT
    p = _k.GlobalLock(h)
    ctypes.memmove(p, dados, len(dados))
    _k.GlobalUnlock(h)
    if not _u.SetClipboardData(formato, h):
        raise RuntimeError("Windows recusou a área de transferência")


def copiar_texto(texto):
    _abrir()
    try:
        _u.EmptyClipboard()
        _por(CF_UNICODETEXT, (texto + "\0").encode("utf-16-le"))
    finally:
        _u.CloseClipboard()


def _salvar_recebido(nome, dados):
    os.makedirs(PASTA_RECEBIDOS, exist_ok=True)
    nome = re.sub(r'[\\/:*?"<>|]+', "_", os.path.basename(nome or "arquivo"))[:120] or "arquivo"
    base, ext = os.path.splitext(nome)
    caminho = os.path.join(PASTA_RECEBIDOS, nome)
    n = 1
    while os.path.exists(caminho):
        caminho = os.path.join(PASTA_RECEBIDOS, "%s (%d)%s" % (base, n, ext)); n += 1
    with open(caminho, "wb") as f:
        f.write(dados)
    return caminho


def copiar_imagem(dados, nome="imagem.png"):
    """Põe a imagem na área de transferência (cola em WhatsApp, Word, Paint, Discord...) e também como arquivo
    (cola numa pasta). Guarda uma cópia em Downloads\\Do celular."""
    from PIL import Image
    img = Image.open(io.BytesIO(dados))
    img.load()
    caminho = _salvar_recebido(nome if os.path.splitext(nome)[1] else nome + ".png", dados)
    buf = io.BytesIO()
    img.convert("RGB").save(buf, "BMP")
    dib = buf.getvalue()[14:]                     # BMP sem o cabeçalho de arquivo = CF_DIB
    _abrir()
    try:
        _u.EmptyClipboard()
        _por(CF_DIB, dib)
        _por(CF_HDROP, _dropfiles([caminho]))
    finally:
        _u.CloseClipboard()
    return caminho


def _dropfiles(caminhos):
    lista = ("\0".join(caminhos) + "\0\0").encode("utf-16-le")
    cab = (20).to_bytes(4, "little") + b"\0" * 12 + (1).to_bytes(4, "little")   # DROPFILES, fWide=1
    return cab + lista


def copiar_arquivo(dados, nome):
    caminho = _salvar_recebido(nome, dados)
    _abrir()
    try:
        _u.EmptyClipboard()
        _por(CF_HDROP, _dropfiles([caminho]))
    finally:
        _u.CloseClipboard()
    return caminho


def ler():
    """O que está copiado no PC agora: texto, imagem (PNG em bytes) ou lista de arquivos."""
    _abrir()
    try:
        if _u.IsClipboardFormatAvailable(CF_UNICODETEXT):
            h = _u.GetClipboardData(CF_UNICODETEXT)
            p = _k.GlobalLock(h)
            try:
                return {"tipo": "texto", "texto": ctypes.wstring_at(p)}
            finally:
                _k.GlobalUnlock(h)
        if _u.IsClipboardFormatAvailable(CF_DIB):
            h = _u.GetClipboardData(CF_DIB)
            p = _k.GlobalLock(h)
            try:
                dib = ctypes.string_at(p, _k.GlobalSize(h))
            finally:
                _k.GlobalUnlock(h)
            from PIL import Image
            tam_cab = int.from_bytes(dib[0:4], "little")
            bits = int.from_bytes(dib[14:16], "little")
            cores = int.from_bytes(dib[32:36], "little")
            comp = int.from_bytes(dib[16:20], "little")
            extra = (cores or (1 << bits if bits <= 8 else 0)) * 4 + (12 if comp == 3 and tam_cab == 40 else 0)
            cab = b"BM" + (14 + len(dib)).to_bytes(4, "little") + b"\0\0\0\0" + (14 + tam_cab + extra).to_bytes(4, "little")
            img = Image.open(io.BytesIO(cab + dib))
            out = io.BytesIO()
            img.save(out, "PNG")
            return {"tipo": "imagem", "png": out.getvalue()}
        if _u.IsClipboardFormatAvailable(CF_HDROP):
            h = _u.GetClipboardData(CF_HDROP)
            n = _s.DragQueryFileW(h, 0xFFFFFFFF, None, 0)
            arqs = []
            for i in range(min(n, 20)):
                b = ctypes.create_unicode_buffer(1024)
                _s.DragQueryFileW(h, i, b, 1024)
                arqs.append(b.value)
            return {"tipo": "arquivos", "arquivos": arqs}
        return {"tipo": "vazio"}
    finally:
        _u.CloseClipboard()


def colar_no_pc():
    """Aperta Ctrl+V onde o cursor estiver."""
    from server.celular import _INPUT, _KEYBDINPUT, _SendInput
    for vk, f in ((0x11, 0), (0x56, 0), (0x56, 2), (0x11, 2)):
        i = _INPUT(type=1)
        i.u.ki = _KEYBDINPUT(vk, 0, f, 0, 0)
        _SendInput(1, ctypes.byref(i), ctypes.sizeof(_INPUT))
