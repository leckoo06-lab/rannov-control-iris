"""Áudio do Windows via pycaw (volume geral, mudo, volume por aplicativo, saída padrão) e teclas de mídia.

Saída padrão (v5): lista as saídas de reprodução ATIVAS (MMDevice eRender +
DEVICE_STATE_ACTIVE) e troca a padrão pelo IPolicyConfig (interface COM não
documentada do Windows, usada pelo próprio painel de Som) nos três papéis:
eConsole, eMultimedia e eCommunications. Se o pycaw instalado já tiver
AudioUtilities.SetDefaultDevice, usamos ele primeiro.

Todas as chamadas COM rodam numa única thread dedicada (com CoInitialize),
porque objetos COM de áudio não devem ser usados entre threads.
Em Linux, ou sem pycaw/comtypes instalados, tudo responde "indisponível".
"""
import concurrent.futures
import inspect
import json
import os
import tempfile
import threading
import time

from server.plataforma import E_WINDOWS, PASTA_CONFIG, SIMULAR

MOTIVO = None
try:
    if not E_WINDOWS:
        raise ImportError("disponível apenas no Windows")
    import comtypes                                    # noqa: E402
    from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume  # noqa: E402
except Exception as erro:                              # ImportError, OSError…
    AudioUtilities = None
    MOTIVO = "Áudio indisponível: " + (str(erro) or erro.__class__.__name__)
    if E_WINDOWS:
        MOTIVO += " (instale com: pip install pycaw comtypes)"


class AudioIndisponivel(Exception):
    pass


def _iniciar_com():
    if AudioUtilities is not None:
        comtypes.CoInitialize()


_executor = concurrent.futures.ThreadPoolExecutor(max_workers=1, initializer=_iniciar_com, thread_name_prefix="rannov-audio")


def _na_thread_de_audio(funcao, *args):
    if AudioUtilities is None:
        raise AudioIndisponivel(MOTIVO)
    return _executor.submit(funcao, *args).result(timeout=8)


def _alto_falantes():
    disp = AudioUtilities.GetSpeakers()
    if disp is None:
        raise AudioIndisponivel("Nenhum dispositivo de saída padrão")
    if hasattr(disp, "EndpointVolume"):          # pycaw >= 2024
        return disp.EndpointVolume, getattr(disp, "FriendlyName", None)
    from comtypes import CLSCTX_ALL             # pycaw antigo
    iface = disp.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
    # v12.1: QueryInterface (faz AddRef). O ctypes.cast antigo não fazia AddRef e o objeto COM era solto duas
    # vezes (mesmo defeito que derrubava o servidor na trava de mídia do "Ei, Íris").
    vol = iface.QueryInterface(IAudioEndpointVolume)
    del iface
    nome = None
    try:
        nome = AudioUtilities.CreateDevice(disp).FriendlyName
    except Exception:
        pass
    return vol, nome


def _nome_sessao(s):
    try:
        if s.Process is not None:
            nome = s.Process.name()
            return nome[:-4] if nome.lower().endswith(".exe") else nome
    except Exception:
        pass
    if s.ProcessId == 0:
        return "Sons do sistema"
    nome = getattr(s, "DisplayName", "") or ""
    return nome if nome and not nome.startswith("@") else "PID %s" % s.ProcessId


def _ler():
    vol, nome = _alto_falantes()
    sessoes = {}
    for s in AudioUtilities.GetAllSessions():
        try:
            sv = s.SimpleAudioVolume
            pid = int(s.ProcessId)
            if pid in sessoes:     # um app pode ter várias sessões: mostra uma linha
                continue
            sessoes[pid] = {"pid": pid, "nome": _nome_sessao(s)[:60],
                            "volume": round(sv.GetMasterVolume() * 100), "mudo": bool(sv.GetMute())}
        except Exception:
            continue
    return {
        "disponivel": True,
        "dispositivo": nome,
        "volume": round(vol.GetMasterVolumeLevelScalar() * 100),
        "mudo": bool(vol.GetMute()),
        "sessoes": sorted(sessoes.values(), key=lambda x: (x["pid"] != 0, x["nome"].lower())),
    }


def _definir_volume(valor):
    vol, _ = _alto_falantes()
    vol.SetMasterVolumeLevelScalar(valor / 100.0, None)


def _definir_mudo(mudo):
    vol, _ = _alto_falantes()
    vol.SetMute(1 if mudo else 0, None)


def _sessoes_do_pid(pid):
    achadas = [s for s in AudioUtilities.GetAllSessions() if int(s.ProcessId) == pid]
    if not achadas:
        raise KeyError(pid)
    return achadas


def _sessao_volume(pid, valor):
    for s in _sessoes_do_pid(pid):
        s.SimpleAudioVolume.SetMasterVolume(valor / 100.0, None)


def _sessao_mudo(pid, mudo):
    for s in _sessoes_do_pid(pid):
        s.SimpleAudioVolume.SetMute(1 if mudo else 0, None)


# ---------- modo de teste (RANNOV_SIMULAR=1 fora do Windows) ----------
_SIM = {"dispositivo": "Alto-falantes (Realtek(R) Audio)", "volume": 42, "mudo": False,
        "sessoes": {0: ["Sons do sistema", 100, False], 4242: ["Spotify", 65, False], 5151: ["Discord", 80, True]}}


_SIM_SAIDAS = {"lista": [
    {"id": "{0.0.0.00000000}.{sim-0001-realtek}", "nome": "Alto-falantes (Realtek(R) Audio)"},
    {"id": "{0.0.0.00000000}.{sim-0002-nvidia}", "nome": "Home Theater (NVIDIA High Definition Audio)"},
    {"id": "{0.0.0.00000000}.{sim-0003-intel}", "nome": "LG TV SSCR2 (Intel(R) Display Audio)"},
], "padrao": "{0.0.0.00000000}.{sim-0001-realtek}"}


