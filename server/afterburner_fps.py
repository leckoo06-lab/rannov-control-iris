"""FPS, frametime e 1% low lidos da memória compartilhada do MSI Afterburner (somente leitura).

Só funciona se o Afterburner (com o RivaTuner) estiver aberto e monitorando
"Framerate" (e, se quiser, "Frametime" e "Framerate 1% low"). O que não
estiver lá volta None e o painel mostra "Indisponível".
Nunca cria a memória compartilhada; apenas abre a existente para leitura.
"""
import os
import struct
import time

from server.plataforma import E_WINDOWS, SIMULAR

NOME = "MAHMSharedMemory"
ASSINATURA = 0x4D41484D      # 'MAHM'
FLT_MAX = 3.0e38


def _ler_bytes():
    import ctypes
    from ctypes import wintypes
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.OpenFileMappingW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
    k32.OpenFileMappingW.restype = wintypes.HANDLE
    k32.MapViewOfFile.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, ctypes.c_size_t]
    k32.MapViewOfFile.restype = ctypes.c_void_p
    k32.UnmapViewOfFile.argtypes = [ctypes.c_void_p]
    k32.CloseHandle.argtypes = [wintypes.HANDLE]

    class MBI(ctypes.Structure):
        _fields_ = [("BaseAddress", ctypes.c_void_p), ("AllocationBase", ctypes.c_void_p),
                    ("AllocationProtect", wintypes.DWORD), ("PartitionId", wintypes.WORD),
                    ("RegionSize", ctypes.c_size_t), ("State", wintypes.DWORD),
                    ("Protect", wintypes.DWORD), ("Type", wintypes.DWORD)]

    k32.VirtualQuery.argtypes = [ctypes.c_void_p, ctypes.POINTER(MBI), ctypes.c_size_t]
    k32.VirtualQuery.restype = ctypes.c_size_t

    h = k32.OpenFileMappingW(0x0004, False, NOME)          # FILE_MAP_READ
    if not h:
        return None
    try:
        vista = k32.MapViewOfFile(h, 0x0004, 0, 0, 0)
        if not vista:
            return None
        try:
            mbi = MBI()
            if not k32.VirtualQuery(vista, ctypes.byref(mbi), ctypes.sizeof(mbi)):
                return None
            tamanho = min(int(mbi.RegionSize), 4 * 1024 * 1024)
            return ctypes.string_at(vista, tamanho)
        finally:
            k32.UnmapViewOfFile(vista)
    finally:
        k32.CloseHandle(h)


# Nomes das entradas no MAHM (o Afterburner usa nomes em inglês em szSrcName).
NOMES = {
    "fps": ("framerate", "fps"),
    "frametime_ms": ("frametime", "frame time"),
    "low1": ("framerate 1% low", "1% low framerate", "framerate 1% low (fps)"),
    "low01": ("framerate 0.1% low", "0.1% low framerate"),
}
VAZIO = {"disponivel": False, "fps": None, "frametime_ms": None, "low1": None, "low01": None, "fonte": None}


def interpretar_tudo(dados, agora=None):
    """Lê Framerate, Frametime e (se o RTSS expuser) 1% / 0.1% low do bloco MAHM.

    Estrutura (MAHM v2): cabeçalho com assinatura, versão, tamanho do cabeçalho,
    nº de entradas, tamanho da entrada e hora da última atualização; cada entrada
    tem 5 textos de 260 bytes e o valor (float) no deslocamento 1300.
    Devolve sempre um dict; valores ausentes ficam None (= Indisponível)."""
    r = dict(VAZIO)
    if not dados or len(dados) < 32:
        return r
    assinatura, _versao, cab, n, tam, hora = struct.unpack_from("<5Ii", dados, 0)
    if assinatura != ASSINATURA or not (32 <= cab <= 4096) or not (1304 <= tam <= 8192) or n > 1024:
        return r
    agora = time.time() if agora is None else agora
    # hora da última atualização (time_t de 32 bits): só confiamos se for plausível;
    # se estiver bem longe de agora, o Afterburner parou de atualizar -> dado velho não vale
    if 1500000000 < hora and abs(agora - hora) > 15:
        return r
    achados = {}
    for i in range(n):
        ini = cab + i * tam
        if ini + 1304 > len(dados):
            break
        nome = dados[ini:ini + 260].split(b"\x00", 1)[0].decode("latin-1", "replace").strip().lower()
        for chave, nomes in NOMES.items():
            if nome in nomes and chave not in achados:
                valor = struct.unpack_from("<f", dados, ini + 1300)[0]
                limite = 1000.0 if chave == "frametime_ms" else 2000.0
                if valor == valor and 0 < valor <= limite and valor < FLT_MAX:
                    achados[chave] = valor
    if "fps" in achados:
        r["fps"] = round(achados["fps"])
    if "frametime_ms" in achados:
        r["frametime_ms"] = round(achados["frametime_ms"], 1)
    for k in ("low1", "low01"):
        if k in achados:
            r[k] = round(achados[k])
    r["disponivel"] = r["fps"] is not None or r["frametime_ms"] is not None
    r["fonte"] = "MSI Afterburner" if r["disponivel"] else None
    return r


def interpretar(dados):
    """Compatibilidade: só o FPS (ou None)."""
    return interpretar_tudo(dados)["fps"]


def _ler_arquivo_teste():
    """Só em teste (RANNOV_SIMULAR=1 + RANNOV_MAHM_ARQUIVO): lê um bloco MAHM gravado em arquivo,
    para exercitar o mesmo interpretador sem Windows. Nunca usado fora do modo de teste."""
    caminho = os.environ.get("RANNOV_MAHM_ARQUIVO")
    if not (SIMULAR and caminho):
        return None
    try:
        with open(caminho, "rb") as f:
            return f.read(4 * 1024 * 1024)
    except OSError:
        return None


def ler():
    try:
        if E_WINDOWS:
            return interpretar_tudo(_ler_bytes())
        dados = _ler_arquivo_teste()
        return interpretar_tudo(dados) if dados else dict(VAZIO)
    except (OSError, ValueError, struct.error):
        return dict(VAZIO)


def ler_fps():
    return ler()["fps"]


def entradas(dados, agora=None):
    """v6: todas as entradas do bloco MAHM como [(nome, unidade, valor)], com as mesmas
    checagens de cabeçalho e de dado velho do interpretar_tudo. Lista vazia = indisponível."""
    if not dados or len(dados) < 32:
        return []
    assinatura, _versao, cab, n, tam, hora = struct.unpack_from("<5Ii", dados, 0)
    if assinatura != ASSINATURA or not (32 <= cab <= 4096) or not (1304 <= tam <= 8192) or n > 1024:
        return []
    agora = time.time() if agora is None else agora
    if 1500000000 < hora and abs(agora - hora) > 15:
        return []
    saida = []
    for i in range(n):
        ini = cab + i * tam
        if ini + 1304 > len(dados):
            break
        nome = dados[ini:ini + 260].split(b"\x00", 1)[0].decode("latin-1", "replace").strip()
        unidade = dados[ini + 260:ini + 520].split(b"\x00", 1)[0].decode("latin-1", "replace").strip()
        valor = struct.unpack_from("<f", dados, ini + 1300)[0]
        if nome and valor == valor and abs(valor) < FLT_MAX:
            saida.append((nome[:60], unidade[:12], valor))
    return saida


def ler_entradas():
    try:
        if E_WINDOWS:
            return entradas(_ler_bytes())
        dados = _ler_arquivo_teste()
        return entradas(dados) if dados else []
    except (OSError, ValueError, struct.error):
        return []
