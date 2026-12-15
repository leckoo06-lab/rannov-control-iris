r"""Avisos no próprio PC — RANNOV CONTROL v9 (sem pacotes Python novos).

  * som: winsound (vem com o Python do Windows)
  * notificação do Windows (toast): PowerShell + Windows.UI.Notifications. O texto vai
    por variável de ambiente, nunca colado no comando (evita injeção de código).
  * fala (TTS), dois motores:
      - PIPER (v8, padrão): voz neural offline. Programa oficial piper.exe em piper\ e vozes
        .onnx em piper\vozes\. Fica um processo do piper aberto (modelo já carregado) e cada
        frase vira um .wav em ~0,1-0,3 s; a 1ª frase já toca enquanto a próxima é gerada.
        Chamado sem shell, com argumentos fixos; o texto vai pela entrada padrão (stdin).
      - WINDOWS (SAPI via comtypes): reserva automática se o piper não estiver instalado/falhar.
  * v9: FalaStream — fala em STREAMING: recebe a resposta da Íris aos pedaços e já fala cada frase
    assim que ela fica completa; pode ser interrompida na hora (quando o usuário fala por cima).
Fora do Windows (testes) tudo é só anotado em memória.
"""
import glob
import os
import queue
import re
import subprocess
import threading
import time
import wave
from collections import deque

from server.plataforma import E_WINDOWS, PASTA_PROJETO, SEM_JANELA

HISTORICO = deque(maxlen=30)       # (quando, tipo, texto) — só em memória, para testes/diagnóstico
_fila_fala = queue.Queue(maxsize=8)
_estado = {"falando": False, "voz": None, "erro_voz": None, "inicio_fala": 0.0, "fim_fala": 0.0,
           "erro_piper": None, "ultimo_motor": None}
_thread_fala = None
_streams = [0]                     # v9: quantas FalaStream estão falando
_tocando = {"pcm": b"", "taxa": 22050, "inicio": 0.0, "dur": 0.0, "lat": 0.1}   # v9: o que está saindo na caixa (eco)
_ganho = [1.0]                     # v13.4: volume da voz da Íris (abaixa enquanto confere se você a interrompeu)
_trava = threading.Lock()
_parar = threading.Event()

APP_ID_POWERSHELL = r"{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\WindowsPowerShell\v1.0\powershell.exe"
SCRIPT_TOAST = r"""
$ErrorActionPreference = 'Stop'
[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] | Out-Null
$tpl = [Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent([Windows.UI.Notifications.ToastTemplateType]::ToastText02)
$t = $tpl.GetElementsByTagName('text')
$null = $t.Item(0).AppendChild($tpl.CreateTextNode($env:RANNOV_TOAST_TITULO))
$null = $t.Item(1).AppendChild($tpl.CreateTextNode($env:RANNOV_TOAST_TEXTO))
$audio = $tpl.CreateElement('audio'); $audio.SetAttribute('src', 'ms-winsoundevent:Notification.Looping.Alarm'); $audio.SetAttribute('loop', 'false')
$null = $tpl.SelectSingleNode('/toast').AppendChild($audio)
$n = [Windows.UI.Notifications.ToastNotification]::new($tpl)
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($env:RANNOV_TOAST_APP).Show($n)
"""


def _anotar(tipo, texto):
    HISTORICO.append((time.time(), tipo, str(texto)[:200]))


def _limpo(texto, n):
    return " ".join(str(texto or "").replace("\x00", " ").split())[:n]


def tocar_som(vezes=3):
    _anotar("som", vezes)
    if not E_WINDOWS:
        return

    def tocar():
        try:
            import winsound
            for _ in range(vezes):
                winsound.PlaySound("SystemExclamation", winsound.SND_ALIAS)
                time.sleep(0.35)
        except Exception:
            pass
    threading.Thread(target=tocar, daemon=True, name="rannov-som").start()


def notificar(titulo, texto):
    """Notificação do Windows (canto da tela). Não bloqueia."""
    titulo, texto = _limpo(titulo, 80), _limpo(texto, 200)
    _anotar("toast", titulo + " | " + texto)
    if not E_WINDOWS:
        return

    def mostrar():
        env = dict(os.environ, RANNOV_TOAST_TITULO=titulo, RANNOV_TOAST_TEXTO=texto, RANNOV_TOAST_APP=APP_ID_POWERSHELL)
        try:
            subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", SCRIPT_TOAST],
                           env=env, capture_output=True, timeout=20, creationflags=SEM_JANELA)
        except Exception:
            pass
    threading.Thread(target=mostrar, daemon=True, name="rannov-toast").start()


