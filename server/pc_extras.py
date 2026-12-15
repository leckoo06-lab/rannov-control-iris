"""Extras do PC para a Íris — RANNOV CONTROL v12.

  * abrir site / app: SÓ o que está na lista permitida (config/abrir.json). Nada vindo da IA vira comando:
    a IA só escolhe um NOME da lista. Sites: só http/https. Apps: definidos no arquivo, no próprio PC.
  * área de transferência: lê o texto copiado (só quando o usuário pede); recusa se parecer senha/chave.
  * tempo ocioso do PC (teclado/mouse) e nível do som que está tocando (filme/música) — usados pelo
    cuidador e pela trava da frase de ativação. Fora do Windows: None (indisponível).
"""
import os
import re
import threading
import time
import unicodedata

from server.configuracao import _ler_json, _gravar_json
from server.plataforma import PASTA_CONFIG, E_WINDOWS, SIMULAR, SEM_JANELA, DESANEXADO
from server.registro import registrar

ARQUIVO = os.path.join(PASTA_CONFIG, "abrir.json")
PADRAO = {
    "sites": {"youtube": "https://www.youtube.com", "google": "https://www.google.com", "gmail": "https://mail.google.com",
              "whatsapp": "https://web.whatsapp.com", "github": "https://github.com", "claude": "https://claude.ai",
              "spotify": "https://open.spotify.com", "netflix": "https://www.netflix.com", "maps": "https://www.google.com/maps",
              "instagram": "https://www.instagram.com", "supabase": "https://supabase.com/dashboard"},
    "apps": {"calculadora": "calc.exe", "bloco de notas": "notepad.exe", "explorador": "explorer.exe", "paint": "mspaint.exe"},
}
# v12.1: busca dentro de um site da lista. O modelo de endereço é FIXO (aqui ou em config/abrir.json "buscas"),
# tem que ser https, ter {q} uma vez e ser do MESMO domínio do site da lista. A IA só manda o texto da busca.
BUSCAS_PADRAO = {"youtube": "https://www.youtube.com/results?search_query={q}",
                 "google": "https://www.google.com/search?q={q}"}
MAX_BUSCA = 150
_RE_URL = re.compile(r"^https?://[A-Za-z0-9.\-]+(:\d{2,5})?(/[^\s]*)?$")
_RE_SEGREDO = re.compile(r"(sk-[A-Za-z0-9_\-]{10,}|-----BEGIN|\bAKIA[0-9A-Z]{12,}|\bghp_[A-Za-z0-9]{20,}|xox[bap]-|\b\d{4}[ .-]?\d{4}[ .-]?\d{4}[ .-]?\d{4}\b|senha|password)", re.I)
_trava = threading.Lock()
SIM_ABERTOS = []           # testes: o que teria sido aberto


def _norm(t):
    t = "".join(c for c in unicodedata.normalize("NFD", str(t or "").lower()) if unicodedata.category(c) != "Mn")
    return " ".join(re.sub(r"[^a-z0-9 ]+", " ", t).split())


def _host(url):
    m = re.match(r"^https?://([A-Za-z0-9.\-]+)", url or "")
    h = m.group(1).lower() if m else ""
    return h[4:] if h.startswith("www.") else h


def _buscas_validas(sites, extra):
    """Modelos de busca válidos só para sites que ESTÃO na lista e do mesmo domínio."""
    saida = {}
    for fonte in (BUSCAS_PADRAO, extra or {}):
        for k, modelo in fonte.items():
            n = _norm(k)[:30]
            if n not in sites or not isinstance(modelo, str) or modelo.count("{q}") != 1:
                continue
            if not modelo.startswith("https://") or not _RE_URL.match(modelo.replace("{q}", "x")):
                continue
            if _host(modelo) != _host(sites[n]):
                continue
            saida[n] = modelo
    return saida


