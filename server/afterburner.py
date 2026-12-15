import mmap
import struct

NOME_MEMORIA = "MAHMSharedMemory"
SEM_LEITURA = 3.0e38  # valores acima disso significam "sem dados"


def ler_temperatura_cpu():
    """Retorna a temperatura da CPU (float) lida do MSI Afterburner, ou None se indisponível."""
    try:
        m = mmap.mmap(-1, 32, NOME_MEMORIA)
        assinatura, versao, tam_cabecalho, qtd, tam_item = struct.unpack_from("<4sIIII", m, 0)
        m.close()
        if assinatura != b"MHAM" or qtd == 0:
            return None

        m = mmap.mmap(-1, tam_cabecalho + qtd * tam_item, NOME_MEMORIA)
        try:
            for i in range(qtd):
                pos = tam_cabecalho + i * tam_item
                nome = m[pos:pos + 260].split(b"\0")[0].decode("latin-1")
                if nome == "CPU temperature":
                    valor = struct.unpack_from("<f", m, pos + 1300)[0]
                    if valor > SEM_LEITURA:
                        return None
                    return round(valor, 1)
        finally:
            m.close()
    except Exception:
        return None
    return None