def _simulado():
    return AudioUtilities is None and SIMULAR


# ---------- API usada pelo main.py ----------
def estado():
    if _simulado():
        return {"disponivel": True, "simulado": True, "dispositivo": _SIM["dispositivo"], "volume": _SIM["volume"], "mudo": _SIM["mudo"],
                "sessoes": [{"pid": p, "nome": v[0], "volume": v[1], "mudo": v[2]} for p, v in sorted(_SIM["sessoes"].items())]}
    if AudioUtilities is None:
        return {"disponivel": False, "motivo": MOTIVO, "dispositivo": None, "volume": None, "mudo": None, "sessoes": []}
    return _na_thread_de_audio(_ler)


def definir_volume(valor):
    if _simulado():
        _SIM["volume"] = valor
        return None
    return _na_thread_de_audio(_definir_volume, valor)


def definir_mudo(mudo):
    if _simulado():
        _SIM["mudo"] = mudo
        return None
    return _na_thread_de_audio(_definir_mudo, mudo)


def sessao_volume(pid, valor):
    if _simulado():
        if pid not in _SIM["sessoes"]:
            raise KeyError(pid)
        _SIM["sessoes"][pid][1] = valor
        return None
    return _na_thread_de_audio(_sessao_volume, pid, valor)


def sessao_mudo(pid, mudo):
    if _simulado():
        if pid not in _SIM["sessoes"]:
            raise KeyError(pid)
        _SIM["sessoes"][pid][2] = mudo
        return None
    return _na_thread_de_audio(_sessao_mudo, pid, mudo)


# ---------- saída de som padrão (v5) ----------
E_RENDER, ESTADO_ATIVO = 0, 0x1
ESTADOS_LISTADOS = 0x1 | 0x2 | 0x8          # ativo, desativado, desconectado (não lista "não presente")
NOME_ESTADO = {0x1: "ativo", 0x2: "desativado", 0x4: "ausente", 0x8: "desconectado"}
CACHE_SAIDAS_S = 2.5                       # v6: cache curto; o aviso do Windows invalida na hora
PAPEIS = (0, 1)                           # eConsole, eMultimedia. v13.5: comunicação (ligações) é separada: definir_comunicacao
CLSID_POLICY_CONFIG = "{870AF99C-171D-4F9E-AF0D-E63DF40C2BC9}"
IID_POLICY_CONFIG = "{F8679F50-850A-41CF-9C72-430F290290C8}"
ARQUIVO_APELIDOS = os.path.join(PASTA_CONFIG, "audio_apelidos.json")
MAX_APELIDO = 32
_trava_apelidos = threading.Lock()


def _enumerador():
    if hasattr(AudioUtilities, "GetDeviceEnumerator"):
        return AudioUtilities.GetDeviceEnumerator()
    import comtypes.client                      # pycaw muito antigo
    from pycaw.pycaw import IMMDeviceEnumerator
    return comtypes.CoCreateInstance(comtypes.GUID("{BCDE0395-E52F-467C-8E3D-C4579291692E}"),
                                     IMMDeviceEnumerator, comtypes.CLSCTX_INPROC_SERVER)


def _id_padrao(enum, papel):
    try:
        return enum.GetDefaultAudioEndpoint(E_RENDER, papel).GetId()
    except Exception:
        return None


def _ler_saidas(so_ativas=False):
    """Reenumera do zero a cada chamada (enumerador novo, na thread COM de áudio).
    v6: também lista saídas desativadas/desconectadas, para o usuário ver o home theater
    mesmo quando o Windows ainda não o ativou."""
    _registrar_avisos()
    enum = _enumerador()
    colecao = enum.EnumAudioEndpoints(E_RENDER, ESTADO_ATIVO if so_ativas else ESTADOS_LISTADOS)
    saidas = []
    for i in range(colecao.GetCount()):
        try:
            disp = colecao.Item(i)
            did = disp.GetId()
            try:
                estado = int(disp.GetState())
            except Exception:
                estado = ESTADO_ATIVO
            try:
                nome = AudioUtilities.CreateDevice(disp).FriendlyName
            except Exception:
                nome = None
            saidas.append({"id": did, "nome": (nome or "Saída de som")[:80], "estado": NOME_ESTADO.get(estado, "ativo")})
        except Exception:
            continue
    return saidas, _id_padrao(enum, 1), _id_padrao(enum, 2)


# ---------- v6: aviso do Windows quando uma saída liga/desliga (IMMNotificationClient)
_avisos = {"registrado": False, "cliente": None, "enum": None, "versao": 0, "erro": None}


def _invalidar(*_):
    _avisos["versao"] += 1
    _cache_saidas["quando"] = 0.0


def _registrar_avisos():
    """Registra (uma vez, na thread COM de áudio) um IMMNotificationClient que zera o cache
    quando o Windows avisa de dispositivo novo/removido/mudou de estado/padrão mudou.
    Se a versão do pycaw não tiver o cliente, segue só com o cache curto + polling."""
    if _avisos["registrado"]:
        return
    _avisos["registrado"] = True
    try:
        from pycaw.callbacks import MMNotificationClient
    except Exception as e:
        _avisos["erro"] = "sem pycaw.callbacks (%s)" % e.__class__.__name__
        return

    class _Cliente(MMNotificationClient):
        def on_default_device_changed(self, *a):
            _invalidar()

        def on_device_added(self, *a):
            _invalidar()

        def on_device_removed(self, *a):
            _invalidar()

        def on_device_state_changed(self, *a):
            _invalidar()

        def on_property_value_changed(self, *a):
            pass

    try:
        cliente = _Cliente()
        enum = _enumerador()
        enum.RegisterEndpointNotificationCallback(cliente)
        _avisos.update(cliente=cliente, enum=enum)      # referências vivas enquanto o servidor roda
    except Exception as e:
        _avisos["erro"] = "registro falhou (%s)" % e.__class__.__name__


