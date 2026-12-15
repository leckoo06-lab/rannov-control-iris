"""Música estilo Alexa — RANNOV CONTROL v12.2.

  tocar(pedido, onde="auto"|"youtube"|"spotify", link_spotify=None, aleatoria=False)
  * YouTube: busca a página de resultados do YouTube no PC, pega o 1º VÍDEO (não anúncio, não playlist) e abre
    https://www.youtube.com/watch?v=ID&autoplay=1 (o vídeo começa a tocar; a página de busca é só a reserva).
  * Spotify: detectado sozinho (Spotify.exe em %APPDATA%, app da Microsoft Store ou o protocolo spotify: no registro).
    Com link do Spotify (open.spotify.com/track|album|playlist|artist/ID, achado pela busca na web) abre direto
    spotify:track:ID; sem link abre spotify:search:<texto>. Depois CONFERE pelo medidor de som do Windows se começou a
    tocar; se não, aperta a tecla play UMA vez e confere de novo. Se não der para confirmar, diz isso (nada inventado).
  * O endereço é sempre montado aqui (youtube.com / spotify:), nunca vem pronto da IA.
"""
import os
import random
import re
import time
import urllib.parse
import urllib.request

from server.plataforma import E_WINDOWS, SIMULAR

URL_BUSCA_YT = os.environ.get("RANNOV_YT_URL", "https://www.youtube.com/results?search_query={q}")
_RE_VIDEO = re.compile(r'"videoRenderer":\{"videoId":"([A-Za-z0-9_-]{11})"')
_RE_VIDEO_REGRA2 = re.compile(r'/watch\?v=([A-Za-z0-9_-]{11})')
_RE_SPOTIFY = re.compile(r"^https://open\.spotify\.com/(?:intl-[a-z]{2}(?:-[a-z]{2})?/)?(track|album|playlist|artist|episode|show)/([A-Za-z0-9]{22})(?:[/?#].*)?$")
ALEATORIAS = ["músicas brasileiras mais tocadas", "pagode ao vivo", "sertanejo sucessos", "rock nacional clássico", "mpb sucessos",
              "lofi para relaxar", "funk sucessos", "samba de raiz", "pop internacional hits", "rap nacional"]
LIMIAR_SOM = 0.01                      # pico do medidor do Windows (0..1) a partir do qual há som saindo
MAX_PEDIDO = 120


class MusicaErro(ValueError):
    pass


def _limpar(t):
    t = "".join(c for c in str(t or "") if c.isprintable()).strip()
    return " ".join(t.split())[:MAX_PEDIDO]


# ---------------------------------------------------------------- Spotify instalado?
def spotify_instalado():
    """{"instalado": bool, "como": texto}. Só olha o PC (arquivo/registro), não abre nada."""
    if os.environ.get("RANNOV_SIM_SPOTIFY") is not None:
        v = os.environ["RANNOV_SIM_SPOTIFY"] == "1"
        return {"instalado": v, "como": "simulado" if v else ""}
    if not E_WINDOWS:
        return {"instalado": False, "como": ""}
    candidatos = [(os.path.join(os.environ.get("APPDATA", ""), "Spotify", "Spotify.exe"), "Spotify.exe (instalador do site)"),
                  (os.path.join(os.environ.get("LOCALAPPDATA", ""), "Microsoft", "WindowsApps", "Spotify.exe"), "app da Microsoft Store")]
    for p, como in candidatos:
        if p and os.path.isfile(p):
            return {"instalado": True, "como": como}
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Classes\spotify\shell\open\command"):
            return {"instalado": True, "como": "protocolo spotify: registrado"}
    except Exception:
        pass
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, r"spotify\shell\open\command"):
            return {"instalado": True, "como": "protocolo spotify: registrado"}
    except Exception:
        pass
    return {"instalado": False, "como": ""}


# ---------------------------------------------------------------- YouTube: 1º vídeo
def primeiro_video(busca, aleatorio=False, timeout=8):
    """ID do 1º vídeo da busca do YouTube (ou um dos 5 primeiros, se aleatório). None se não achar."""
    url = URL_BUSCA_YT.format(q=urllib.parse.quote_plus(busca))
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                                               "(KHTML, like Gecko) Chrome/130.0 Safari/537.36", "Accept-Language": "pt-BR,pt;q=0.9"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        html = r.read(3_000_000).decode("utf-8", "replace")
    ids = []
    for rx in (_RE_VIDEO, _RE_VIDEO_REGRA2):
        for m in rx.finditer(html):
            if m.group(1) not in ids:
                ids.append(m.group(1))
        if ids:
            break
    if not ids:
        return None
    return random.choice(ids[:5]) if aleatorio else ids[0]


