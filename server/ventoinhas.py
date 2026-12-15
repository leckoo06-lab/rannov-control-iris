"""v6: leitura REAL de ventoinhas (somente leitura). Nunca inventa RPM.

Fontes, na ordem:
  * GPU NVIDIA: fan.speed (%) do nvidia-smi (já coletado pela telemetria);
  * MSI Afterburner: entradas "Fan speed" (%) e "Fan tachometer" (RPM) da memória MAHM;
  * LibreHardwareMonitor / OpenHardwareMonitor: sensores Fan (RPM) e Control (%) via WMI
    (root\\LibreHardwareMonitor e root\\OpenHardwareMonitor) — só se o programa estiver aberto.
Controlar a velocidade não é feito: não existe API segura e genérica para isso.
"""
import json
import os
import re
import threading
import time

import psutil

from server import afterburner_fps, telemetria
from server.plataforma import E_WINDOWS, SIMULAR, executar

MOTIVO_CONTROLE = ("Só leitura: o Windows não tem um jeito seguro e padrão de mudar a velocidade das "
                   "ventoinhas. Para controlar, use o FanControl, o Afterburner (GPU) ou a BIOS.")
PROGRAMAS_HW = {"librehardwaremonitor.exe": "LibreHardwareMonitor", "openhardwaremonitor.exe": "OpenHardwareMonitor"}
_trava = threading.Lock()
_cache = {"quando": 0.0, "wmi": ([], None)}


def _rpm_valido(v):
    return isinstance(v, (int, float)) and v == v and 0 <= v <= 20000


def _pct_valido(v):
    return isinstance(v, (int, float)) and v == v and 0 <= v <= 100


def _da_gpu():
    gpu = telemetria.ler_gpu()
    pct = gpu.get("ventoinha_percentual")
    if gpu.get("disponivel") and _pct_valido(pct):
        return [{"nome": "GPU" + (" · %s" % gpu["nome"] if gpu.get("nome") else ""), "rpm": None,
                 "percentual": int(round(pct)), "fonte": "nvidia-smi", "grupo": "GPU"}]
    return []


def _do_afterburner():
    itens = []
    for nome, unidade, valor in afterburner_fps.ler_entradas():
        n = nome.lower()
        if "fan" not in n:
            continue
        u = unidade.lower()
        if "rpm" in u or "tachometer" in n:
            if _rpm_valido(valor):
                itens.append({"nome": nome, "rpm": int(round(valor)), "percentual": None, "fonte": "MSI Afterburner", "grupo": "GPU"})
        elif "%" in u or "speed" in n:
            if _pct_valido(valor):
                itens.append({"nome": nome, "rpm": None, "percentual": int(round(valor)), "fonte": "MSI Afterburner", "grupo": "GPU"})
    return itens


def _programa_hw_aberto():
    for p in psutil.process_iter(["name"]):
        nome = (p.info.get("name") or "").lower()
        if nome in PROGRAMAS_HW:
            return PROGRAMAS_HW[nome]
    return None


def _sensores_wmi(namespace):
    """[{Name, SensorType, Value, Parent, Identifier}] via Get-CimInstance (sem janela)."""
    script = ("$ErrorActionPreference='Stop'; Get-CimInstance -Namespace 'root/%s' -ClassName Sensor "
              "-Filter \"SensorType='Fan' OR SensorType='Control'\" | "
              "Select-Object Name,SensorType,Value,Parent,Identifier | ConvertTo-Json -Compress" % namespace)
    r = executar(["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", script], timeout=6)
    if r.returncode != 0 or not r.stdout.strip():
        return None
    dados = json.loads(r.stdout)
    return dados if isinstance(dados, list) else [dados]


def _sensores_teste():
    caminho = os.environ.get("RANNOV_LHM_ARQUIVO")
    if not (SIMULAR and caminho):
        return None
    try:
        with open(caminho, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def _interpretar_sensores(sensores, fonte):
    """Junta 'Fan #N' (RPM) com 'Fan Control #N' (%) do mesmo componente."""
    por_chave, ordem = {}, []
    for s in sensores or []:
        if not isinstance(s, dict):
            continue
        tipo, nome, valor = s.get("SensorType"), str(s.get("Name") or "")[:40], s.get("Value")
        if tipo not in ("Fan", "Control") or not nome:
            continue
        m = re.search(r"#\s*(\d+)\s*$", nome)
        chave = (str(s.get("Parent") or ""), m.group(1) if m else nome)
        if chave not in por_chave:
            por_chave[chave] = {"nome": nome if tipo == "Fan" else re.sub(r"(?i)\s*control", "", nome),
                                "rpm": None, "percentual": None, "fonte": fonte,
                                "grupo": _grupo(str(s.get("Parent") or s.get("Identifier") or ""))}
            ordem.append(chave)
        item = por_chave[chave]
        if tipo == "Fan" and _rpm_valido(valor):
            item["rpm"] = int(round(valor))
            item["nome"] = nome
        elif tipo == "Control" and _pct_valido(valor):
            item["percentual"] = int(round(valor))
    return [por_chave[c] for c in ordem if por_chave[c]["rpm"] is not None or por_chave[c]["percentual"] is not None]


def _grupo(parent):
    p = parent.lower()
    if "gpu" in p:
        return "GPU"
    if "lpc" in p or "mainboard" in p or "motherboard" in p:
        return "Placa-mãe"
    if "cpu" in p:
        return "CPU"
    return "Outros"


def _do_monitor(forcar=False):
    """(itens, nome_do_programa ou None). Cache de 4 s (o PowerShell demora ~1 s)."""
    agora = time.time()
    with _trava:
        if not forcar and agora - _cache["quando"] < 4.0:
            return _cache["wmi"]
    teste = _sensores_teste()
    if teste is not None:
        resultado = (_interpretar_sensores(teste, "LibreHardwareMonitor"), "LibreHardwareMonitor")
    elif E_WINDOWS:
        programa = _programa_hw_aberto()
        resultado = ([], None)
        if programa:
            try:
                sensores = _sensores_wmi(programa)
                resultado = (_interpretar_sensores(sensores, programa), programa)
            except Exception:
                resultado = ([], programa)
    else:
        resultado = ([], None)
    with _trava:
        _cache.update(quando=time.time(), wmi=resultado)
    return resultado


def ler(forcar=False):
    itens = []
    fontes = []
    g = _da_gpu()
    if g:
        itens += g
        fontes.append("nvidia-smi")
    a = _do_afterburner()
    if g:      # a % da GPU já veio do nvidia-smi: do Afterburner fica só o RPM
        a = [i for i in a if i["rpm"] is not None]
    if a:
        itens += a
        fontes.append("MSI Afterburner")
    m, programa = _do_monitor(forcar)
    if m:
        itens += m
        fontes.append(programa)
    return {
        "disponivel": bool(itens),
        "itens": itens,
        "fontes": fontes,
        "monitor_aberto": programa,
        "controle": {"disponivel": False, "motivo": MOTIVO_CONTROLE},
    }
