"""Verificação de voz do dono (quem está falando) — RANNOV CONTROL v12. 100% local, no PC.

  * Modelo: WeSpeaker ResNet34 (ONNX, licença Apache-2.0) rodando no onnxruntime que a escuta fluida já usa
    (nenhum pacote novo). Arquivo: modelos\\voz-locutor\\wespeaker_en_voxceleb_resnet34.onnx (baixar; ver LEIA-ME).
  * Cadastro (~30 s): o painel pede, o microfone do PC grava, ficam só os trechos com voz, e o servidor guarda
    SÓ a "impressão" da voz (256 números) em dados/locutor.json. O áudio não é gravado em disco.
  * Na ativação ("Ei, Íris"), compara a voz com a impressão (cosseno). Abaixo do limite = ignora a ativação.
  * NÃO é fator de segurança: serve para a Íris não acordar com a TV ou outra pessoa. Ações destrutivas
    continuam com as travas de sempre (botão de segurar, confirmação falada, log).
"""
import json
import os
import threading
import time

import numpy as np

from server.configuracao import _ler_json, _gravar_json
from server.plataforma import PASTA_DADOS, PASTA_PROJETO
from server.registro import registrar

ARQUIVO = os.path.join(PASTA_DADOS, "locutor.json")
MODELO_PADRAO = os.path.join("modelos", "voz-locutor", "wespeaker_en_voxceleb_resnet34.onnx")
TAXA = 16000
SEG_CADASTRO = 30
MIN_FALA_S = 10                       # ideal: 10 s de fala no cadastro
MIN_FALA_ACEITA_S = 6                 # v12.1: de 6 a 10 s aceita, com aviso para regravar depois
VAD_LIGA, VAD_DESLIGA = 0.5, 0.35     # v12.1: histerese igual à da escuta fluida
NIVEL_BAIXO = 0.01                    # v12.1: pico de fala (p90 do RMS) abaixo disso = microfone baixo
QUADRO = 512                          # 32 ms a 16 kHz (o Silero VAD usa esse tamanho)
JANELA_S = 3.0
LIMIAR_PADRAO = 0.50                   # medido no box: dono 0,8; outra voz 0,36–0,54 (frases curtas). Ajustável no painel
_trava = threading.RLock()
_sessao = {"s": None, "caminho": None}
_grav = {"ativo": False, "inicio": 0.0, "fim": 0.0, "quadros": [], "falas": 0, "erro": None, "resultado": None, "fonte": None,
         "em_voz": False, "nivel": 0.0, "nivel_pico": 0.0, "energias": [], "detector": None}


class LocutorErro(Exception):
    def __init__(self, mensagem):
        super().__init__(mensagem)
        self.mensagem = mensagem


