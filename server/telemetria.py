"""Coleta em segundo plano: CPU, GPU (nvidia-smi em cache), rede, processos e ping.

Nada aqui bloqueia o /api/status: as leituras lentas acontecem em threads
próprias e o endpoint só copia o último valor.
"""
import csv
import io
import re
import threading
import time

import psutil

from server.configuracao import ler_painel
from server.plataforma import E_WINDOWS, executar

_trava = threading.Lock()
_estado = {
    "cpu": 0.0,
    "cpu_por_nucleo": [],
    "gpu": None,              # dict ou None
    "gpu_lido_em": 0.0,
    "rede": {"disponivel": False, "interfaces_ativas": [], "download_mbps": None, "upload_mbps": None},
    "processos": [],
    "processos_lido_em": 0.0,
    "ping": {"alvo": None, "ms": None, "ok": False, "lido_em": 0.0},
}
_iniciado = False

GPU_VAZIA = {
    "disponivel": False, "utilizacao": None, "temperatura": None, "memoria_usada": None, "memoria_total": None,
    "nome": None, "potencia_w": None, "potencia_limite_w": None, "clock_mhz": None, "clock_memoria_mhz": None,
    "ventoinha_percentual": None,
}
CAMPOS_GPU = "name,utilization.gpu,temperature.gpu,memory.used,memory.total,power.draw,power.limit,clocks.gr,clocks.mem,fan.speed"


# ---------------------------------------------------------------- GPU
def _numero(texto, tipo=float):
    texto = (texto or "").strip()
    if not texto or texto.startswith("[") or texto.upper() in ("N/A", "NOT SUPPORTED"):
        return None
    try:
        return tipo(float(texto))
    except ValueError:
        return None


def _ler_nvidia_smi():
    try:
        r = executar(["nvidia-smi", "--query-gpu=" + CAMPOS_GPU, "--format=csv,noheader,nounits"], timeout=4)
    except (OSError, ValueError, Exception):
        return None
    if r.returncode != 0 or not r.stdout.strip():
        return None
    linha = next(csv.reader(io.StringIO(r.stdout.strip().splitlines()[0]), skipinitialspace=True), [])
    if len(linha) != 10:
        return None
    util, temp, usada, total = (_numero(v, int) for v in linha[1:5])
    if util is None or usada is None or not total:
        return None
    return {
        "disponivel": True, "utilizacao": util, "temperatura": temp, "memoria_usada": usada, "memoria_total": total,
        "nome": linha[0].strip() or None,
        "potencia_w": _numero(linha[5]), "potencia_limite_w": _numero(linha[6]),
        "clock_mhz": _numero(linha[7], int), "clock_memoria_mhz": _numero(linha[8], int),
        "ventoinha_percentual": _numero(linha[9], int),
    }


def ler_gpu():
    with _trava:
        gpu, lido = _estado["gpu"], _estado["gpu_lido_em"]
    if gpu is None or time.time() - lido > 10:   # leitura velha = indisponível
        return dict(GPU_VAZIA)
    return dict(gpu)


# ---------------------------------------------------------------- CPU
def ler_cpu():
    with _trava:
        cpu, nucleos = _estado["cpu"], list(_estado["cpu_por_nucleo"])
    freq_atual = freq_max = None
    try:
        f = psutil.cpu_freq()
        if f:
            freq_atual = round(f.current) if f.current else None
            freq_max = round(f.max) if f.max else None
    except (OSError, NotImplementedError, AttributeError):
        pass
    return {
        "cpu": cpu,
        "cpu_por_nucleo": nucleos,
        "cpu_freq_mhz": freq_atual,
        "cpu_freq_max_mhz": freq_max,
        "cpu_nucleos_logicos": psutil.cpu_count(logical=True),
        "cpu_nucleos_fisicos": psutil.cpu_count(logical=False),
    }


# ---------------------------------------------------------------- rede
def _interfaces_ativas():
    ativas = []
    try:
        stats = psutil.net_if_stats()
    except OSError:
        return ativas
    for nome, st in stats.items():
        baixo = nome.lower()
        if not st.isup or "loopback" in baixo or baixo == "lo" or baixo.startswith(("vethernet", "veth", "docker", "br-", "virbr")):
            continue
        ativas.append(nome)
    return sorted(ativas)


def ler_rede():
    with _trava:
        r = dict(_estado["rede"])
        r["interfaces_ativas"] = list(r["interfaces_ativas"])
    return r


# ---------------------------------------------------------------- processos
def ler_processos(ordem="cpu", limite=10):
    with _trava:
        lista = [dict(p) for p in _estado["processos"]]
        lido = _estado["processos_lido_em"]
    chave = "memoria_mb" if ordem == "memoria" else "cpu"
    lista.sort(key=lambda p: (p[chave] or 0), reverse=True)
    return {"atualizado_ha_s": round(time.time() - lido, 1) if lido else None,
            "nucleos": psutil.cpu_count(logical=True), "ordem": "memoria" if chave == "memoria_mb" else "cpu",
            "processos": lista[:max(1, min(int(limite), 50))]}