def lista():
    d = _ler_json(ARQUIVO)
    if d is None:
        sites = dict(PADRAO["sites"])
        return {"sites": sites, "apps": dict(PADRAO["apps"]), "buscas": _buscas_validas(sites, None)}
    sites = {_norm(k)[:30]: v for k, v in (d.get("sites") or {}).items() if isinstance(v, str) and _RE_URL.match(v) and _norm(k)}
    apps = {_norm(k)[:30]: v for k, v in (d.get("apps") or {}).items() if isinstance(v, str) and 0 < len(v) < 260 and "\x00" not in v and _norm(k)}
    extra = d.get("buscas") if isinstance(d.get("buscas"), dict) else None
    return {"sites": sites, "apps": apps, "buscas": _buscas_validas(sites, extra)}


def montar_busca(modelo, busca):
    """Endereço final da busca: o texto vira parâmetro codificado (nunca muda o domínio nem o caminho)."""
    from urllib.parse import quote_plus
    t = " ".join("".join(c for c in str(busca) if c.isprintable()).split())[:MAX_BUSCA]
    if not t:
        raise ValueError("busca vazia")
    return modelo.replace("{q}", quote_plus(t))


def _gravar(sites, apps):
    d = _ler_json(ARQUIVO) or {}
    novo = {"sites": sites, "apps": apps}
    if isinstance(d.get("buscas"), dict):          # v12.1: mantém os modelos de busca que o dono pôs no arquivo
        novo["buscas"] = d["buscas"]
    _gravar_json(ARQUIVO, novo)


def adicionar_site(nome, url):
    n = _norm(nome)[:30]
    if not n or not isinstance(url, str) or not _RE_URL.match(url.strip()):
        raise ValueError("nome e endereço http(s) válidos")
    with _trava:
        l = lista()
        if len(l["sites"]) >= 60 and n not in l["sites"]:
            raise ValueError("no máximo 60 sites")
        l["sites"][n] = url.strip()
        _gravar(l["sites"], l["apps"])
    return lista()


def remover(tipo, nome):
    if tipo not in ("sites", "apps"):
        raise ValueError("tipo inválido")
    with _trava:
        l = lista()
        if _norm(nome) not in l[tipo]:
            raise KeyError(nome)
        l[tipo].pop(_norm(nome))
        _gravar(l["sites"], l["apps"])
    return lista()


def _achar(mapa, nome):
    n = _norm(nome)
    if not n:
        return None, []
    if n in mapa:
        return n, []
    parc = [k for k in mapa if n in k or k in n]
    if len(parc) == 1:
        return parc[0], []
    return None, parc[:8] or sorted(mapa)[:15]


# v12.1: o os.startfile (ShellExecute) roda numa thread própria com COM inicializado (STA), como a Microsoft pede;
# antes rodava na thread da resposta de voz, sem COM.
_shell_exec = None


def _iniciar_com_shell():
    try:
        import comtypes
        comtypes.CoInitialize()
    except Exception:
        pass


def abrir_com_shell(alvo, limite_s=15):
    global _shell_exec
    if _shell_exec is None:
        import concurrent.futures
        with _trava:
            if _shell_exec is None:
                _shell_exec = concurrent.futures.ThreadPoolExecutor(max_workers=1, initializer=_iniciar_com_shell,
                                                                    thread_name_prefix="rannov-shell")
    return _shell_exec.submit(os.startfile, alvo).result(timeout=limite_s)


def _abrir_alvo(alvo):
    if SIMULAR or not E_WINDOWS:
        SIM_ABERTOS.append(alvo)
        return "simulado" if SIMULAR else "indisponivel"
    if re.match(r"^[a-z][a-z0-9+.\-]*:", alvo) and not re.match(r"^[a-zA-Z]:\\", alvo):
        abrir_com_shell(alvo)                            # URL ou protocolo (spotify:, ms-settings:)
    elif alvo.lower().endswith((".lnk", ".url")):
        abrir_com_shell(alvo)
    else:
        import subprocess
        subprocess.Popen([alvo], creationflags=SEM_JANELA | DESANEXADO, close_fds=True)
    return "ok"