# ---------------------------------------------------------------- fala (TTS)
PASTA_PIPER = os.path.join(PASTA_PROJETO, "piper")
PASTA_VOZES = os.path.join(PASTA_PIPER, "vozes")
EXE_PIPER = os.path.join(PASTA_PIPER, "piper.exe" if E_WINDOWS else "piper")
MOTORES = ("piper", "windows")
VEL_MIN, VEL_MAX, VEL_PADRAO = 0.6, 1.3, 0.85
_cfg_fala = {"motor": "piper", "voz_piper": None, "velocidade": VEL_PADRAO}


def vozes_piper():
    """Vozes instaladas: nomes dos .onnx em piper\\vozes que têm o .onnx.json ao lado."""
    try:
        arqs = glob.glob(os.path.join(PASTA_VOZES, "*.onnx"))
    except OSError:
        return []
    return sorted(os.path.basename(a)[:-5] for a in arqs if os.path.isfile(a + ".json"))


def piper_instalado():
    return os.path.isfile(EXE_PIPER)


def _voz_piper_escolhida():
    vozes = vozes_piper()
    if not vozes:
        return None
    v = _cfg_fala["voz_piper"]
    if v in vozes:
        return v
    return next((x for x in vozes if "faber" in x), vozes[0])


class IrisIndisponivel(RuntimeError):
    """v13: a voz clonada ainda não está pronta (carregando/desligada). NÃO marca o motor como quebrado:
    antes isso prendia tudo na voz do Windows até reiniciar (bug do teste de 03/12)."""


def motor_ativo():
    """Qual motor vai falar agora (honesto: se o piper falta ou falhou, é o do Windows)."""
    if os.path.isdir(PASTA_VOZ_IRIS) and _cfg_fala["motor"] != "windows":
        return "piper"                                  # v13: tenta a voz da Íris; sem ela, cai frase a frase no Windows
    if _cfg_fala["motor"] == "piper" and piper_instalado() and _voz_piper_escolhida() and not _estado["erro_piper"]:
        return "piper"
    return "windows" if E_WINDOWS else "simulado"


def configurar_fala(motor=None, voz_piper=None, velocidade=None):
    """Chamado por voz.aplicar() com o que está em config/voz.json."""
    novo = dict(_cfg_fala)
    if motor in MOTORES:
        novo["motor"] = motor
    if isinstance(voz_piper, str) or voz_piper is None:
        novo["voz_piper"] = voz_piper
    if isinstance(velocidade, (int, float)) and not isinstance(velocidade, bool):
        novo["velocidade"] = round(min(VEL_MAX, max(VEL_MIN, float(velocidade))), 2)
    mudou = novo != _cfg_fala
    _cfg_fala.update(novo)
    if mudou:
        _estado["erro_piper"] = None
        _PIPER.fechar()
    if motor_ativo() == "piper":
        threading.Thread(target=_PIPER.preaquecer, daemon=True, name="rannov-piper-aquece").start()