def _policy_config():
    import comtypes
    from ctypes import c_int, c_void_p, c_wchar_p
    from comtypes import GUID, HRESULT, IUnknown, STDMETHOD

    class IPolicyConfig(IUnknown):
        _iid_ = GUID(IID_POLICY_CONFIG)
        _methods_ = [   # a ordem do vtable importa; só SetDefaultEndpoint é chamado
            STDMETHOD(HRESULT, "GetMixFormat", [c_wchar_p, c_void_p]),
            STDMETHOD(HRESULT, "GetDeviceFormat", [c_wchar_p, c_int, c_void_p]),
            STDMETHOD(HRESULT, "ResetDeviceFormat", [c_wchar_p]),
            STDMETHOD(HRESULT, "SetDeviceFormat", [c_wchar_p, c_void_p, c_void_p]),
            STDMETHOD(HRESULT, "GetProcessingPeriod", [c_wchar_p, c_int, c_void_p, c_void_p]),
            STDMETHOD(HRESULT, "SetProcessingPeriod", [c_wchar_p, c_void_p]),
            STDMETHOD(HRESULT, "GetShareMode", [c_wchar_p, c_void_p]),
            STDMETHOD(HRESULT, "SetShareMode", [c_wchar_p, c_void_p]),
            STDMETHOD(HRESULT, "GetPropertyValue", [c_wchar_p, c_void_p, c_void_p]),
            STDMETHOD(HRESULT, "SetPropertyValue", [c_wchar_p, c_void_p, c_void_p]),
            STDMETHOD(HRESULT, "SetDefaultEndpoint", [c_wchar_p, c_int]),
            STDMETHOD(HRESULT, "SetEndpointVisibility", [c_wchar_p, c_int]),
        ]

    return comtypes.CoCreateInstance(GUID(CLSID_POLICY_CONFIG), IPolicyConfig, comtypes.CLSCTX_ALL)


def _via_pycaw(did):
    """AudioUtilities.SetDefaultDevice (pycaw recente). Devolve True se usou."""
    funcao = getattr(AudioUtilities, "SetDefaultDevice", None)
    if funcao is None:
        return False
    try:
        params = inspect.signature(funcao).parameters
    except (TypeError, ValueError):
        params = {}
    if "roles" not in params:
        return False                            # pycaw antigo trocaria também as ligações: usa o IPolicyConfig
    if "roles" in params:
        try:
            from pycaw.constants import ERole
            funcao(did, roles=[ERole.eConsole, ERole.eMultimedia])
        except ImportError:
            funcao(did)
    else:
        funcao(did)
    return True


def _definir_saida(did):
    saidas, _, _ = _ler_saidas(so_ativas=True)
    alvo = next((x for x in saidas if x["id"] == did), None)
    if alvo is None:
        raise KeyError(did)
    usado = None
    try:
        if _via_pycaw(did):
            usado = "pycaw"
    except Exception:
        usado = None
    enum = _enumerador()
    if usado is None or any(_id_padrao(enum, p) != did for p in PAPEIS):
        pc = _policy_config()
        for papel in PAPEIS:
            pc.SetDefaultEndpoint(did, papel)
        usado = "IPolicyConfig"
    if _id_padrao(enum, 1) != did:
        raise AudioIndisponivel("O Windows não aceitou trocar a saída padrão")
    return alvo["nome"], usado


def _ler_apelidos():
    try:
        with open(ARQUIVO_APELIDOS, encoding="utf-8") as f:
            dados = json.load(f)
    except (OSError, ValueError):
        return {}
    ap = dados.get("apelidos") if isinstance(dados, dict) else None
    if not isinstance(ap, dict):
        return {}
    return {k: v[:MAX_APELIDO] for k, v in ap.items() if isinstance(k, str) and isinstance(v, str) and v.strip()}