def abrir_site(nome, ip="", origem="", busca=None):
    l = lista()
    k, quase = _achar(l["sites"], nome)
    if k is None:
        raise ValueError("site fora da lista permitida. Na lista: %s" % ", ".join(quase))
    alvo = l["sites"][k]
    texto_busca = None
    if busca is not None and str(busca).strip():
        if k not in l["buscas"]:
            raise ValueError("busca não disponível para %s (só: %s). Posso abrir só a página inicial." % (k, ", ".join(sorted(l["buscas"])) or "nenhum"))
        alvo = montar_busca(l["buscas"][k], busca)
        texto_busca = " ".join(str(busca).split())[:MAX_BUSCA]
    r = _abrir_alvo(alvo)
    if r == "indisponivel":
        raise ValueError("abrir sites só funciona no Windows")
    registrar("abrir_site", ip, "%s%s (%s)%s" % (k, (" busca: %r" % texto_busca[:60]) if texto_busca else "", origem,
                                                 " [simulado]" if r == "simulado" else ""))
    saida = {"ok": True, "site": k, "endereco": alvo}
    if texto_busca:
        saida["busca"] = texto_busca
        saida["observacao"] = "Abri a página de resultados da busca; o usuário escolhe o vídeo/resultado."
    return saida


def abrir_app(nome, ip="", origem=""):
    l = lista()
    k, quase = _achar(l["apps"], nome)
    if k is None:
        raise ValueError("app fora da lista permitida. Na lista: %s (para incluir, edite config\\abrir.json no PC)" % ", ".join(quase))
    try:
        r = _abrir_alvo(l["apps"][k])
    except OSError as e:
        registrar("abrir_app", ip, "%s (%s)" % (k, origem), "falhou: " + e.__class__.__name__)
        raise ValueError("não consegui abrir %s (%s)" % (k, e.__class__.__name__))
    if r == "indisponivel":
        raise ValueError("abrir apps só funciona no Windows")
    registrar("abrir_app", ip, "%s (%s)%s" % (k, origem, " [simulado]" if r == "simulado" else ""))
    return {"ok": True, "app": k}


# ---------------------------------------------------------------- área de transferência
def _clip_windows():
    import ctypes
    from ctypes import wintypes
    u32, k32 = ctypes.windll.user32, ctypes.windll.kernel32
    u32.OpenClipboard.argtypes = [wintypes.HWND]
    u32.GetClipboardData.restype = wintypes.HANDLE
    u32.GetClipboardData.argtypes = [wintypes.UINT]
    k32.GlobalLock.restype = ctypes.c_void_p
    k32.GlobalLock.argtypes = [wintypes.HGLOBAL]
    k32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    for _ in range(5):
        if u32.OpenClipboard(None):
            break
        time.sleep(0.05)
    else:
        raise ValueError("a área de transferência está ocupada")
    try:
        h = u32.GetClipboardData(13)                   # CF_UNICODETEXT
        if not h:
            return ""
        p = k32.GlobalLock(h)
        if not p:
            return ""
        try:
            return ctypes.wstring_at(p)[:200000]
        finally:
            k32.GlobalUnlock(h)
    finally:
        u32.CloseClipboard()


def ler_area_transferencia():
    if SIMULAR:
        arq = os.environ.get("RANNOV_SIM_CLIPBOARD")
        texto = open(arq, encoding="utf-8").read() if arq and os.path.exists(arq) else ""
    elif E_WINDOWS:
        texto = _clip_windows()
    else:
        raise ValueError("área de transferência só no Windows")
    if not texto.strip():
        return {"vazia": True, "texto": ""}
    if _RE_SEGREDO.search(texto) or (len(texto.strip()) >= 20 and " " not in texto.strip() and re.search(r"\d", texto) and re.search(r"[A-Za-z]", texto) and len(texto.strip()) < 200):
        raise ValueError("o que está copiado parece senha, chave ou cartão; não vou ler")
    return {"vazia": False, "letras": len(texto), "texto": texto[:8000], "cortado": len(texto) > 8000}