class _Piper:
    """Um processo piper aberto: cada linha no stdin vira um .wav; ele responde o caminho no stdout."""

    def __init__(self):
        self.proc = None
        self.chave = None
        self.linhas = None
        self.trava = threading.Lock()
        # pasta dentro do projeto (caminho sem acentos): o piper.exe escreve o caminho do .wav no stdout
        # e, no Windows, um TEMP com acento no nome do usuário poderia chegar trocado.
        self.pasta = os.path.join(PASTA_PIPER, "tmp")

    def _ler(self, proc, fila):
        try:
            for linha in iter(proc.stdout.readline, b""):
                fila.put(linha.decode("utf-8", "replace").strip())
        except Exception:
            pass
        fila.put(None)

    def _abrir(self):
        voz = _voz_piper_escolhida()
        if not voz or not piper_instalado():
            raise RuntimeError("piper ou voz não instalados")
        chave = (voz, _cfg_fala["velocidade"])
        if self.proc is not None and self.proc.poll() is None and self.chave == chave:
            return
        self.fechar()
        os.makedirs(self.pasta, exist_ok=True)
        for velho in glob.glob(os.path.join(self.pasta, "*.wav")):    # sobras de uma queda (> 10 min)
            try:
                if time.time() - os.path.getmtime(velho) > 600:
                    os.remove(velho)
            except OSError:
                pass
        modelo = os.path.join(PASTA_VOZES, voz + ".onnx")
        args = [EXE_PIPER, "--model", modelo, "--config", modelo + ".json", "--output_dir", self.pasta,
                "--length_scale", "%.2f" % chave[1], "--sentence_silence", "0.1", "--quiet"]
        self.proc = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                     cwd=PASTA_PIPER, creationflags=SEM_JANELA)
        self.linhas = queue.Queue()
        threading.Thread(target=self._ler, args=(self.proc, self.linhas), daemon=True, name="rannov-piper-saida").start()
        self.chave = chave

    def preaquecer(self):
        """Abre o piper antes da 1ª fala (o modelo leva ~0,5-1 s para carregar)."""
        try:
            with self.trava:
                novo = self.proc is None or self.proc.poll() is not None
                self._abrir()
            if novo and not os.path.isdir(PASTA_VOZ_IRIS):
                os.remove(self.sintetizar("Ok."))     # 1ª síntese carrega o modelo: faz agora, não na 1ª resposta
        except IrisIndisponivel:
            pass
        except Exception as e:
            _estado["erro_piper"] = "Piper não abriu (%s)" % e.__class__.__name__

    def sintetizar(self, frase, limite=25):
        frase = " ".join(str(frase).split())          # 1 linha = 1 fala (sem quebras)
        if not any(ch.isalnum() for ch in frase):
            raise RuntimeError("frase vazia")
        caminho = _voz_iris(frase, self.pasta)        # v12.4: voz clonada da Íris (iris-voz), se estiver no ar
        if caminho:
            return caminho
        if os.path.isdir(PASTA_VOZ_IRIS):
            # v12.5: a Íris é mulher — sem a voz clonada, quem fala é a voz feminina do Windows (Maria), nunca o Piper masculino
            raise IrisIndisponivel("voz da Íris indisponível")
        with self.trava:
            self._abrir()
            self.proc.stdin.write((frase + "\n").encode("utf-8"))
            self.proc.stdin.flush()
            try:
                caminho = self.linhas.get(timeout=limite)
            except queue.Empty:
                self.fechar()
                raise RuntimeError("piper demorou demais")
        if not caminho or not os.path.isfile(caminho):
            self.fechar()
            raise RuntimeError("piper não gerou o áudio")
        return caminho

    def fechar(self):
        p, self.proc, self.chave = self.proc, None, None
        if p is not None:
            try:
                p.stdin.close()
            except Exception:
                pass
            try:
                p.wait(timeout=2)
            except Exception:
                try:
                    p.kill()
                except Exception:
                    pass


_PIPER = _Piper()

# ---------------------------------------------------------------- v12.4: voz clonada da Íris (iris-voz\servidor.py)
URL_IRIS = "http://127.0.0.1:8766"
PASTA_VOZ_IRIS = os.path.join(PASTA_PROJETO, "iris-voz")
_iris = {"ok_ate": 0.0, "falhou_ate": 0.0, "ultimo_erro": None}
_PALAVRAS_EN = {"the", "you", "your", "is", "are", "how", "what", "do", "did", "was", "i", "my", "and", "it", "to", "of",
                "good", "today", "yes", "let's", "tell", "me", "about", "can", "say", "try", "again", "remember", "word", "means"}


def _idioma(frase):
    """'en' se a frase parece inglês (modo professora), senão 'pt'."""
    pal = re.findall(r"[a-zA-Z']+", frase.lower())
    if not pal or re.search(r"[ãõçáéíóúâêô]", frase.lower()):
        return "pt"
    return "en" if sum(p in _PALAVRAS_EN for p in pal) / len(pal) >= 0.25 else "pt"


def _voz_iris(frase, pasta):
    """Caminho do .wav gerado pela voz da Íris, ou None (servidor fora do ar -> Piper assume, sem travar)."""
    import json
    import urllib.request
    agora = time.time()
    if agora < _iris["falhou_ate"]:
        return None
    try:
        if agora > _iris["ok_ate"]:
            with urllib.request.urlopen(URL_IRIS + "/estado", timeout=0.6) as r:
                if not json.loads(r.read().decode("utf-8")).get("pronto"):
                    # dormindo (liberou a placa de vídeo): acorda em segundo plano; esta frase sai na voz do Windows
                    try:
                        urllib.request.urlopen(urllib.request.Request(URL_IRIS + "/carregar", data=b"{}", method="POST",
                                                                      headers={"content-type": "application/json"}), timeout=0.6).read()
                    except Exception:
                        pass
                    _iris.update(falhou_ate=agora + 8, ultimo_erro="voz acordando")
                    return None
            _iris["ok_ate"] = agora + 30
        corpo = json.dumps({"texto": frase, "idioma": _idioma(frase), "velocidade": 1.0}).encode("utf-8")
        req = urllib.request.Request(URL_IRIS + "/falar", data=corpo, headers={"content-type": "application/json"}, method="POST")
        with urllib.request.urlopen(req, timeout=30) as r:
            dados = r.read()
        os.makedirs(pasta, exist_ok=True)
        caminho = os.path.join(pasta, "iris-%d-%d.wav" % (os.getpid(), int(agora * 1000)))
        with open(caminho, "wb") as f:
            f.write(dados)
        _iris["ultimo_erro"] = None
        return caminho
    except Exception as e:
        _iris.update(falhou_ate=agora + 30, ultimo_erro="%s" % e.__class__.__name__)
        return None