def _gravar_apelidos(ap):
    os.makedirs(PASTA_CONFIG, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=PASTA_CONFIG, prefix="audio-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump({"apelidos": ap}, f, ensure_ascii=False, indent=2)
        os.replace(tmp, ARQUIVO_APELIDOS)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def validar_apelido(texto):
    if texto is None:
        return ""
    if not isinstance(texto, str):
        return None
    texto = " ".join(texto.split())
    if len(texto) > MAX_APELIDO or any(ord(c) < 32 for c in texto) or any(c in texto for c in "<>"):
        return None
    return texto


_cache_saidas = {"quando": 0.0, "dados": None}


def _sim_lista():
    """Em teste: RANNOV_SIM_SAIDAS_ARQUIVO (JSON com uma lista extra) simula ligar um aparelho."""
    lista = [dict(x) for x in _SIM_SAIDAS["lista"]]
    caminho = os.environ.get("RANNOV_SIM_SAIDAS_ARQUIVO")
    if caminho:
        try:
            with open(caminho, encoding="utf-8") as f:
                extra = json.load(f)
            lista += [{"id": str(x["id"])[:300], "nome": str(x["nome"])[:80], "estado": str(x.get("estado", "ativo"))}
                      for x in extra if isinstance(x, dict) and "id" in x and "nome" in x]
        except (OSError, ValueError, TypeError):
            pass
    for x in lista:
        x.setdefault("estado", "ativo")
    return lista


def _bruto_saidas(forcar=False):
    if _simulado():
        lista = _sim_lista()
        ativas = [x for x in lista if x["estado"] == "ativo"]
        if ativas and not any(x["id"] == _SIM_SAIDAS["padrao"] for x in ativas):
            # como o Windows: o aparelho padrão sumiu -> volta para a primeira saída ativa
            _SIM_SAIDAS["padrao"] = ativas[0]["id"]
            _SIM["dispositivo"] = ativas[0]["nome"]
        return lista, _SIM_SAIDAS["padrao"], _SIM_SAIDAS["padrao"]
    if AudioUtilities is None:
        raise AudioIndisponivel(MOTIVO)
    agora = time.time()
    if not forcar and _cache_saidas["dados"] is not None and agora - _cache_saidas["quando"] < CACHE_SAIDAS_S:
        lista, p, c = _cache_saidas["dados"]
        return [dict(x) for x in lista], p, c
    dados = _na_thread_de_audio(_ler_saidas)
    _cache_saidas.update(quando=time.time(), dados=dados)
    return [dict(x) for x in dados[0]], dados[1], dados[2]


def saidas(forcar=False):
    if not _simulado() and AudioUtilities is None:
        return {"disponivel": False, "motivo": MOTIVO, "saidas": [], "padrao": None}
    lista, padrao, comunicacao = _bruto_saidas(forcar)
    ap = _ler_apelidos()
    for x in lista:
        x["apelido"] = ap.get(x["id"])
        x["padrao"] = x["id"] == padrao
        x["padrao_comunicacao"] = x["id"] == comunicacao
    lista.sort(key=lambda x: x.get("estado") != "ativo")       # ativas primeiro (ordem do Windows)
    return {"disponivel": True, "simulado": _simulado(), "saidas": lista, "padrao": padrao,
            "lido_em": time.time(), "avisos_windows": bool(_avisos["cliente"]) if not _simulado() else None}


def definir_saida(did):
    """Troca a saída padrão. KeyError se o id não está entre as saídas ativas."""
    if not isinstance(did, str) or not did or len(did) > 300:
        raise KeyError(did)
    if _simulado():
        alvo = next((x for x in _sim_lista() if x["id"] == did and x["estado"] == "ativo"), None)
        if alvo is None:
            raise KeyError(did)
        _SIM_SAIDAS["padrao"] = did
        _SIM["dispositivo"] = alvo["nome"]
        return alvo["nome"], "simulado"
    _cache_saidas["quando"] = 0.0
    return _na_thread_de_audio(_definir_saida, did)


def definir_apelido(did, apelido):
    lista, _, _ = _bruto_saidas()
    try:
        lista = lista + [dict(x) for x in _bruto_entradas()[0]]     # v13.5: microfones também ganham apelido
    except Exception:
        pass
    if not any(x["id"] == did for x in lista):
        raise KeyError(did)
    with _trava_apelidos:
        ap = _ler_apelidos()
        if apelido:
            ap[did] = apelido
        else:
            ap.pop(did, None)
        _gravar_apelidos(ap)
    return next(x["nome"] for x in lista if x["id"] == did)


# ---------- v13.5: microfone (entrada de som) ----------
# Mesmo caminho da saída: lista os aparelhos de CAPTURA (eCapture) e troca o padrão do Windows pelo
# IPolicyConfig nos três papéis. A Íris escuta o microfone padrão (config voz "microfone" vazio), então
# ao trocar aqui ela passa a ouvir o novo (voz.trocar_microfone reabre a escuta).
E_CAPTURE = 1
_SIM_ENTRADAS = {"lista": [
    {"id": "{0.0.1.00000000}.{sim-mic-0001}", "nome": "Microfone (Realtek(R) Audio)", "estado": "ativo"},
    {"id": "{0.0.1.00000000}.{sim-mic-0002}", "nome": "Microfone (Headset USB)", "estado": "ativo"},
], "padrao": "{0.0.1.00000000}.{sim-mic-0001}"}
_cache_entradas = {"quando": 0.0, "dados": None}


def _id_padrao_fluxo(enum, fluxo, papel):
    try:
        return enum.GetDefaultAudioEndpoint(fluxo, papel).GetId()
    except Exception:
        return None


def _ler_entradas(so_ativas=False):
    enum = _enumerador()
    colecao = enum.EnumAudioEndpoints(E_CAPTURE, ESTADO_ATIVO if so_ativas else ESTADOS_LISTADOS)
    lista = []
    for i in range(colecao.GetCount()):
        try:
            disp = colecao.Item(i)
            did = disp.GetId()
            try:
                est = int(disp.GetState())
            except Exception:
                est = ESTADO_ATIVO
            try:
                nome = AudioUtilities.CreateDevice(disp).FriendlyName
            except Exception:
                nome = None
            lista.append({"id": did, "nome": (nome or "Microfone")[:80], "estado": NOME_ESTADO.get(est, "ativo")})
        except Exception:
            continue
    return lista, _id_padrao_fluxo(enum, E_CAPTURE, 0)


def _bruto_entradas(forcar=False):
    if _simulado():
        return [dict(x) for x in _SIM_ENTRADAS["lista"]], _SIM_ENTRADAS["padrao"]
    if AudioUtilities is None:
        raise AudioIndisponivel(MOTIVO)
    if not forcar and _cache_entradas["dados"] is not None and time.time() - _cache_entradas["quando"] < CACHE_SAIDAS_S \
            and _cache_entradas.get("versao") == _avisos["versao"]:
        lista, p = _cache_entradas["dados"]
        return [dict(x) for x in lista], p
    dados = _na_thread_de_audio(_ler_entradas)
    _cache_entradas.update(quando=time.time(), dados=dados, versao=_avisos["versao"])
    return [dict(x) for x in dados[0]], dados[1]


def entradas(forcar=False):
    """Microfones do PC, com apelido e qual é o padrão (o que a Íris e os apps escutam)."""
    if not _simulado() and AudioUtilities is None:
        return {"disponivel": False, "motivo": MOTIVO, "entradas": [], "padrao": None}
    lista, padrao = _bruto_entradas(forcar)
    comunicacao = padrao if _simulado() else _na_thread_de_audio(lambda: _id_padrao_fluxo(_enumerador(), E_CAPTURE, 2))
    ap = _ler_apelidos()
    for x in lista:
        x["apelido"] = ap.get(x["id"])
        x["padrao"] = x["id"] == padrao
        x["padrao_comunicacao"] = x["id"] == comunicacao
    lista.sort(key=lambda x: x.get("estado") != "ativo")
    return {"disponivel": True, "simulado": _simulado(), "entradas": lista, "padrao": padrao, "lido_em": time.time()}


def _definir_entrada(did):
    lista, _ = _ler_entradas(so_ativas=True)
    alvo = next((x for x in lista if x["id"] == did), None)
    if alvo is None:
        raise KeyError(did)
    pc = _policy_config()
    for papel in PAPEIS:
        pc.SetDefaultEndpoint(did, papel)
    if _id_padrao_fluxo(_enumerador(), E_CAPTURE, 0) != did:
        raise AudioIndisponivel("O Windows não aceitou trocar o microfone padrão")
    return alvo["nome"]


def definir_entrada(did):
    """Troca o microfone padrão do Windows (os três papéis). KeyError se o id não é um microfone ativo."""
    if not isinstance(did, str) or not did or len(did) > 300:
        raise KeyError(did)
    if _simulado():
        alvo = next((x for x in _SIM_ENTRADAS["lista"] if x["id"] == did and x["estado"] == "ativo"), None)
        if alvo is None:
            raise KeyError(did)
        _SIM_ENTRADAS["padrao"] = did
        return alvo["nome"]
    _cache_entradas["quando"] = 0.0
    nome = _na_thread_de_audio(_definir_entrada, did)
    _mic_padrao["id"] = did            # troca feita pelo painel: a rota já reabre a escuta (o vigia não repete)
    return nome


# ---------- v13.5: LIGAÇÕES (papel "comunicação" do Windows) ----------
# WhatsApp, Discord, Teams, Zoom… nas chamadas usam o aparelho de COMUNICAÇÃO, separado do de música/vídeo.
# Assim dá para: vídeos no ME6S/monitor e ligação no fone, sem regra por programa.
def _definir_comunicacao(fluxo, did):
    lista = _ler_saidas(so_ativas=True)[0] if fluxo == 0 else _ler_entradas(so_ativas=True)[0]
    alvo = next((x for x in lista if x["id"] == did), None)
    if alvo is None:
        raise KeyError(did)
    _policy_config().SetDefaultEndpoint(did, 2)
    if _id_padrao_fluxo(_enumerador(), fluxo, 2) != did:
        raise AudioIndisponivel("O Windows não aceitou trocar o aparelho das ligações")
    return alvo["nome"]


def definir_comunicacao(tipo, did):
    """tipo "saida" ou "microfone". Só o papel de comunicação: o resto do PC não muda."""
    if tipo not in ("saida", "microfone") or not isinstance(did, str) or not did or len(did) > 300:
        raise KeyError(did)
    if _simulado():
        return "simulado"
    _cache_saidas["quando"] = 0.0
    _cache_entradas["quando"] = 0.0
    return _na_thread_de_audio(_definir_comunicacao, 0 if tipo == "saida" else 1, did)


# ---------- v13.5: saída de som POR APLICATIVO ----------
# O Windows 10 21H2+/11 guarda, por programa, "toque neste aparelho" (Configurações > Som > Mixer de volume).
# Não há API documentada: usamos a mesma interface interna que o próprio Windows e o EarTrumpet usam
# (IAudioPolicyConfigFactory, classe WinRT "Windows.Media.Internal.AudioPolicyConfig"; docs/05).
# Ela só aceita um processo que JÁ tem sessão de áudio; por isso guardamos regras por nome do .exe
# (config/audio_por_app.json) e um vigia aplica a regra assim que o programa começa a tocar.
ARQUIVO_POR_APP = os.path.join(PASTA_CONFIG, "audio_por_app.json")
_MMDEV = r"\\?\SWD#MMDEVAPI#"
_INTERFACE = {0: "#{e6327cad-dcec-4949-ae8a-991e976a79d2}", 1: "#{2eef81be-33fa-4800-9670-1cd474972c3f}"}
IID_FABRICA_21H2 = "{ab3d4648-e242-459f-b02f-541c70306324}"
_fab = {"ptr": None, "set": None, "get": None, "cb": None, "erro": None}
_trava_regras = threading.Lock()
_SIM_POR_APP = {}            # testes: pid -> id da saída


def _empacotar(did, fluxo=0):
    return _MMDEV + did + _INTERFACE[fluxo]


def _desempacotar(texto):
    if not texto:
        return None
    if texto.startswith(_MMDEV):
        texto = texto[len(_MMDEV):]
    for suf in _INTERFACE.values():
        if texto.endswith(suf):
            texto = texto[:-len(suf)]
    return texto or None


def _fabrica():
    if _fab["ptr"] is not None:
        return _fab
    if _fab["erro"]:
        raise AudioIndisponivel(_fab["erro"])
    import ctypes
    from ctypes import POINTER, WINFUNCTYPE, byref, c_int, c_uint, c_void_p, wintypes
    cb = ctypes.WinDLL("combase")
    cb.WindowsCreateString.argtypes = [wintypes.LPCWSTR, c_uint, POINTER(c_void_p)]
    cb.WindowsDeleteString.argtypes = [c_void_p]
    cb.WindowsGetStringRawBuffer.argtypes = [c_void_p, POINTER(c_uint)]
    cb.WindowsGetStringRawBuffer.restype = c_void_p
    cb.RoGetActivationFactory.argtypes = [c_void_p, c_void_p, POINTER(c_void_p)]
    nome = "Windows.Media.Internal.AudioPolicyConfig"
    h = c_void_p()
    cb.WindowsCreateString(nome, len(nome), byref(h))
    iid = comtypes.GUID(IID_FABRICA_21H2)
    p = c_void_p()
    try:
        hr = cb.RoGetActivationFactory(h, byref(iid), byref(p))
    finally:
        cb.WindowsDeleteString(h)
    if hr != 0 or not p.value:
        _fab["erro"] = "Este Windows não deixa escolher a saída por aplicativo (código 0x%08x)" % (hr & 0xFFFFFFFF)
        raise AudioIndisponivel(_fab["erro"])
    vt = ctypes.cast(ctypes.cast(p, POINTER(c_void_p))[0], POINTER(c_void_p))
    # vtable: IUnknown(3) + IInspectable(3) + 19 métodos não usados; Set = 25, Get = 26 (igual ao EarTrumpet)
    _fab.update(ptr=p, cb=cb,
                set=WINFUNCTYPE(c_int, c_void_p, c_uint, c_int, c_int, c_void_p)(vt[25]),
                get=WINFUNCTYPE(c_int, c_void_p, c_uint, c_int, c_int, POINTER(c_void_p))(vt[26]))
    return _fab


def _app_ler(pid, fluxo=0):
    import ctypes
    from ctypes import byref, c_uint, c_void_p
    f = _fabrica()
    out = c_void_p()
    hr = f["get"](f["ptr"], int(pid), fluxo, 1, byref(out))
    if hr != 0 or not out.value:
        return None
    try:
        n = c_uint()
        texto = ctypes.wstring_at(f["cb"].WindowsGetStringRawBuffer(out, byref(n)), n.value)
    finally:
        f["cb"].WindowsDeleteString(out)
    return _desempacotar(texto)


def _app_definir(pid, did, fluxo=0):
    """did None = volta a seguir o padrão do Windows."""
    from ctypes import byref, c_void_p
    f = _fabrica()
    h = None
    if did:
        texto = _empacotar(did, fluxo)
        h = c_void_p()
        f["cb"].WindowsCreateString(texto, len(texto), byref(h))
    try:
        for papel in (1, 0, 2):                       # multimídia, console e COMUNICAÇÃO (ligações: WhatsApp, Discord…)
            hr = f["set"](f["ptr"], int(pid), fluxo, papel, h)
            if hr != 0:
                raise AudioIndisponivel("O Windows recusou (código 0x%08x)" % (hr & 0xFFFFFFFF))
    finally:
        if h is not None:
            f["cb"].WindowsDeleteString(h)


def _exe_sessao(s):
    try:
        return s.Process.name().lower() if s.Process is not None else None
    except Exception:
        return None


def validar_exe(exe):
    if not isinstance(exe, str):
        return None
    exe = exe.strip().lower()
    if not exe.endswith(".exe"):
        exe += ".exe"
    if not 5 <= len(exe) <= 80 or any(c in exe for c in '\\/:*?"<>|') or any(ord(c) < 32 for c in exe):
        return None
    return exe


_CHAVE_REGRAS = {0: "regras", 1: "regras_entrada"}      # v13.5: saída (fone/home theater) e microfone por programa


def _ler_arquivo_regras():
    try:
        with open(ARQUIVO_POR_APP, encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError):
        return {}
    return d if isinstance(d, dict) else {}


def regras_por_app(fluxo=0):
    d = _ler_arquivo_regras()
    r = d.get(_CHAVE_REGRAS[fluxo])
    if not isinstance(r, dict):
        return {}
    return {k: v for k, v in r.items() if validar_exe(k) == k and isinstance(v, str) and 0 < len(v) <= 300}


def _gravar_regras(r, fluxo=0):
    d = _ler_arquivo_regras()
    d[_CHAVE_REGRAS[fluxo]] = r
    d = {k: d.get(k) or {} for k in _CHAVE_REGRAS.values()}
    os.makedirs(PASTA_CONFIG, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=PASTA_CONFIG, prefix="audio-app-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False, indent=2)
        os.replace(tmp, ARQUIVO_POR_APP)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _aplicar_em_sessoes(exe, did, fluxo=0):
    """Na thread COM: aplica a todas as sessões abertas desse .exe. Devolve quantos processos mudaram."""
    n = 0
    vistos = set()
    for s in AudioUtilities.GetAllSessions():
        pid = int(s.ProcessId)
        if pid == 0 or pid in vistos or _exe_sessao(s) != exe:
            continue
        vistos.add(pid)
        _app_definir(pid, did, fluxo)
        if fluxo == 0:
            if did:
                _vigia["aplicadas"][pid] = did
            else:
                _vigia["aplicadas"].pop(pid, None)
        n += 1
    return n


def definir_saida_app(exe, did, fluxo=0):
    """Guarda a regra "este programa toca naquele aparelho" e aplica já nos processos que estão tocando.
    did None/"" remove a regra (o programa volta a seguir a saída padrão). Devolve (nome do aparelho|None, n)."""
    exe = validar_exe(exe)
    if exe is None:
        raise ValueError("nome de programa inválido")
    nome = None
    if did:
        lista = _bruto_saidas()[0] if fluxo == 0 else _bruto_entradas()[0]
        alvo = next((x for x in lista if x["id"] == did and x.get("estado", "ativo") == "ativo"), None)
        if alvo is None:
            raise KeyError(did)
        nome = _ler_apelidos().get(did) or alvo["nome"]
    with _trava_regras:
        r = regras_por_app(fluxo)
        if did:
            r[exe] = did
        else:
            r.pop(exe, None)
        _gravar_regras(r, fluxo)
    if _simulado():
        n = 0
        for pid, v in _SIM["sessoes"].items():
            if pid and (v[0].lower() + ".exe") == exe:
                if did:
                    _SIM_POR_APP[(pid, fluxo)] = did
                else:
                    _SIM_POR_APP.pop((pid, fluxo), None)
                n += 1
        return nome, n
    return nome, _na_thread_de_audio(_aplicar_em_sessoes, exe, did or None, fluxo)


def saida_das_sessoes(fluxo=0):
    """{pid: id do aparelho escolhido para o processo ou None (segue o padrão)} + {pid: exe}.
    fluxo 0 = saída de som, 1 = microfone."""
    if _simulado():
        return {p: _SIM_POR_APP.get((p, fluxo)) for p in _SIM["sessoes"] if p}, {p: v[0].lower() + ".exe" for p, v in _SIM["sessoes"].items() if p}
    return _na_thread_de_audio(_ler_saida_das_sessoes, fluxo)


def _ler_saida_das_sessoes(fluxo=0):
    saida, exes = {}, {}
    for s in AudioUtilities.GetAllSessions():
        pid = int(s.ProcessId)
        if pid == 0 or pid in exes:
            continue
        exes[pid] = _exe_sessao(s)
        try:
            saida[pid] = _app_ler(pid, fluxo)
        except Exception:
            saida[pid] = None
    return saida, exes


# vigia: quando um programa com regra começa a tocar (processo novo), aplica a regra
VIGIA_S = 2.0
_vigia = {"thread": None, "aplicadas": {}, "falhas": {}, "ultimo": 0.0, "erro": None}
# v13.5: o Windows trocou o microfone padrão sozinho (plugou/desplugou headset)? quem se inscreve aqui
# (a escuta da Íris) é avisado para reabrir no microfone novo.
_mic_padrao = {"id": None}
ao_trocar_microfone = []


def _ler_mic_padrao():
    return _id_padrao_fluxo(_enumerador(), E_CAPTURE, 0)


def versao_aparelhos():
    """Sobe a cada aviso do Windows (aparelho ligado/desligado/padrão mudou). O painel compara a cada ~1 s."""
    return _avisos["versao"]


def _vigia_passo():
    """v13.5 (refeito): só a SAÍDA tem exceção por programa (microfone é sempre o padrão do PC).
    Regra com aparelho conectado -> o programa toca nele. Aparelho desligado/sumiu -> o programa volta
    para o padrão do PC (nunca fica mudo apontando para o nada) e a regra espera o aparelho voltar."""
    regras = regras_por_app(0)
    if not regras and not _vigia["aplicadas"]:
        return 0
    enum = _enumerador()
    col = enum.EnumAudioEndpoints(E_RENDER, ESTADO_ATIVO)
    ativos = {col.Item(i).GetId() for i in range(col.GetCount())}
    n = 0
    vivos = set()
    for s in AudioUtilities.GetAllSessions():
        pid = int(s.ProcessId)
        exe = _exe_sessao(s) if pid else None
        if not exe:
            continue
        vivos.add(pid)
        did = regras.get(exe)
        quer = did if did in ativos else None
        if pid not in _vigia["aplicadas"] and quer is None:
            continue                               # programa sem regra que nunca mexemos: não toca nele
        if _vigia["aplicadas"].get(pid, "?") == quer:
            continue
        try:
            if _app_ler(pid, 0) != quer:
                _app_definir(pid, quer, 0)
                n += 1
            if quer is None:
                _vigia["aplicadas"].pop(pid, None)
            else:
                _vigia["aplicadas"][pid] = quer
            _vigia["falhas"].pop(pid, None)
        except Exception as e:
            _vigia["falhas"][pid] = str(e)[:120]
    for pid in list(_vigia["aplicadas"]):
        if pid not in vivos:
            _vigia["aplicadas"].pop(pid, None)
    return n


def _conferir_microfone(registrar):
    atual = _na_thread_de_audio(_ler_mic_padrao)
    antes = _mic_padrao["id"]
    _mic_padrao["id"] = atual
    if atual is None or atual == antes:       # sem microfone nenhum: espera aparecer um
        return                                 # (antes None + atual novo = plugou depois de ficar sem nenhum: reabre)
    _cache_entradas["quando"] = 0.0
    nome = next((x["nome"] for x in _bruto_entradas(True)[0] if x["id"] == atual), atual)
    registrar("microfone_audio", "Windows", "o Windows trocou o microfone padrão para %s; a Íris vai junto" % nome)
    for f in list(ao_trocar_microfone):
        threading.Thread(target=f, daemon=True, name="rannov-troca-mic").start()


# ---------- v13.5: mapa "quem está conectado no quê" e histórico de trocas ----------
_foto = {"dados": None, "versao": -1, "quando": 0.0}
_trocas = []                       # [{"quando": t, "texto": "..."}] mais novo no fim, até 40
_TIPO = {0: "saída", 1: "microfone"}


def _foto_aparelhos():
    """Na thread COM: todos os aparelhos presentes (ativos, desligados, desconectados) + os que têm apelido
    ou regra mas sumiram (ex.: home theater desligado da tomada), com o padrão de cada tipo."""
    enum = _enumerador()
    foto = {}
    for fluxo in (0, 1):
        padrao = _id_padrao_fluxo(enum, fluxo, 0)
        col = enum.EnumAudioEndpoints(fluxo, ESTADOS_LISTADOS)
        for i in range(col.GetCount()):
            try:
                d = col.Item(i)
                did = d.GetId()
                try:
                    est = NOME_ESTADO.get(int(d.GetState()), "ativo")
                except Exception:
                    est = "ativo"
                try:
                    nome = AudioUtilities.CreateDevice(d).FriendlyName
                except Exception:
                    nome = None
                foto[did] = {"fluxo": fluxo, "estado": est, "nome": (nome or _TIPO[fluxo])[:80], "padrao": did == padrao}
            except Exception:
                continue
    conhecidos = set(_ler_apelidos()) | set(regras_por_app(0).values()) | set(regras_por_app(1).values())
    for did in conhecidos - set(foto):
        fluxo = 1 if did.startswith("{0.0.1.") else 0
        nome = None
        try:
            nome = AudioUtilities.CreateDevice(enum.GetDevice(did)).FriendlyName
        except Exception:
            pass
        foto[did] = {"fluxo": fluxo, "estado": "ausente", "nome": (nome or "aparelho não encontrado")[:80], "padrao": False}
    return foto


def _nome_ap(did, info, ap):
    return ap.get(did) or info["nome"]


def _comparar_fotos(antes, depois):
    ap = _ler_apelidos()
    saida = []
    for did, d in depois.items():
        a = antes.get(did)
        n = "%s (%s)" % (_nome_ap(did, d, ap), _TIPO[d["fluxo"]])
        if d["estado"] == "ativo" and (a is None or a["estado"] != "ativo"):
            saida.append("🔌 Conectado: " + n)
        elif a is not None and a["estado"] == "ativo" and d["estado"] != "ativo":
            saida.append("✕ Desconectado: " + n)
        if d["padrao"] and (a is None or not a["padrao"]):
            saida.append("★ Agora é o padrão: " + n)
    for did, a in antes.items():
        if did not in depois and a["estado"] == "ativo":
            saida.append("✕ Sumiu: %s (%s)" % (_nome_ap(did, a, ap), _TIPO[a["fluxo"]]))
    return saida


def _atualizar_foto(forcar=False):
    v = _avisos["versao"]
    if not forcar and _foto["dados"] is not None and _foto["versao"] == v and time.time() - _foto["quando"] < 15:
        return _foto["dados"]
    nova = _na_thread_de_audio(_foto_aparelhos)
    if _foto["dados"] is not None:
        for texto in _comparar_fotos(_foto["dados"], nova):
            _trocas.append({"quando": time.time(), "texto": texto})
        del _trocas[:-40]
    _foto.update(dados=nova, versao=v, quando=time.time())
    return nova


def mapa(iris=None):
    """Tabela para o painel: cada aparelho (saídas e microfones), a situação dele e quem usa.
    iris = {"nome": ..., "segue_padrao": bool} para mostrar a Íris no microfone que ela escuta."""
    if _simulado() or AudioUtilities is None:
        return {"disponivel": False, "motivo": MOTIVO or "simulado", "aparelhos": [], "trocas": []}
    foto = _atualizar_foto()
    ap = _ler_apelidos()
    regras = {0: regras_por_app(0), 1: regras_por_app(1)}
    usos = {did: [] for did in foto}
    padrao = {f: next((d for d, x in foto.items() if x["fluxo"] == f and x["padrao"]), None) for f in (0, 1)}
    vistos = {0: set(), 1: set()}
    for fluxo in (0, 1):
        for exe, did in regras[fluxo].items():
            if did in usos:
                usos[did].append({"programa": exe[:-4], "como": "regra"})
                vistos[fluxo].add(exe)
        try:
            atual, exes = saida_das_sessoes(fluxo)
        except Exception:
            atual, exes = {}, {}
        for pid, exe in exes.items():
            if not exe or exe in vistos[fluxo]:
                continue
            vistos[fluxo].add(exe)
            did = atual.get(pid) or padrao[fluxo]
            if fluxo == 1 and not atual.get(pid):
                continue                       # quase todo programa tem sessão de saída; microfone só por regra
            if did in usos:
                usos[did].append({"programa": exe[:-4], "como": "escolhido" if atual.get(pid) else "padrão"})
    if iris and padrao[1] in usos and iris.get("segue_padrao", True):
        usos[padrao[1]].insert(0, {"programa": "Íris (escuta)", "como": "padrão"})
    ordem = {"ativo": 0, "desconectado": 1, "desativado": 2, "ausente": 3}
    lista = [{"id": did, "tipo": _TIPO[x["fluxo"]], "nome": x["nome"], "apelido": ap.get(did), "estado": x["estado"],
              "padrao": x["padrao"], "usos": usos.get(did, [])} for did, x in foto.items()]
    lista.sort(key=lambda x: (x["tipo"] != "microfone", ordem.get(x["estado"], 9), not x["padrao"], (x["apelido"] or x["nome"]).lower()))
    return {"disponivel": True, "aparelhos": lista, "trocas": list(reversed(_trocas[-15:])), "lido_em": time.time()}


def _vigia_laco():
    from server.registro import registrar
    while True:
        time.sleep(VIGIA_S)
        try:
            antes = len(_trocas)
            _atualizar_foto()
            for t in _trocas[antes:]:
                registrar("aparelho_audio", "Windows", t["texto"])
        except Exception as e:
            _vigia["erro"] = "foto: %s: %s" % (e.__class__.__name__, str(e)[:120])
        try:
            _conferir_microfone(registrar)
        except Exception as e:
            _vigia["erro"] = "microfone: %s: %s" % (e.__class__.__name__, str(e)[:120])
        try:
            n = _na_thread_de_audio(_vigia_passo)
            _vigia["ultimo"] = time.time()
            if n:
                registrar("audio_por_app", "vigia", "regra aplicada em %d processo(s) que começou a tocar" % n)
        except Exception as e:
            _vigia["erro"] = "%s: %s" % (e.__class__.__name__, str(e)[:120])


def iniciar_vigia():
    if _simulado() or AudioUtilities is None or _vigia["thread"] is not None:
        return
    try:
        _na_thread_de_audio(_registrar_avisos)          # avisos do Windows desde a subida (não só ao abrir a aba)
        _mic_padrao["id"] = _na_thread_de_audio(_ler_mic_padrao) or ""   # "" = subiu sem microfone
    except Exception:
        pass
    _vigia["thread"] = threading.Thread(target=_vigia_laco, daemon=True, name="rannov-audio-por-app")
    _vigia["thread"].start()


# ---------- teclas de mídia ----------
TECLAS_MIDIA = {"play_pause": 0xB3, "proxima": 0xB0, "anterior": 0xB1, "parar": 0xB2}


def tecla_midia(acao):
    vk = TECLAS_MIDIA[acao]
    if SIMULAR:
        return "simulado"
    if not E_WINDOWS:
        raise AudioIndisponivel("Teclas de mídia disponíveis apenas no Windows")
    import ctypes
    user32 = ctypes.windll.user32
    user32.keybd_event(vk, 0, 0x0001, 0)            # KEYEVENTF_EXTENDEDKEY
    time.sleep(0.02)
    user32.keybd_event(vk, 0, 0x0001 | 0x0002, 0)   # + KEYEVENTF_KEYUP
    return "ok"