# ---------------------------------------------------------------- ocioso / som tocando
def segundos_ocioso():
    """Tempo sem teclado/mouse no PC (s) ou None."""
    v = os.environ.get("RANNOV_SIM_OCIOSO") if SIMULAR else None
    if v is not None:
        try:
            return float(v)
        except ValueError:
            return None
    if not E_WINDOWS:
        return None
    try:
        import ctypes
        from ctypes import wintypes

        class LASTINPUTINFO(ctypes.Structure):
            _fields_ = [("cbSize", wintypes.UINT), ("dwTime", wintypes.DWORD)]
        li = LASTINPUTINFO()
        li.cbSize = ctypes.sizeof(LASTINPUTINFO)
        if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(li)):
            return None
        return max(0.0, (ctypes.windll.kernel32.GetTickCount() - li.dwTime) / 1000.0)
    except Exception:
        return None


# v12.1: CORREÇÃO DO TRAVAMENTO (python.exe APPCRASH em _ctypes.pyd, 0xc0000005).
# Antes: ctypes.cast do ponteiro COM para IAudioMeterInformation -> o ctypes.cast NÃO faz AddRef, mas os DOIS objetos
# Python chamavam Release() ao serem descartados: o objeto COM era liberado duas vezes (uso de memória já liberada)
# e o Python caía sem mensagem, de vez em quando, logo depois do "Ei, Íris".
# Agora: QueryInterface (faz o AddRef certo), o medidor é criado UMA vez na thread COM do áudio, reaproveitado
# e só é solto nessa mesma thread. Qualquer falha -> None (sem leitura), nunca derruba o servidor.
MEDIDOR_RENOVA_S = 30.0                  # pega de novo a saída padrão de tempos em tempos (troca de fone/caixa)
_medidor = {"m": None, "t": 0.0}         # SÓ é tocado dentro da thread COM do áudio (audio._na_thread_de_audio)


def _ler_medidor():
    """Roda NA thread COM do áudio. Devolve o pico (0..1)."""
    from pycaw.pycaw import AudioUtilities, IAudioMeterInformation
    from comtypes import CLSCTX_ALL
    m = _medidor["m"]
    if m is None or time.time() - _medidor["t"] > MEDIDOR_RENOVA_S:
        _medidor["m"] = None                         # solta o antigo aqui mesmo (thread COM)
        m = None
        disp = AudioUtilities.GetSpeakers()
        if disp is None:
            raise OSError("sem saída de áudio padrão")
        dev = getattr(disp, "_dev", disp)
        unk = dev.Activate(IAudioMeterInformation._iid_, CLSCTX_ALL, None)
        m = unk.QueryInterface(IAudioMeterInformation)   # AddRef correto (nada de ctypes.cast)
        del unk
        _medidor.update(m=m, t=time.time())
    try:
        return float(m.GetPeakValue())
    except Exception:
        _medidor["m"] = None                         # saída trocada/invalidada: recria na próxima
        raise


def _pico_windows():
    from server import audio
    return audio._na_thread_de_audio(_ler_medidor)


_pico_cache = [0.0, None]


def pico_saida():
    """Pico do som que sai na caixa agora (0..1) ou None se não der para ler. Cache de 0,3 s."""
    if SIMULAR:
        v = os.environ.get("RANNOV_SIM_PICO")
        arq = os.environ.get("RANNOV_SIM_PICO_ARQ")
        if arq and os.path.exists(arq):
            v = open(arq).read().strip() or None
        try:
            return float(v) if v is not None else None
        except ValueError:
            return None
    if not E_WINDOWS:
        return None
    if time.time() - _pico_cache[0] < 0.3:
        return _pico_cache[1]
    try:
        v = _pico_windows()
    except Exception:
        v = None
    _pico_cache[:] = [time.time(), v]
    return v