def iris_pronta():
    """v12.5: a voz clonada está carregada na placa? (consulta rápida, guarda 20 s)."""
    import json
    import urllib.request
    agora = time.time()
    if agora < _iris["falhou_ate"]:
        return False
    if agora < _iris["ok_ate"]:
        return True
    try:
        with urllib.request.urlopen(URL_IRIS + "/estado", timeout=0.6) as r:
            ok = bool(json.loads(r.read().decode("utf-8")).get("pronto"))
    except Exception:
        _iris.update(falhou_ate=agora + 20, ultimo_erro="servidor de voz desligado")
        return False
    if ok:
        _iris["ok_ate"] = agora + 20
    else:
        acordar_voz_iris()
        _iris.update(falhou_ate=agora + 5, ultimo_erro="voz acordando")
    return ok


def acordar_voz_iris():
    """v12.5: pede para a voz voltar para a placa (em segundo plano). Chamado ao ouvir "Íris"."""
    def _vai():
        import urllib.request
        try:
            urllib.request.urlopen(urllib.request.Request(URL_IRIS + "/carregar", data=b"{}", method="POST",
                                                          headers={"content-type": "application/json"}), timeout=2).read()
        except Exception:
            pass
    threading.Thread(target=_vai, daemon=True, name="rannov-acorda-voz").start()