def mapa_processos():
    """{pid: {"cpu": %, "memoria_mb": MB}} da última leitura (CPU já dividida pelos núcleos)."""
    with _trava:
        return {p["pid"]: {"cpu": p["cpu"], "memoria_mb": p["memoria_mb"]} for p in _estado["processos"]}


# ---------------------------------------------------------------- ping
_RE_MS = re.compile(r"[=<]\s*(\d+(?:[.,]\d+)?)\s*ms", re.IGNORECASE)


def _ping(alvo):
    cmd = ["ping", "-n", "1", "-w", "1000", alvo] if E_WINDOWS else ["ping", "-c", "1", "-W", "1", alvo]
    try:
        r = executar(cmd, timeout=3)
    except Exception:
        return None
    if r.returncode != 0:
        return None
    m = _RE_MS.search(r.stdout)
    return float(m.group(1).replace(",", ".")) if m else None


def ler_ping():
    with _trava:
        p = dict(_estado["ping"])
    lido = p.pop("lido_em")
    p["atualizado_ha_s"] = round(time.time() - lido, 1) if lido else None
    return p


# ---------------------------------------------------------------- threads
def _laco_rapido():
    """CPU e rede a cada 1 s; processos a cada 3 s."""
    psutil.cpu_percent(interval=None, percpu=True)
    anterior = None
    procs = {}
    volta = 0
    while True:
        inicio = time.time()
        try:
            por_nucleo = psutil.cpu_percent(interval=None, percpu=True)
            total = round(sum(por_nucleo) / len(por_nucleo), 1) if por_nucleo else 0.0
            with _trava:
                _estado["cpu"], _estado["cpu_por_nucleo"] = total, [round(v, 1) for v in por_nucleo]
        except Exception:
            pass
        try:
            ativas = _interfaces_ativas()
            cont = psutil.net_io_counters(pernic=True)
            recv = sum(cont[n].bytes_recv for n in ativas if n in cont)
            sent = sum(cont[n].bytes_sent for n in ativas if n in cont)
            agora = time.time()
            rede = {"disponivel": bool(ativas), "interfaces_ativas": ativas, "download_mbps": None, "upload_mbps": None}
            if anterior and ativas and anterior[3] == ativas:
                dt = max(agora - anterior[0], 0.001)
                rede["download_mbps"] = round(max(recv - anterior[1], 0) * 8 / dt / 1_000_000, 2)
                rede["upload_mbps"] = round(max(sent - anterior[2], 0) * 8 / dt / 1_000_000, 2)
            anterior = (agora, recv, sent, ativas)
            with _trava:
                _estado["rede"] = rede
        except Exception:
            pass
        if volta % 3 == 0:
            try:
                nucleos = psutil.cpu_count(logical=True) or 1
                vistos, lista = set(), []
                for p in psutil.process_iter(["pid", "name"]):
                    pid = p.info["pid"]
                    if pid == 0:
                        continue
                    vistos.add(pid)
                    proc = procs.get(pid)
                    if proc is None:
                        procs[pid] = proc = p
                        try:
                            proc.cpu_percent(None)   # primeira chamada só prepara
                        except psutil.Error:
                            pass
                        continue
                    try:
                        with proc.oneshot():
                            cpu = proc.cpu_percent(None) / nucleos
                            mem = proc.memory_info().rss / 1024 / 1024
                    except psutil.Error:
                        continue
                    lista.append({"pid": pid, "nome": (p.info["name"] or "?")[:60], "cpu": round(cpu, 1), "memoria_mb": round(mem)})
                for pid in list(procs):
                    if pid not in vistos:
                        procs.pop(pid, None)
                with _trava:
                    _estado["processos"], _estado["processos_lido_em"] = lista, time.time()
            except Exception:
                pass
        volta += 1
        time.sleep(max(0.2, 1.0 - (time.time() - inicio)))


def _laco_gpu():
    """nvidia-smi a cada 2 s numa thread própria (pode demorar sem travar a CPU)."""
    falhas = 0
    while True:
        gpu = _ler_nvidia_smi()
        if gpu:
            falhas = 0
            with _trava:
                _estado["gpu"], _estado["gpu_lido_em"] = gpu, time.time()
        else:
            falhas += 1
        # sem GPU NVIDIA: tenta de novo a cada 30 s em vez de 2 s
        time.sleep(2 if falhas < 5 else 30)


def _laco_ping():
    while True:
        cfg = ler_painel()
        alvo = cfg["ping_alvo"]
        ms = _ping(alvo)
        with _trava:
            _estado["ping"] = {"alvo": alvo, "ms": ms, "ok": ms is not None, "lido_em": time.time()}
        time.sleep(cfg["ping_intervalo_segundos"])


def iniciar():
    global _iniciado
    if _iniciado:
        return
    _iniciado = True
    threading.Thread(target=_laco_rapido, name="rannov-telemetria", daemon=True).start()
    threading.Thread(target=_laco_gpu, name="rannov-gpu", daemon=True).start()
    threading.Thread(target=_laco_ping, name="rannov-ping", daemon=True).start()