# ---------------------------------------------------------------- tocando? (medidor de som do Windows)
def _som_saindo():
    from server import pc_extras
    try:
        pc_extras._pico_cache[0] = 0.0
        v = pc_extras.pico_saida()
    except Exception:
        return None
    return None if v is None else v >= LIMIAR_SOM


def _conferir(espera_s, tentar_play):
    """True/False/None (None = não dá para medir). Se não tocou e tentar_play, aperta play uma vez e confere de novo."""
    passos = int(espera_s / 0.5)
    for _ in range(max(1, passos)):
        time.sleep(0.5)
        s = _som_saindo()
        if s is None:
            return None, False
        if s:
            return True, False
    if not tentar_play:
        return False, False
    from server import audio
    try:
        audio.tecla_midia("play_pause")
    except Exception:
        return False, False
    for _ in range(6):
        time.sleep(0.5)
        if _som_saindo():
            return True, True
    return False, True


def _abrir(alvo):
    from server import pc_extras
    return pc_extras._abrir_alvo(alvo)


# ---------------------------------------------------------------- tocar
def tocar(pedido="", onde="auto", link_spotify=None, aleatoria=False, conferir=True):
    pedido = _limpar(pedido)
    if onde not in ("auto", "youtube", "spotify"):
        raise MusicaErro("onde: auto, youtube ou spotify")
    if not pedido and not aleatoria and not link_spotify:
        aleatoria = True
    sp = spotify_instalado()
    if onde == "spotify" and not sp["instalado"]:
        raise MusicaErro("O Spotify não está instalado neste PC. Posso tocar no YouTube.")
    if link_spotify and not _RE_SPOTIFY.match(str(link_spotify)):
        raise MusicaErro("Link do Spotify inválido (use open.spotify.com/track|album|playlist/...)")
    usar_spotify = onde == "spotify" or (onde == "auto" and sp["instalado"])
    if aleatoria and not pedido:
        pedido = random.choice(ALEATORIAS)
    som_antes = _som_saindo() if conferir else None
    if usar_spotify:
        if link_spotify:
            tipo, sid = _RE_SPOTIFY.match(link_spotify).groups()
            alvo, como = "spotify:%s:%s" % (tipo, sid), "spotify_link"
        else:
            alvo, como = "spotify:search:" + urllib.parse.quote(pedido), "spotify_busca"
        _abrir(alvo)
        tocando, apertou = (None, False)
        if conferir and som_antes is not True:
            tocando, apertou = _conferir(3.0, tentar_play=True)
        elif som_antes is True:
            tocando = None                            # já havia som antes: o medidor não prova nada
        obs = {True: "Confirmado pelo som do PC: está tocando.", False: "Abri no Spotify, mas não saiu som: pode precisar escolher a música na tela.",
               None: "Abri no Spotify; não consegui confirmar pelo som se começou a tocar."}[tocando]
        if como == "spotify_busca" and tocando is not True:
            obs += " Sem link direto o Spotify abre a BUSCA; para tocar direto, use a busca na web para achar o link da música no Spotify."
        return {"ok": True, "onde": "spotify", "como": como, "pedido": pedido, "alvo": alvo, "tocando": tocando,
                "apertou_play": apertou, "spotify": sp["como"], "observacao": obs}
    vid, erro_busca = None, ""
    try:
        vid = primeiro_video(pedido, aleatorio=aleatoria)
    except Exception as e:
        erro_busca = e.__class__.__name__
    if vid:
        alvo = "https://www.youtube.com/watch?v=%s&autoplay=1" % vid
        _abrir(alvo)
        tocando = None
        if conferir and som_antes is not True:
            tocando, _ = _conferir(6.0, tentar_play=False)    # navegador: não aperta play (poderia pausar o vídeo)
        obs = {True: "Confirmado pelo som do PC: o vídeo está tocando.", False: "Abri o vídeo, mas ainda não saiu som (o navegador pode ter bloqueado o autoplay).",
               None: "Abri o vídeo; não consegui confirmar pelo som se começou."}[tocando]
        return {"ok": True, "onde": "youtube", "como": "video_direto", "pedido": pedido, "video": vid, "alvo": alvo,
                "tocando": tocando, "observacao": obs}
    alvo = URL_BUSCA_YT.format(q=urllib.parse.quote_plus(pedido)) if URL_BUSCA_YT.startswith("https://www.youtube.com/") else \
        "https://www.youtube.com/results?search_query=" + urllib.parse.quote_plus(pedido)
    _abrir(alvo)
    return {"ok": True, "onde": "youtube", "como": "busca", "pedido": pedido, "alvo": alvo, "tocando": False,
            "observacao": "Não consegui achar o vídeo direto (%s); abri a BUSCA do YouTube. Diga isso ao dono." % (erro_busca or "nenhum vídeo")}