def _log_queda(frase):
    """v13.2: registra em logs/voz-quedas.log quando a voz da Íris não saiu e a do Windows assumiu."""
    try:
        pasta = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "logs")
        with open(os.path.join(pasta, "voz-quedas.log"), "a", encoding="utf-8") as f:
            f.write("%s motivo=%s frase=%s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), _iris.get("ultimo_erro"), frase[:80]))
    except Exception:
        pass


def parar_voz_iris():
    """v13.2: avisa o servidor da voz para largar a frase interrompida (libera a placa na hora)."""
    def _vai():
        import urllib.request
        try:
            urllib.request.urlopen(urllib.request.Request(URL_IRIS + "/parar", data=b"{}", method="POST",
                                                          headers={"content-type": "application/json"}), timeout=1).read()
        except Exception:
            pass
    threading.Thread(target=_vai, daemon=True, name="rannov-para-voz").start()


PREBUFFER_S = 1.0


def _tocar_iris_stream(texto):
    """v12.5: fala com a voz da Íris EM FLUXO: o servidor gera e já manda o áudio aos pedaços; começa a tocar em ~1 s.
    Devolve True se tocou algo; False se nada saiu (quem chamou usa a voz do Windows)."""
    import json
    import urllib.request
    try:
        import sounddevice as sd
    except Exception:
        return False
    texto = " ".join(_texto_falado(texto).split())
    if not any(ch.isalnum() for ch in texto):
        return True
    corpo = json.dumps({"texto": texto, "idioma": _idioma(texto), "velocidade": 1.0}).encode("utf-8")
    req = urllib.request.Request(URL_IRIS + "/falar_stream", data=corpo, headers={"content-type": "application/json"},
                                 method="POST")
    taxa, tocou, saida, pcm = 24000, False, None, bytearray()
    try:
        resp = urllib.request.urlopen(req, timeout=20)
    except Exception as e:
        _iris.update(falhou_ate=time.time() + 20, ultimo_erro="fluxo: %s" % e.__class__.__name__)
        return False
    try:
        pendente, espera = b"", bytearray()
        while not _parar.is_set():
            bloco = resp.read1(9600) if hasattr(resp, "read1") else resp.read(9600)
            if not bloco:
                break
            pendente += bloco
            n = len(pendente) // 2 * 2
            if not n:
                continue
            dados, pendente = pendente[:n], pendente[n:]
            if saida is None:
                # junta ~1 s antes de começar: a placa gera quase no ritmo da fala, a folga evita engasgos no meio
                espera += dados
                if len(espera) < taxa * 2 * PREBUFFER_S:
                    continue
                dados, espera = bytes(espera), bytearray()
                saida = sd.RawOutputStream(samplerate=taxa, channels=1, dtype="int16", latency="high")
                saida.start()
                _tocando.update(pcm=b"", taxa=taxa, inicio=time.time(), dur=0.0, lat=_latencia(saida))
                _anotar("iris-fluxo", texto[:60])
            dados = _aplicar_ganho(dados)
            pcm += dados
            _tocando.update(pcm=bytes(pcm), dur=len(pcm) / 2 / taxa)
            saida.write(dados)                       # bloqueia no ritmo do som (não acumula atraso)
            tocou = True
        if saida is None and espera and not _parar.is_set():      # fala curtinha: acabou antes de encher a folga
            saida = sd.RawOutputStream(samplerate=taxa, channels=1, dtype="int16", latency="high")
            saida.start()
            espera = bytearray(_aplicar_ganho(bytes(espera)))
            _tocando.update(pcm=bytes(espera), taxa=taxa, inicio=time.time(), dur=len(espera) / 2 / taxa,
                            lat=_latencia(saida))
            pcm += espera
            saida.write(bytes(espera))
            tocou = True
        if saida is not None and not _parar.is_set():
            resto = _tocando["inicio"] + len(pcm) / 2 / taxa - time.time()
            fim = time.time() + max(0.0, resto) + 0.15
            while time.time() < fim and not _parar.is_set():
                time.sleep(0.03)
        _iris["ultimo_erro"] = None
    except Exception as e:
        _iris["ultimo_erro"] = "fluxo: %s" % e.__class__.__name__
    finally:
        try:
            resp.close()
        except Exception:
            pass
        if saida is not None:
            try:
                saida.abort() if _parar.is_set() else saida.stop()
                saida.close()
            except Exception:
                pass
        _tocando.update(pcm=b"", dur=0.0)
    if tocou:
        _estado["ultimo_motor"] = "iris"
    return tocou


def voz_iris_estado():
    import json
    import urllib.request
    try:
        with urllib.request.urlopen(URL_IRIS + "/estado", timeout=0.8) as r:
            return json.loads(r.read().decode("utf-8"))
    except Exception:
        return {"pronto": False, "erro": "servidor de voz da Íris desligado"}


def _texto_falado(t):
    """Limpa o que soaria estranho em voz alta (markdown, símbolos)."""
    t = re.sub(r"[*_#`>|~]+", " ", str(t))
    t = re.sub(r"\s*°\s*C\b", " graus", t)
    t = t.replace("°", " graus")
    t = re.sub(r"https?://\S+", "o link", t)
    return " ".join(t.split())


def dividir_frases(texto, maximo=220):
    """Frases curtas = a 1ª começa a tocar logo; frases muito longas são quebradas nas vírgulas."""
    partes = [p.strip() for p in re.split(r"(?<=[.!?;:])\s+", texto) if p.strip()]
    saida = []
    for p in partes:
        while len(p) > maximo:
            corte = p.rfind(",", 0, maximo)
            corte = corte if corte > 40 else p.rfind(" ", 0, maximo)
            corte = corte if corte > 0 else maximo
            saida.append(p[:corte + 1].strip())
            p = p[corte + 1:].strip()
        if p:
            if saida and len(saida[-1]) < 25:          # junta frase muito curta com a próxima
                saida[-1] = saida[-1] + " " + p
            else:
                saida.append(p)
    return saida


def _duracao_wav(caminho):
    with wave.open(caminho, "rb") as w:
        return w.getnframes() / float(w.getframerate() or 22050)


def _tocar_wav(caminho):
    """Toca o .wav (Windows: winsound assíncrono) e espera acabar, podendo ser interrompido."""
    try:
        dur = _duracao_wav(caminho)
        try:
            with wave.open(caminho, "rb") as w:
                _tocando.update(pcm=w.readframes(w.getnframes()), taxa=w.getframerate(), dur=dur, lat=0.1)
        except Exception:
            _tocando.update(pcm=b"", dur=dur)
        _tocando["inicio"] = time.time()
        _anotar("wav", "%.2fs" % dur)
        if E_WINDOWS:
            import winsound
            winsound.PlaySound(caminho, winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT)
        fim = time.time() + dur + 0.08
        while time.time() < fim:
            if _parar.is_set():
                if E_WINDOWS:
                    import winsound
                    winsound.PlaySound(None, 0)
                break
            time.sleep(0.03)
    finally:
        _tocando.update(pcm=b"", dur=0.0)
        try:
            os.remove(caminho)
        except OSError:
            pass


def _latencia(saida):
    try:
        return float(saida.latency)
    except Exception:
        return 0.1


def _aplicar_ganho(dados):
    g = _ganho[0]
    if g >= 0.999:
        return dados
    import numpy as np
    a = np.frombuffer(dados[:len(dados) // 2 * 2], np.int16).astype(np.float32) * g
    return a.astype(np.int16).tobytes()


def abaixar_voz(g=0.3):
    """v13.4: abaixa a voz da Íris (a partir do próximo pedaço, ~0,2 s) enquanto confere uma interrupção."""
    _ganho[0] = max(0.0, min(1.0, float(g)))


def restaurar_voz():
    _ganho[0] = 1.0


def referencia_eco(t_ini, n, taxa_dest=16000):
    """v13.4: o que a caixa estava tocando a partir da hora t_ini (n amostras a taxa_dest, float32), para o
    cancelador de eco (server/eco.py). None quando nada toca."""
    t = _tocando
    pcm = t["pcm"]
    if not pcm:
        return None
    import numpy as np
    taxa = t["taxa"]
    m = int(round(n * taxa / taxa_dest))
    i = int(round((t_ini - t["inicio"] - t.get("lat", 0.1)) * taxa))
    total = len(pcm) // 2
    if i + m <= 0 or i >= total:
        return np.zeros(n, np.float32)
    a, b = max(0, i), min(total, i + m)
    trecho = np.frombuffer(pcm[a * 2:b * 2], np.int16).astype(np.float32) / 32768.0
    trecho = np.concatenate([np.zeros(a - i, np.float32), trecho, np.zeros(i + m - b, np.float32)])
    if taxa == taxa_dest:
        return trecho
    return np.interp(np.linspace(0, m - 1, n), np.arange(m), trecho).astype(np.float32)


def audio_tocando():
    """v9: (pcm int16 mono, taxa, segundos desde o início) do .wav que está tocando agora, ou None."""
    t = _tocando
    if not t["pcm"]:
        return None
    return t["pcm"], t["taxa"], time.time() - t["inicio"]


def nivel_fala():
    """v11: volume (0..1) do trecho de ~60 ms que a caixa está tocando AGORA (voz da Íris pelo Piper).
    None quando nada está tocando por aqui (ex.: voz do Windows, que não passa por este código)."""
    t = audio_tocando()
    if t is None:
        return None
    pcm, taxa, dt = t
    try:
        import numpy as np
        a = np.frombuffer(pcm[:len(pcm) // 2 * 2], np.int16)
        i = int(dt * taxa)
        trecho = a[i:i + int(0.06 * taxa)].astype(np.float32) / 32768.0
        if not len(trecho):
            return 0.0
        return float(min(1.0, np.sqrt(np.mean(trecho * trecho)) * 5.0))
    except Exception:
        return None


def _falar_piper(texto):
    frases = [f for f in dividir_frases(_texto_falado(texto)) if any(ch.isalnum() for ch in f)]
    if not frases:
        return
    fila = queue.Queue()

    def produzir():                                     # gera a próxima frase enquanto a anterior toca
        for f in frases:
            if _parar.is_set():
                break
            try:
                fila.put(_PIPER.sintetizar(f))
            except Exception as e:
                fila.put(e)
                return
        fila.put(None)
    threading.Thread(target=produzir, daemon=True, name="rannov-piper-gera").start()
    tocou = False
    while True:
        item = fila.get(timeout=60)
        if item is None:
            return
        if isinstance(item, Exception):
            if not tocou:
                raise item
            return
        if _parar.is_set():
            try:
                os.remove(item)
            except OSError:
                pass
            continue
        _anotar("piper", "frase %d" % len(frases))
        _tocar_wav(item)
        tocou = True


def _sapi():
    if not E_WINDOWS:
        return None
    if _estado.get("_sapi") is None and not _estado["erro_voz"]:
        try:
            import comtypes
            import comtypes.client
            comtypes.CoInitialize()
            voz = comtypes.client.CreateObject("SAPI.SpVoice")
            tokens = voz.GetVoices()
            for i in range(tokens.Count):
                tk = tokens.Item(i)
                try:
                    lang = (tk.GetAttribute("Language") or "").lower()
                except Exception:
                    lang = ""
                if lang.split(";")[0] in ("416", "816"):          # pt-BR, pt-PT
                    voz.Voice = tk
                    break
            _estado["voz"] = voz.Voice.GetDescription()
            _estado["_sapi"] = voz
        except Exception as e:
            _estado["erro_voz"] = "Voz do Windows indisponível (%s)" % e.__class__.__name__
    return _estado.get("_sapi")


def _falar_sapi(texto):
    voz = _sapi()
    if voz is not None:
        # 1 = assíncrono, 16 = texto puro (nunca interpreta XML/SSML do texto)
        voz.Rate = int(round((1.0 - _cfg_fala["velocidade"]) * 10))     # 0,85 -> +2 (um pouco mais rápido)
        voz.Speak(_texto_falado(texto), 1 | 16)
        while not voz.WaitUntilDone(100):
            if _parar.is_set():
                voz.Speak("", 1 | 2)            # 2 = descarta o que falta
                break
    else:
        # sem SAPI (testes): "fala" leva um tempo proporcional ao texto
        fim = time.time() + min(6.0, 0.03 * len(texto))
        while time.time() < fim and not _parar.is_set():
            time.sleep(0.05)


def _laco_fala():
    while True:
        texto = _fila_fala.get()
        if texto is None:
            break
        _estado.update(falando=True, inicio_fala=time.time())
        _parar.clear()
        try:
            motor = motor_ativo()
            if motor == "piper" and iris_pronta() and _tocar_iris_stream(texto):
                motor = "iris"
            elif _parar.is_set():
                pass
            elif motor == "piper":
                try:
                    _falar_piper(texto)
                except Exception as e:
                    if not isinstance(e, IrisIndisponivel):
                        _estado["erro_piper"] = "Piper falhou (%s); usando a voz do Windows" % (str(e)[:60] or e.__class__.__name__)
                        _PIPER.fechar()
                    motor = "windows" if E_WINDOWS else "simulado"
                    if not _parar.is_set():
                        _falar_sapi(texto)
            else:
                _falar_sapi(texto)
            _estado["ultimo_motor"] = motor
        except Exception as e:
            _estado["erro_voz"] = "Falha ao falar (%s)" % e.__class__.__name__
        finally:
            _estado["fim_fala"] = time.time()
            _estado["falando"] = not _fila_fala.empty()


def _garantir_thread():
    global _thread_fala
    with _trava:
        if _thread_fala is None or not _thread_fala.is_alive():
            _thread_fala = threading.Thread(target=_laco_fala, daemon=True, name="rannov-fala")
            _thread_fala.start()


def falar(texto):
    texto = _limpo(texto, 900)
    if not texto:
        return False
    _anotar("fala", texto)
    _garantir_thread()
    try:
        _fila_fala.put_nowait(texto)
        _estado["falando"] = True
        return True
    except queue.Full:
        return False


def parar_fala():
    while not _fila_fala.empty():
        try:
            _fila_fala.get_nowait()
        except queue.Empty:
            break
    _parar.set()


def falando():
    return bool(_estado["falando"] or _streams[0] > 0)


def acabou_de_falar(margem=0.45):
    """True enquanto fala e logo depois (eco da caixa de som ainda chegando ao microfone)."""
    return falando() or time.time() - _estado["fim_fala"] < margem


def estado_voz():
    motor = motor_ativo()
    aviso = ""
    if _cfg_fala["motor"] == "piper" and motor != "piper":
        if not piper_instalado():
            aviso = "Piper não instalado (falta piper\\piper.exe); usando a voz do Windows."
        elif not vozes_piper():
            aviso = "Nenhuma voz do Piper em piper\\vozes; usando a voz do Windows."
        elif _estado["erro_piper"]:
            aviso = _estado["erro_piper"]
    if motor == "piper":
        nome = _voz_piper_escolhida()
    else:
        nome = _estado["voz"] or ("voz padrão do Windows" if E_WINDOWS else None)
    return {"falando": falando(), "motor_escolhido": _cfg_fala["motor"], "motor_ativo": motor, "voz": nome,
            "velocidade": _cfg_fala["velocidade"], "vozes_piper": vozes_piper(), "piper_instalado": piper_instalado(),
            "aviso": aviso, "erro": _estado["erro_voz"], "ultimo_motor": _estado["ultimo_motor"],
            "tts_disponivel": motor == "piper" or (E_WINDOWS and not _estado["erro_voz"])}


def esperar_fim_fala(limite=60):
    fim = time.time() + limite
    while falando() and time.time() < fim:
        time.sleep(0.05)


# ---------------------------------------------------------------- v9: fala em streaming
_FIM_FRASE = re.compile(r"[.!?…;:](?=\s)|\n")


class FalaStream:
    """Recebe a resposta aos pedaços (enviar), fala cada frase completa assim que chega.

    Com o Piper: enquanto uma frase toca, a próxima já está sendo gerada. parar() cala na hora.
    Atributos úteis: primeiro_som (hora do 1º áudio), falado (frases que chegaram a tocar), motor."""

    def __init__(self, ao_primeiro_som=None):
        self.buf = ""
        self.frases = queue.Queue()
        self.prontas = queue.Queue(maxsize=3)
        self.parado = threading.Event()
        self.acabou = threading.Event()
        self.falado = []
        self.primeiro_som = None
        self.ao_primeiro_som = ao_primeiro_som
        self.motor = motor_ativo()
        _parar.clear()
        _streams[0] += 1
        _estado["inicio_fala"] = time.time()
        self._t_tocar = threading.Thread(target=self._tocar, daemon=True, name="rannov-fala-stream")
        if self.motor == "piper":
            threading.Thread(target=self._gerar, daemon=True, name="rannov-fala-gera").start()
        self._t_tocar.start()

    # ---- texto
    def enviar(self, pedaco):
        if self.parado.is_set():
            return
        self.buf += str(pedaco)
        while True:
            m = _FIM_FRASE.search(self.buf)
            if not m:
                # frase longa sem ponto: começa a falar na última vírgula (não deixa o usuário esperando)
                if len(self.buf) > 140 and "," in self.buf[60:]:
                    i = self.buf.rindex(",") + 1
                    self._frase(self.buf[:i]); self.buf = self.buf[i:]
                break
            self._frase(self.buf[:m.end()]); self.buf = self.buf[m.end():]

    def _frase(self, f):
        f = " ".join(f.split())
        if any(c.isalnum() for c in f):
            self.frases.put(f)

    def terminar(self):
        self._frase(self.buf); self.buf = ""
        self.frases.put(None)

    def parar(self):
        """Cala agora (interrupção). Seguro chamar mais de uma vez."""
        self.parado.set()
        _parar.set()
        parar_voz_iris()
        if E_WINDOWS:
            try:
                import winsound
                winsound.PlaySound(None, 0)
            except Exception:
                pass
        self.frases.put(None)

    def esperar(self, limite=120):
        return self.acabou.wait(limite)

    # ---- geração (Piper) e reprodução
    def _gerar(self):
        while True:
            f = self.frases.get()
            if f is None or self.parado.is_set():
                self.prontas.put(None)
                return
            if iris_pronta():
                self.prontas.put((f, "IRIS"))
                continue
            try:
                wav = _PIPER.sintetizar(_texto_falado(f))
            except Exception as e:
                if not isinstance(e, IrisIndisponivel):
                    _estado["erro_piper"] = "Piper falhou (%s); usando a voz do Windows" % (str(e)[:60] or e.__class__.__name__)
                    _PIPER.fechar()
                wav = None
            self.prontas.put((f, wav))

    def _proxima(self):
        if self.motor == "piper":
            volta = getattr(self, "_devolver", None)
            if volta is not None:
                self._devolver = None
                return volta
            return self.prontas.get()
        f = self.frases.get()
        return None if f is None else (f, None)

    def _tocar(self):
        try:
            while True:
                item = self._proxima()
                if item is None:
                    break
                f, wav = item
                if self.parado.is_set() or _parar.is_set():
                    self.parado.set()
                    if wav:
                        try:
                            os.remove(wav)
                        except OSError:
                            pass
                    continue
                if self.primeiro_som is None:
                    self.primeiro_som = time.time()
                    if self.ao_primeiro_som:
                        try:
                            self.ao_primeiro_som(self.primeiro_som)
                        except Exception:
                            pass
                if wav == "IRIS":
                    # junta as frases que já estão prontas (mesmo idioma) numa fala só: sem pausa entre elas
                    fim_depois = False
                    while True:
                        try:
                            prox = self.prontas.get_nowait()
                        except queue.Empty:
                            break
                        if prox is None:
                            fim_depois = True
                            break
                        if prox[1] == "IRIS" and _idioma(prox[0]) == _idioma(f) and len(f) < 400:
                            f = f + " " + prox[0]
                        else:
                            self._devolver = prox
                            break
                    self.falado.append(f)
                    _anotar("fala-stream", f)
                    if not _tocar_iris_stream(f) and not (self.parado.is_set() or _parar.is_set()):
                        _anotar("iris-caiu", "%s | %s" % (_iris.get("ultimo_erro"), f[:80]))
                        _log_queda(f)
                        falar(f)                                  # voz da Íris caiu: Windows assume esta frase
                        while _estado["falando"] and not self.parado.is_set():
                            time.sleep(0.03)
                    if _parar.is_set():
                        self.parado.set()
                    if fim_depois:
                        break
                    continue
                self.falado.append(f)
                _anotar("fala-stream", f)
                if wav:
                    _estado["ultimo_motor"] = "piper"
                    _tocar_wav(wav)
                else:
                    # voz do Windows: pela fila da v8 (o objeto SAPI/COM vive na thread dela)
                    falar(f)
                    while _estado["falando"] and not self.parado.is_set():
                        time.sleep(0.03)
                if _parar.is_set():
                    self.parado.set()
        except Exception as e:
            _estado["erro_voz"] = "Falha ao falar (%s)" % e.__class__.__name__
        finally:
            _estado["fim_fala"] = time.time()
            _streams[0] = max(0, _streams[0] - 1)
            self.acabou.set()

    def texto_falado(self):
        return " ".join(self.falado)
