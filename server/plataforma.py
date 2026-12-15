"""Detecção de plataforma e utilidades comuns (RANNOV CONTROL v7).

Tudo que é exclusivo do Windows passa por aqui, para o servidor também
rodar em Linux durante os testes (com recursos do Windows indisponíveis).
"""
import os
import subprocess

E_WINDOWS = os.name == "nt"

# RANNOV_SIMULAR=1 -> ações (abrir apps, energia, teclas de mídia) são apenas
# registradas, nunca executadas. Usado só em testes.
SIMULAR = os.environ.get("RANNOV_SIMULAR") == "1"

# Evita janelas de console piscando quando o servidor roda oculto (iniciar.vbs).
SEM_JANELA = 0x08000000 if E_WINDOWS else 0          # CREATE_NO_WINDOW
DESANEXADO = 0x00000008 | 0x00000200 if E_WINDOWS else 0  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP

PASTA_PROJETO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PASTA_CONFIG = os.path.join(PASTA_PROJETO, "config")
PASTA_LOGS = os.path.join(PASTA_PROJETO, "logs")
PASTA_DADOS = os.path.join(PASTA_PROJETO, "dados")          # v12: tudo que é pessoal e gerado no PC (fora do zip)


VERSAO = "12.3"


def executar(comando, timeout=5, encoding=None):
    """subprocess.run sem janela, com saída em texto. Nunca usa shell.

    encoding="oem" no Windows lê corretamente a saída de ferramentas de console
    (ex.: powercfg) com acentos."""
    if encoding == "oem" and not E_WINDOWS:
        encoding = None
    return subprocess.run(
        comando, capture_output=True, text=True, timeout=timeout,
        creationflags=SEM_JANELA, errors="replace", encoding=encoding,
    )