# ---------------------------------------------------------------- fbank (compatível com o Kaldi, só numpy)
def _mel(n_fft=512, n_mels=80, sr=TAXA, fmin=20.0, fmax=None):
    fmax = fmax or sr / 2
    mel = lambda f: 1127.0 * np.log(1 + f / 700.0)
    m_min, m_max = mel(fmin), mel(fmax)
    pontos = np.linspace(m_min, m_max, n_mels + 2)
    freqs = np.arange(n_fft // 2 + 1) * sr / n_fft
    mf = mel(freqs)
    banco = np.zeros((n_mels, n_fft // 2 + 1), np.float32)
    for i in range(n_mels):
        esq, cen, dir_ = pontos[i], pontos[i + 1], pontos[i + 2]
        sobe = (mf - esq) / (cen - esq)
        desce = (dir_ - mf) / (dir_ - cen)
        banco[i] = np.maximum(0, np.minimum(sobe, desce))
    return banco


_BANCO = _mel()
_JANELA = (0.5 - 0.5 * np.cos(2 * np.pi * np.arange(400) / 399)) ** 0.85     # janela "povey"


def fbank(audio):
    """audio float32 (-1..1) 16 kHz -> (T, 80) log-mel, com média subtraída (CMN)."""
    x = np.asarray(audio, np.float32) * 32768.0
    if len(x) < 400:
        raise LocutorErro("áudio curto demais")
    n = 1 + (len(x) - 400) // 160
    idx = np.arange(400)[None, :] + 160 * np.arange(n)[:, None]
    q = x[idx].astype(np.float64)
    q = q - q.mean(axis=1, keepdims=True)
    q = np.concatenate([q[:, :1], q[:, 1:] - 0.97 * q[:, :-1]], axis=1)
    q = q * _JANELA
    esp = np.abs(np.fft.rfft(q, n=512)) ** 2
    f = np.log(np.maximum(esp @ _BANCO.T.astype(np.float64), np.finfo(np.float32).eps)).astype(np.float32)
    return f - f.mean(axis=0, keepdims=True)


# ---------------------------------------------------------------- modelo
def caminho_modelo():
    try:
        from server import voz
        c = voz.ler_cfg().get("modelo_locutor") or MODELO_PADRAO
    except Exception:
        c = MODELO_PADRAO
    c = os.environ.get("RANNOV_MODELO_LOCUTOR") or c
    return c if os.path.isabs(c) else os.path.join(PASTA_PROJETO, c)


def modelo_ok():
    return os.path.isfile(caminho_modelo())


def _sess():
    c = caminho_modelo()
    with _trava:
        if _sessao["s"] is None or _sessao["caminho"] != c:
            if not os.path.isfile(c):
                raise LocutorErro("modelo de voz não encontrado (%s)" % os.path.relpath(c, PASTA_PROJETO))
            try:
                import onnxruntime as ort
            except ImportError:
                raise LocutorErro("onnxruntime não instalado")
            op = ort.SessionOptions()
            op.intra_op_num_threads = 2
            _sessao.update(s=ort.InferenceSession(c, op, providers=["CPUExecutionProvider"]), caminho=c)
        return _sessao["s"]


def impressao(audio):
    """Embedding normalizado (256) de um trecho de fala."""
    f = fbank(audio)
    s = _sess()
    e = s.run(None, {s.get_inputs()[0].name: f[None, :, :]})[0][0].astype(np.float32)
    return e / (np.linalg.norm(e) + 1e-9)


def impressao_media(audio):
    """Média das impressões em janelas de 3 s (com 50% de sobreposição)."""
    a = np.asarray(audio, np.float32)
    passo, jan = int(JANELA_S * TAXA / 2), int(JANELA_S * TAXA)
    trechos = [a[i:i + jan] for i in range(0, max(1, len(a) - jan + 1), passo)] or [a]
    es = np.stack([impressao(t) for t in trechos if len(t) >= TAXA])
    m = es.mean(axis=0)
    return m / (np.linalg.norm(m) + 1e-9), es


# ---------------------------------------------------------------- cadastro
def _cfg():
    d = _ler_json(ARQUIVO) or {}
    return d


def inscrito():
    d = _cfg()
    return isinstance(d.get("impressao"), list) and len(d["impressao"]) == 256


def ligado():
    d = _cfg()
    return inscrito() and d.get("ligado") is True


def limiar():
    v = _cfg().get("limiar")
    return float(v) if isinstance(v, (int, float)) and 0.1 <= v <= 0.95 else LIMIAR_PADRAO


def ajustar(ligado_=None, limiar_=None):
    with _trava:
        d = _cfg()
        if ligado_ is not None:
            if not isinstance(ligado_, bool):
                raise LocutorErro("ligado: true/false")
            if ligado_ and not inscrito():
                raise LocutorErro("grave sua voz primeiro")
            d["ligado"] = ligado_
        if limiar_ is not None:
            if isinstance(limiar_, bool) or not isinstance(limiar_, (int, float)) or not 0.1 <= limiar_ <= 0.95:
                raise LocutorErro("limite de 0,10 a 0,95")
            d["limiar"] = round(float(limiar_), 2)
        _gravar_json(ARQUIVO, d)
    return estado()


def apagar():
    with _trava:
        d = _cfg()
        for k in ("impressao", "cadastrado", "segundos_fala", "consistencia", "aviso", "nivel_mic"):
            d.pop(k, None)
        d["ligado"] = False
        _gravar_json(ARQUIVO, d)
    registrar("locutor_apagado", "", "impressão da voz apagada")
    return estado()


def _fmt(v):
    return ("%.3f" % v).replace(".", ",")


def nivel_medido(energias):
    """Nível REAL da fala: percentil 90 do volume (RMS) dos quadros de 32 ms gravados. None sem dados."""
    e = np.asarray(energias, np.float32)
    return float(np.percentile(e, 90)) if len(e) else None


def dica_nivel(nivel):
    if nivel is not None and nivel < NIVEL_BAIXO:
        return (" Microfone baixo (nível %s; o bom é acima de %s): aumente o volume de entrada do microfone no Windows "
                "(Configurações > Sistema > Som > Entrada) ou fale mais perto." % (_fmt(nivel), _fmt(NIVEL_BAIXO)))
    return ""


def cadastrar(audio_fala, segundos_total=None, nivel=None, detector=None):
    """Recebe SÓ a fala (silêncios já tirados) e guarda a impressão média. Devolve o estado.
    v12.1: 6 a 10 s aceita com aviso; abaixo de 6 s recusa, dizendo o nível real do microfone (se medido)."""
    a = np.asarray(audio_fala, np.float32)
    seg = len(a) / TAXA
    if seg < MIN_FALA_ACEITA_S:
        raise LocutorErro("pouca fala: %.0f s (precisa de pelo menos %d s; o ideal é %d s). Leia o texto em voz alta, sem pausas longas.%s"
                          % (seg, MIN_FALA_ACEITA_S, MIN_FALA_S, dica_nivel(nivel)))
    aviso = None
    if seg < MIN_FALA_S:
        aviso = "cadastro com pouca fala (%.0f s; o ideal é %d s): funciona, mas regrave depois para ficar mais preciso." % (seg, MIN_FALA_S)
    m, es = impressao_media(a)
    consist = float(np.mean(es @ m))
    with _trava:
        d = _cfg()
        d.update(impressao=[round(float(v), 6) for v in m], cadastrado=time.time(), segundos_fala=round(seg, 1),
                 consistencia=round(consist, 3))
        if nivel is not None:
            d["nivel_mic"] = round(float(nivel), 4)
        d["aviso"] = aviso
        d.setdefault("ligado", False)
        d.setdefault("limiar", LIMIAR_PADRAO)
        _gravar_json(ARQUIVO, d)
    registrar("locutor_cadastrado", "", ("%.0f s de fala; consistência %.2f%s%s (o áudio não foi guardado)%s" % (
        seg, consist, "; nível %s" % _fmt(nivel) if nivel is not None else "", "; detector %s" % detector if detector else "",
        "; AVISO: " + aviso if aviso else ""))[:300], "ok" if not aviso else "ok (pouca fala)")
    return estado()


def comparar(audio):
    """Nota (cosseno -1..1) da voz deste trecho contra a cadastrada. LocutorErro se não der."""
    d = _cfg()
    if not inscrito():
        raise LocutorErro("voz não cadastrada")
    ref = np.asarray(d["impressao"], np.float32)
    a = np.asarray(audio, np.float32)
    if len(a) > 6 * TAXA:
        a = a[:6 * TAXA]
    if len(a) < int(0.8 * TAXA):
        raise LocutorErro("trecho curto demais para conferir a voz")
    e = impressao(a)
    return float(e @ ref)


def verificar(audio):
    """(aceito, nota ou None, motivo). Desligado/sem cadastro = sempre aceito."""
    if not ligado():
        return True, None, "verificação desligada"
    try:
        nota = comparar(audio)
    except LocutorErro as e:
        return True, None, "não deu para conferir (%s)" % e.mensagem
    lim = limiar()
    return nota >= lim, round(nota, 3), ("voz reconhecida" if nota >= lim else "voz diferente da cadastrada")


# ---------------------------------------------------------------- gravação pelo microfone do PC
def iniciar_gravacao(segundos=SEG_CADASTRO):
    if not modelo_ok():
        raise LocutorErro("modelo de voz não encontrado: baixe o arquivo (veja o LEIA-ME, parte VERIFICAÇÃO DE VOZ)")
    with _trava:
        if _grav["ativo"]:
            raise LocutorErro("já está gravando")
        _grav.update(ativo=True, inicio=time.time(), fim=time.time() + segundos, quadros=[], falas=0, erro=None, resultado=None, fonte=None,
                     em_voz=False, nivel=0.0, nivel_pico=0.0, energias=[], detector=None)
    _gancho_escuta(True)
    threading.Thread(target=_vigiar, args=(segundos,), daemon=True, name="rannov-locutor").start()
    registrar("locutor_gravacao", "", "gravando %d s no microfone do PC" % segundos)
    return estado_gravacao()


def _gancho_escuta(ligar):
    """Liga/desliga o envio de quadros pela escuta fluida (se ela estiver rodando)."""
    try:
        import sys
        vf = sys.modules.get("server.voz_fluida")
        if vf is not None:
            vf._locutor_grava[0] = bool(ligar)
    except Exception:
        pass


def _medir(x):
    """Atualiza o nível ao vivo (para a barra do painel). Chamar com _trava."""
    r = float(np.sqrt(np.mean(np.asarray(x, np.float32) ** 2))) if len(x) else 0.0
    _grav["energias"].append(r)
    _grav["nivel"] = 0.7 * _grav["nivel"] + 0.3 * r
    _grav["nivel_pico"] = max(_grav["nivel_pico"] * 0.97, r)
    return r


def _eh_voz(p):
    """Histerese: começa com p >= 0,5 e continua enquanto p >= 0,35. Chamar com _trava."""
    em = _grav["em_voz"]
    voz = p >= VAD_LIGA or (em and p >= VAD_DESLIGA)
    _grav["em_voz"] = voz
    return voz


def alimentar(x, p):
    """Chamado pela escuta fluida a cada quadro (32 ms): x = áudio, p = chance de voz (VAD)."""
    if not _grav["ativo"]:
        return
    with _trava:
        if _grav["fonte"] not in (None, "escuta"):
            return
        _grav["fonte"] = "escuta"
        _grav["detector"] = "silero (escuta)"
        _medir(x)
        if _eh_voz(p):
            _grav["quadros"].append(np.asarray(x, np.float32).copy())


def _detector_vad():
    """Silero VAD próprio (estado separado do da escuta). None se não der (aí usa o volume)."""
    try:
        from server import voz
        from server.turno_fala import Vad
        c = voz.ler_cfg().get("modelo_vad") or os.path.join("modelos", "silero_vad.onnx")
        c = c if os.path.isabs(c) else os.path.join(PASTA_PROJETO, c)
        if os.environ.get("RANNOV_LOCUTOR_SEM_VAD") == "1" or not os.path.isfile(c):
            return None
        return Vad(c)
    except Exception:
        return None


def corte_energia(energias):
    """Reserva sem VAD: limite pelo ruído de fundo (percentil 10 x 3), com piso bem baixo (0,003).
    O método antigo (percentil 30 x 2,5, piso 0,01) jogava fora quase toda a fala de quem lê sem parar."""
    e = np.asarray(energias, np.float32)
    if not len(e):
        return 0.003
    return max(0.003, float(np.percentile(e, 10)) * 3.0)


def separar_fala(audio, vad=None):
    """Áudio contínuo (float32 16 kHz) -> (blocos de fala, energias, detector). Usada pelo microfone próprio e nos testes."""
    a = np.asarray(audio, np.float32)
    blocos = [a[i:i + QUADRO] for i in range(0, len(a) - QUADRO + 1, QUADRO)]
    energias = [float(np.sqrt(np.mean(b * b))) for b in blocos]
    if vad is not None:
        em, fala = False, []
        for b in blocos:
            p = vad.prob(b)
            em = p >= VAD_LIGA or (em and p >= VAD_DESLIGA)
            if em:
                fala.append(b)
        return fala, energias, "silero"
    corte = corte_energia(energias)
    return [b for b, e in zip(blocos, energias) if e >= corte], energias, "volume"


def _microfone_proprio(segundos):
    """Sem a escuta fluida ligada: abre o microfone só durante a gravação.
    v12.1: Silero VAD com histerese quadro a quadro (fala_s e nível AO VIVO para o painel); sem o VAD, volume
    com limite pelo ruído de fundo."""
    try:
        import sounddevice as sd
    except Exception:
        raise LocutorErro("sem acesso ao microfone (sounddevice) e a escuta do PC está desligada")
    try:
        from server import voz
        mic = voz.ler_cfg().get("microfone")
    except Exception:
        mic = None
    vad = _detector_vad()
    with _trava:
        _grav["detector"] = "silero" if vad is not None else "volume"
    todos = []
    with sd.InputStream(samplerate=TAXA, channels=1, dtype="float32", blocksize=QUADRO, device=mic) as st:
        fim = time.time() + segundos
        while time.time() < fim and _grav["ativo"]:
            dados, _ = st.read(QUADRO)
            x = np.asarray(dados[:, 0] if dados.ndim > 1 else dados, np.float32).copy()
            if len(x) != QUADRO:
                continue
            with _trava:
                r = _medir(x)
                if vad is not None:
                    try:
                        p = vad.prob(x)
                    except Exception:
                        vad, p = None, None
                        _grav["detector"] = "volume"
                    if p is not None and _eh_voz(p):
                        _grav["quadros"].append(x)
                else:
                    todos.append(x)
                    # ao vivo: estimativa com o ruído medido até agora
                    if r >= corte_energia(_grav["energias"]):
                        _grav["quadros"].append(x)
    with _trava:
        if vad is None and todos:
            corte = corte_energia(_grav["energias"])         # decisão final com a gravação inteira
            _grav["quadros"] = [b for b, e in zip(todos, _grav["energias"][-len(todos):]) if e >= corte]
        return list(_grav["quadros"])


def _vigiar(segundos):
    try:
        _vigiar2(segundos)
    finally:
        _gancho_escuta(False)


def _vigiar2(segundos):
    time.sleep(1.5)
    try:
        with _trava:
            usar_proprio = _grav["fonte"] is None
            if usar_proprio:
                _grav["fonte"] = "microfone"
        if usar_proprio:
            quadros = _microfone_proprio(segundos - 1.5)
        else:
            while time.time() < _grav["fim"] and _grav["ativo"]:
                time.sleep(0.2)
            with _trava:
                quadros = list(_grav["quadros"])
        if not _grav["ativo"]:
            raise LocutorErro("gravação cancelada")
        fala = np.concatenate(quadros) if quadros else np.zeros(0, np.float32)
        with _trava:
            nivel = nivel_medido(_grav["energias"])
            detector = _grav["detector"]
        r = cadastrar(fala, nivel=nivel, detector=detector)
        with _trava:
            _grav.update(ativo=False, resultado=r, quadros=[])
    except LocutorErro as e:
        with _trava:
            _grav.update(ativo=False, erro=e.mensagem, quadros=[])
        registrar("locutor_cadastrado", "", e.mensagem[:200], "falhou")
    except Exception as e:
        with _trava:
            _grav.update(ativo=False, erro="falha (%s)" % e.__class__.__name__, quadros=[])
        registrar("locutor_cadastrado", "", e.__class__.__name__, "falhou")


def cancelar_gravacao():
    with _trava:
        _grav["ativo"] = False


def estado_gravacao():
    with _trava:
        fala_s = sum(len(q) for q in _grav["quadros"]) / TAXA
        return {"gravando": _grav["ativo"], "resta_s": max(0, int(_grav["fim"] - time.time())) if _grav["ativo"] else 0,
                "fala_s": round(fala_s, 1), "erro": _grav["erro"], "concluido": _grav["resultado"] is not None, "fonte": _grav["fonte"],
                # v12.1: nível REAL do microfone agora (RMS 0..1) e o pico recente; None antes de chegar áudio
                "nivel": round(_grav["nivel"], 4) if _grav["energias"] else None,
                "nivel_pico": round(_grav["nivel_pico"], 4) if _grav["energias"] else None,
                "nivel_bom": NIVEL_BAIXO, "detector": _grav["detector"],
                "fala_min_s": MIN_FALA_ACEITA_S, "fala_ideal_s": MIN_FALA_S}


def estado():
    d = _cfg()
    return {"modelo_ok": modelo_ok(), "inscrito": inscrito(), "ligado": ligado(), "limiar": limiar(),
            "cadastrado": d.get("cadastrado"), "segundos_fala": d.get("segundos_fala"), "consistencia": d.get("consistencia"),
            "aviso": d.get("aviso") if inscrito() else None, "nivel_mic": d.get("nivel_mic") if inscrito() else None,
            "gravacao": estado_gravacao(), "modelo": os.path.relpath(caminho_modelo(), PASTA_PROJETO)}
