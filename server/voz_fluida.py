r"""ESCUTA FLUIDA do "Ei, Íris" — RANNOV CONTROL v9 (conversa tipo "modo voz" do ChatGPT).

Tudo roda NO PC (sem internet até virar texto):
  1. vosk procura só a frase "Ei, Íris" (como na v8) para COMEÇAR a conversa;
  2. Silero VAD acompanha, a cada 32 ms, se há voz humana;
  3. quando você faz uma pausa, o Smart Turn (modelo do Pipecat) avalia se você TERMINOU de falar;
     a Íris só responde depois de um silêncio mínimo (padrão 1,2 s) e, se a frase parecer
     incompleta ("…a temperatura e", "eu queria…"), espera mais (até 3 s);
  4. faster-whisper transcreve o que você disse (placa NVIDIA se der; senão o processador);
     a transcrição começa já na pausa, para não perder tempo;
  5. SÓ O TEXTO vai para a Anthropic, em STREAMING: a 1ª frase da resposta já vira voz (Piper)
     enquanto o resto ainda está chegando;
  6. INTERROMPER: se você falar por cima, ele para de falar na hora e escuta (opção
     "interromper_falando"). Uma guarda de eco compara o microfone com o som que está saindo da
     caixa, para ele não se interromper com a própria voz. Com fone de ouvido funciona melhor;
  7. depois da resposta, continua ouvindo (modo conversa) sem precisar repetir "Ei, Íris";
     v11: se a Íris terminou com uma PERGUNTA, sempre espera a resposta (mesmo com o modo conversa desligado);
  8. v11: ALARME tocando -> escuta por até 60 s SEM "Ei, Íris": "para", "desliga", "soneca",
     "mais 10 minutos" são resolvidos no PC sem IA (server/alarmes.py); outra frase vai à Íris.
As ferramentas da Íris são as mesmas do chat (server/ia.py); nada destrutivo por voz.
O áudio nunca é gravado em disco nem enviado.
"""
import json
import os
import queue
import sys
import threading
import time
from collections import deque

import numpy as np

import re
import unicodedata

from server import eco, eventos, ia, notificacao_pc
from server.plataforma import PASTA_PROJETO, E_WINDOWS
from server.registro import registrar
from server.turno_fala import QUADRO, TAXA, SmartTurn, Vad, posicao_nome, texto_incompleto, tirar_ativacao

MS_QUADRO = QUADRO * 1000 // TAXA            # 32 ms
VAD_LIGA, VAD_DESLIGA = 0.5, 0.35            # histerese: começa voz >= 0,5; silêncio < 0,35
MIN_VOZ_Q = 6                                # ~190 ms de voz para contar como fala (ignora estalos)
ESPECULAR_MS = 300                           # começa a transcrever com 0,3 s de pausa
MAX_TURNO_S = 30
INFO = {"ativo": False, "motivo": "", "stt": None, "dispositivo": None, "precisao": None, "motivo_gpu": "",
        "carga_s": None, "turnos": 0, "interrupcoes": 0, "latencia": {}, "latencias": [],
        "nivel_mic": 0.0, "nivel_t": 0.0}          # v11: nível do microfone (só um número, para o núcleo 3D reagir)
CONFIRMA_S = 0.6                             # v13.4: falou por cima -> abaixa a voz e ouve mais 0,6 s antes de decidir
PALAVRAS_PARAR = {"para", "pare", "parar", "espera", "espere", "perai", "chega", "calma", "iris", "nao", "stop", "cala",
                  "silencio", "pera", "opa", "ei", "escuta"}
_POUCO = {"e", "a", "o", "um", "uma", "de", "do", "da", "que", "aqui", "ai", "la", "eh", "ah", "hum", "uhum", "ne", "so",
          "isso", "os", "as", "no", "na", "em", "pra", "por", "com"}
ALARME_IGNORA_S = 3.5                        # v11: começo do alarme = bipes do PC; não confunde com fala
GRAMATICA_ALARME = ["para", "pare", "para o alarme", "para para", "desliga", "desliga o alarme", "pode desligar", "chega", "ok", "soneca",
                    "mais cinco minutos", "mais dez minutos", "mais quinze minutos", "mais vinte minutos", "mais trinta minutos",
                    "adiar cinco minutos", "adiar dez minutos", "adiar quinze minutos", "mais um pouco", "[unk]"]
PROMPT_ALARME = "Ei, Íris. O alarme está tocando. Para. Desliga. Chega. Soneca. Mais cinco minutos. Mais dez minutos."


def _palavras(t):
    t = unicodedata.normalize("NFD", (t or "").lower())
    t = "".join(c for c in t if unicodedata.category(c) != "Mn")
    return re.findall(r"[a-z0-9]+", t)


def interrupcao_valida(ouvido, fala_dela):
    """v13.4: o que o microfone ouviu enquanto a Íris falava é mesmo VOCÊ interrompendo?
    Sim: tem palavra de parar ("para", "espera", "Íris") ou uma frase de verdade (3+ palavras, 2+ com conteúdo)
    que NÃO é a própria fala dela voltando pela caixa. -> (bool, motivo)"""
    ps = _palavras(ouvido)
    if not ps:
        return False, "nada transcrito"
    if any(w in PALAVRAS_PARAR for w in ps):
        return True, "palavra de parar"
    conteudo = [w for w in ps if w not in _POUCO and len(w) > 1]
    if len(ps) < 3 or len(conteudo) < 2:
        return False, "fala curta demais (%r)" % ouvido
    dela = set(_palavras(fala_dela))
    if dela:
        eco_frac = sum(1 for w in conteudo if w in dela) / len(conteudo)
        if eco_frac >= 0.6:
            return False, "é a fala dela voltando (%d%% igual)" % int(eco_frac * 100)
    return True, "frase própria"


def _terminou_com_pergunta(res):
    from server.assistente import terminou_com_pergunta
    return terminou_com_pergunta(res, "voz-pc")


def _desde_inicio_da_fala(anel):
    """Áudio do anel a partir do começo da fala atual (depois da última pausa de 0,5 s), com 0,25 s antes."""
    itens = list(anel)
    pausa, inicio = 0, 0
    for i, (_, p) in enumerate(itens):
        pausa = pausa + 1 if p < VAD_DESLIGA else 0
        if pausa >= 16:
            inicio = i
    return [a for a, _ in itens[max(0, inicio - 8):]]


_DEPURAR = open(os.environ["RANNOV_DEPURAR_ECO"], "w") if os.environ.get("RANNOV_DEPURAR_ECO") else None


_locutor_grava = [False]          # v12: o painel está gravando o cadastro de voz (locutor.py liga/desliga)


def _alimentar_locutor(x, p):
    try:
        from server import locutor
        locutor.alimentar(x, p)
    except Exception:
        _locutor_grava[0] = False


class Indisponivel(Exception):
    pass


def _caminho(p):
    return p if os.path.isabs(p) else os.path.join(PASTA_PROJETO, p)


def verificar(cfg):
    """Lista do que falta para a escuta fluida (vazia = pronta). Não carrega nada pesado."""
    falta = []
    import importlib.util
    for mod, nome in (("faster_whisper", "faster-whisper"), ("onnxruntime", "onnxruntime"), ("numpy", "numpy"),
                      ("vosk", "vosk"), ("sounddevice", "sounddevice")):
        try:
            ok = mod in sys.modules or importlib.util.find_spec(mod) is not None
        except Exception:
            ok = False
        if not ok:
            falta.append("pacote " + nome)
    w = _caminho(cfg["modelo_whisper"])
    if not os.path.isfile(os.path.join(w, "model.bin")):
        falta.append("modelo Whisper em " + cfg["modelo_whisper"])
    for chave, nome in (("modelo_vad", "Silero VAD"), ("modelo_turno", "Smart Turn")):
        if not os.path.isfile(_caminho(cfg[chave])):
            falta.append("%s em %s" % (nome, cfg[chave]))
    return falta


class Modelos:
    """Carrega VAD, Smart Turn, Whisper e o vosk da frase de ativação (uma vez)."""

    def __init__(self, cfg, modelo_vosk):
        falta = verificar(cfg)
        if falta:
            raise Indisponivel("falta " + "; ".join(falta))
        import vosk
        from server.stt_whisper import Stt
        vosk.SetLogLevel(-1)
        self.vad = Vad(_caminho(cfg["modelo_vad"]))
        self.turno = SmartTurn(_caminho(cfg["modelo_turno"]))
        self.stt = Stt(_caminho(cfg["modelo_whisper"]), cfg["dispositivo_stt"])
        self.vosk = vosk.Model(modelo_vosk)
        INFO.update(stt=self.stt.info["modelo"], dispositivo=self.stt.info["dispositivo"], precisao=self.stt.info["precisao"],
                    motivo_gpu=self.stt.info["motivo"], carga_s=self.stt.info["carga_s"])


NINGUEM = "\x00"        # Turno.quadro: ninguém falou até o tempo acabar


# v12: trava contra ativação falsa
MIN_VOZ_ATIVACAO = {"baixa": 14, "media": 10, "alta": 5}     # quadros de voz (32 ms) nos últimos 3 s
POS_NOME_MAX = {"baixa": 1, "media": 2, "alta": None}       # o nome tem que estar até a palavra N (0 = primeira)


def checar_ativacao(cfg, texto, audio, midia=False, turno=None):
    """2ª checagem, com o texto do Whisper (melhor que o vosk) e a verificação de voz (se ligada).
    Devolve "" se a ativação vale, ou o motivo para descartar."""
    sens = cfg.get("sensibilidade_ativacao", "media")
    limite = POS_NOME_MAX.get(sens, 2)
    if midia and limite is not None:
        limite = min(limite, 1)                    # com vídeo/música tocando: só "Íris"/"Ei, Íris" bem no começo
    if limite is not None and str(texto or "").strip():
        pos = posicao_nome(texto)
        if pos is None:
            # O Whisper às vezes "come" o "Ei, Íris" do começo. O vosk já achou o nome no começo da fala,
            # então só descarta quando o risco de ativação falsa é maior: som tocando no PC ou sensibilidade BAIXA.
            if midia or sens == "baixa":
                return "o Whisper não ouviu o nome (ouviu: %r)" % str(texto)[:120]
            if turno is not None:
                turno.nota_nome = "whisper sem o nome; aceito pelo vosk"
        elif pos > limite:
            return "o nome não veio no começo da fala (palavra %d; ouviu: %r)" % (pos + 1, str(texto)[:120])
    try:
        from server import locutor
        if locutor.ligado():
            a = np.concatenate(audio) if audio else np.zeros(0, np.float32)
            aceito, nota, motivo = locutor.verificar(a)
            if turno is not None:
                turno.nota_voz = nota
            if not aceito:
                return "verificação de voz: " + motivo
    except Exception as e:
        if turno is not None:
            turno.nota_voz = None
        registrar("voz_locutor_erro", "microfone do PC", "%s: %s" % (e.__class__.__name__, str(e)[:120]), "ignorado")
    return ""


def voz_suficiente(anel, sens):
    """v12: "Ei, Íris" de verdade tem fala; estalo, tosse ou trecho curto de TV não."""
    return sum(1 for _, p in anel if p >= 0.5) >= MIN_VOZ_ATIVACAO.get(sens, 10)


def _checar_midia_ligado():
    """v12.1: chave do painel (lida na hora, vale sem reiniciar a escuta)."""
    try:
        from server import voz
        return bool(voz.ler_cfg().get("checar_midia_ativacao", True))
    except Exception:
        return True


def _midia_tocando():
    try:
        from server import pc_extras
        v = pc_extras.pico_saida()
        return v is not None and v > 0.08
    except Exception:
        return False


class Turno:
    """Uma fala do usuário: junta o áudio e decide quando ele terminou."""

    def __init__(self, motor, audio_inicial=None, ativacao=False, espera_inicio=None, comecou=False):
        self.m = motor
        self.cfg = motor.cfg
        self.audio = list(audio_inicial or [])
        self.ativacao = ativacao
        self.espera_inicio_q = int((espera_inicio or self.cfg["max_comando_s"]) * 1000 / MS_QUADRO)
        self.q_total = 0
        self.voz_q = MIN_VOZ_Q if comecou else 0  # quadros de voz seguidos
        self.comecou = comecou
        self.em_voz = comecou
        self.silencio_q = 0
        self.fala_q = 0
        self.t_ultima_voz = time.time()
        self.prob_fim = None
        self.esp = None                           # transcrição antecipada: {"n": quadros, "texto", "pronto": Event}
        self.inicio = time.time()
        self.stt_ms = None
        self.t_final = None
        self.texto_bruto = ""
        self.motivo_vazio = ""
        self.falso = ""                           # v12: ativação descartada na 2ª checagem (motivo)
        self.ouvido_vosk = ""
        self.midia = False                        # v12: o PC estava tocando som (vídeo/música) na ativação
        self.nota_voz = None
        self.nota_nome = ""

    def _especular(self):
        n = len(self.audio)
        snap = np.concatenate(self.audio) if self.audio else np.zeros(0, np.float32)
        esp = {"n": n, "texto": None, "pronto": threading.Event(), "ms": None, "desc": []}
        self.esp = esp

        def rodar():
            t = time.time()
            try:
                esp["texto"] = self.m.stt_transcrever(snap, esp["desc"])
            except Exception as e:
                esp["texto"] = ""
                esp["desc"].append(("", "erro na transcrição (%s)" % e.__class__.__name__))
            esp["ms"] = int((time.time() - t) * 1000)
            esp["pronto"].set()
            if self.esp is esp and esp["texto"]:
                txt = tirar_ativacao(esp["texto"]) if self.ativacao else esp["texto"]
                eventos.assistente("ouvindo", transcricao=txt)
        threading.Thread(target=rodar, daemon=True, name="rannov-stt").start()
        try:
            self.prob_fim = self.m.modelos.turno.prob_fim(snap)
        except Exception:
            self.prob_fim = None

    def quadro(self, x, p):
        """Recebe 32 ms de áudio e a chance de voz. Devolve None (continua), NINGUEM (ninguém falou a tempo) ou o texto final ("" = falou mas não deu texto)."""
        self.audio.append(x)
        self.q_total += 1
        if p >= VAD_LIGA or (self.em_voz and p >= VAD_DESLIGA):
            self.voz_q += 1
            if self.voz_q >= MIN_VOZ_Q:
                if not self.comecou:
                    self.comecou = True
                self.em_voz = True
                if self.silencio_q:
                    self.esp = None               # voltou a falar: descarta a transcrição antecipada
                    self.prob_fim = None
                self.silencio_q = 0
                self.t_ultima_voz = time.time()
            self.fala_q += 1
            return None
        self.voz_q = 0
        self.em_voz = False
        if not self.comecou:
            if self.q_total >= self.espera_inicio_q:
                return NINGUEM
            if len(self.audio) > 40:              # antes de começar, guarda só ~1,3 s (pré-fala)
                self.audio = self.audio[-40:]
            return None
        self.silencio_q += 1
        silencio_ms = self.silencio_q * MS_QUADRO
        if self.fala_q * MS_QUADRO > MAX_TURNO_S * 1000:
            return self._final(espera=True)
        if self.esp is None and silencio_ms >= ESPECULAR_MS:
            self._especular()
        limite = self.cfg["silencio_fim_ms"]
        texto = self.esp["texto"] if self.esp is not None and self.esp["pronto"].is_set() else None
        if self.prob_fim is not None and self.prob_fim < 0.5:
            limite = self.cfg["silencio_max_ms"]   # Smart Turn: não terminou
        if texto is not None:
            util = tirar_ativacao(texto) if self.ativacao else texto
            if texto_incompleto(util):
                limite = self.cfg["silencio_max_ms"]   # termina em "e", "que", "…": espera mais
            elif self.ativacao and not util.strip():
                limite = self.cfg["max_comando_s"] * 1000   # só disse "Ei, Íris": espera o pedido
        if silencio_ms < limite:
            return None
        if texto is None:
            return None                            # ainda transcrevendo: espera (sem cortar)
        return self._final()

    def _final(self, espera=False):
        self.t_final = time.time()
        if _DEPURAR:                              # só em teste (RANNOV_DEPURAR_ECO): guarda o áudio do turno
            import wave
            a = np.concatenate(self.audio) if self.audio else np.zeros(0, np.float32)
            with wave.open(_DEPURAR.name + ".turno-%d.wav" % INFO["turnos"], "wb") as w:
                w.setnchannels(1); w.setsampwidth(2); w.setframerate(TAXA)
                w.writeframes((np.clip(a, -1, 1) * 32767).astype(np.int16).tobytes())
        if espera or self.esp is None or not self.esp["pronto"].is_set():
            a = np.concatenate(self.audio) if self.audio else np.zeros(0, np.float32)
            t = time.time()
            desc = []
            texto = self.m.stt_transcrever(a, desc)
            self.stt_ms = int((time.time() - t) * 1000)
        else:
            texto = self.esp["texto"] or ""
            desc = self.esp.get("desc") or []
            self.stt_ms = self.esp["ms"]
        self.texto_bruto = texto
        if self.ativacao and self.falso == "" and not getattr(self, "_checado", False):
            self._checado = True
            motivo = checar_ativacao(self.cfg, texto, self.audio, self.midia, self)
            if motivo:
                self.falso = motivo
                return ""
        final = (tirar_ativacao(texto, qualquer_posicao=True) if self.ativacao else tirar_ativacao(texto)).strip()
        # v10: guarda o porquê, se sobrar vazio (vai para o log voz_nao_entendi)
        if not final:
            if texto.strip():
                self.motivo_vazio = "só a frase de ativação (Whisper ouviu: %r)" % texto[:120]
            elif desc:
                self.motivo_vazio = "; ".join("%s: %r" % (m, t[:80]) for t, m in desc)[:240]
            else:
                self.motivo_vazio = "Whisper não achou palavras (%.1f s de áudio)" % (len(self.audio) * MS_QUADRO / 1000)
        return final


class Motor:
    """Laço principal da escuta fluida (roda na thread da escuta do voz.py)."""

    def __init__(self, cfg, modelos, parar, ao_estado, nomes_ativacao, achar_ativacao, gramatica):
        self.cfg = cfg
        self.modelos = modelos
        self._parar = parar
        self.ao_estado = ao_estado                # função(estado, motivo) do voz.py
        self.nomes = list(nomes_ativacao)
        self.achar_ativacao = achar_ativacao
        self.gramatica = gramatica
        self.audio_q = queue.Queue(maxsize=400)
        self.trava_stt = threading.Lock()
        self.resposta = None                      # {"fala", "cancelar", "thread", "t_fim_voz", "turno"}
        self.eco_k = 1.0                          # quanto do som da caixa volta ao microfone (aprendido)
        self.barge_janela = deque(maxlen=10)
        self.resposta_anterior = None
        self._t_tocou = 0.0                       # última vez que havia som saindo na caixa
        self.mic_energia = deque(maxlen=6)        # ~200 ms
        self.prompt_stt = None                    # v11: dica para o Whisper durante o alarme
        self.eco_hist = deque(maxlen=150)         # proporções eco/caixa medidas (~5 s de fala da Íris)
        # v13.4: cancelamento de eco de verdade (server/eco.py) + confirmação antes de parar a fala dela
        self.relogio = eco.RelogioMic()
        self.aec = None
        if cfg.get("cancelar_eco", True) and eco.disponivel():
            try:
                self.aec = eco.Aec(notificacao_pc.referencia_eco)
            except Exception as e:
                registrar("voz_eco_indisponivel", "microfone do PC", "cancelador de eco não iniciou (%s)" % e.__class__.__name__, "erro")
        INFO["aec"] = self.aec is not None
        self.confirma = None                      # {"t0", "pre": [...], "audio": [...]} enquanto confere uma interrupção
        self.sem_interromper_ate = 0.0

    def stt_transcrever(self, audio, descartado=None):
        """descartado: (v10) lista que recebe (texto, motivo) do que o Whisper ouviu mas foi jogado fora."""
        with self.trava_stt:                      # um Whisper por vez
            if getattr(self, "prompt_stt", None):   # v11: alarme tocando -> ajuda o Whisper a ouvir "para"/"soneca"
                t = self._alarme_vosk(audio)          # 1º: vosk só com as frases do alarme (palavra curta: mais confiável)
                if t:
                    return t
                t = self.modelos.stt.transcrever(audio, prompt=self.prompt_stt)
            else:
                t = self.modelos.stt.transcrever(audio)
            if descartado is not None:
                descartado.extend(getattr(self.modelos.stt, "descartado", []) or [])
            return t

    # ------------------------------------------------------------ áudio
    def _cb(self, dados, frames, tempo, status):
        self.relogio.ao_callback(frames, tempo)
        try:
            self.audio_q.put_nowait(bytes(dados))
        except queue.Full:
            pass

    def _eco_ref(self):
        """Volume (RMS 0..1) do som que saiu da caixa nos últimos ~250 ms (+30 ms de folga para o atraso da placa)."""
        t = notificacao_pc.audio_tocando()
        if not t:
            return 0.0
        pcm, taxa, dt = t
        i = max(0, int((dt - 0.22) * taxa))
        j = max(0, int((dt + 0.03) * taxa))
        trecho = pcm[i * 2:j * 2]
        if len(trecho) < 200:
            return 0.0
        a = np.frombuffer(trecho[:len(trecho) // 2 * 2], dtype=np.int16).astype(np.float32) / 32768.0
        return float(np.sqrt(np.mean(a * a)))

    def _quer_interromper(self, x, p):
        """Guarda de eco simples (sem cancelador de eco): compara o volume do microfone nos últimos ~200 ms com o
        volume do que a caixa tocou no mesmo tempo. A proporção normal (eco) é aprendida sozinha; só interrompe
        quando há voz (VAD) E o microfone fica bem acima do eco esperado."""
        r = self.resposta
        if r is None or time.time() < self.sem_interromper_ate:
            return False
        self.mic_energia.append(float(np.mean(x * x)))
        rms = float(np.sqrt(np.mean(self.mic_energia)))
        tocando = notificacao_pc.audio_tocando()
        ja_falou = r["fala"] is not None and r["fala"].primeiro_som is not None
        if not ja_falou and tocando is None:
            # ainda pensando (nada saiu na caixa): fala clara = a pessoa só tinha feito uma pausa
            ok = p >= 0.6 and float(np.sqrt(np.mean(x * x))) > 0.004
        elif not self.cfg["interromper_falando"]:
            return False
        elif tocando is None:
            # entre uma frase e outra (caixa muda): depois de 0,2 s o eco já sumiu -> voz clara interrompe
            ok = time.time() - self._t_tocou > 0.2 and p >= 0.7 and rms > 0.01
        elif self.aec is not None:
            # v13.4: microfone JÁ sem o eco (AEC). Medido sem som (docs/03): eco puro não dispara; sua voz chega
            # mais fraca enquanto os dois falam, por isso o limite é mais baixo e a transcrição confirma depois.
            self._t_tocou = time.time()
            ok = tocando[2] >= 0.1 and p >= 0.4 and rms > 0.006
            if _DEPURAR:
                _DEPURAR.write("AEC %.2f p=%.2f rms=%.4f ok=%d q=%d" % (tocando[2], p, rms, ok, sum(self.barge_janela)) + chr(10))
        else:
            self._t_tocou = time.time()
            ref = self._eco_ref()
            razao = rms / ref if ref > 0.01 else 0.0
            if tocando[2] >= 0.3 and ref > 0.05 and razao < 1.5 * self.eco_k:
                # parece só eco: guarda a proporção; o limite é o "eco alto" (90% das medidas ficam abaixo)
                self.eco_hist.append(razao)
                if len(self.eco_hist) >= 15:
                    self.eco_k = min(4.0, max(0.05, float(np.percentile(self.eco_hist, 90))))
            ok = tocando[2] >= 0.1 and p >= 0.7 and rms > 0.01 and (ref <= 0.01 or razao > 2.2 * self.eco_k)
            if _DEPURAR:
                _DEPURAR.write("%.2f p=%.2f rms=%.4f ref=%.4f r=%.2f k=%.2f ok=%d q=%d\n" % (tocando[2], p, rms, ref, razao, self.eco_k, ok, sum(self.barge_janela)))
        self.barge_janela.append(1 if ok else 0)
        if tocando is not None:
            # v13.4: falando por cima dela: com o AEC, 5 de 10 quadros (a transcrição confirma); sem, 8 de 10 (~0,3 s)
            return sum(self.barge_janela) >= (5 if self.aec is not None else 8)
        return sum(list(self.barge_janela)[-7:]) >= 5   # pausa/pensando: 5 dos últimos 7 quadros (~0,2 s)

    # ------------------------------------------------------------ resposta (outra thread)
    def _responder(self, texto, turno):
        cancelar = threading.Event()
        t_fim_voz = turno.t_ultima_voz
        r = {"cancelar": cancelar, "fala": None, "turno": turno, "t_fim_voz": t_fim_voz, "texto": texto,
             "interrompida": False, "pronto": threading.Event()}
        anterior = self.resposta_anterior
        notificacao_pc.restaurar_voz()
        self.confirma = None
        self.resposta = r
        self.resposta_anterior = r
        self.barge_janela.clear()

        def rodar():
            if anterior is not None and anterior.get("thread") is not None:
                anterior["thread"].join(8)          # a resposta interrompida termina de se arrumar no histórico
            lat = {"fim_turno_ms": int(((turno.t_final or time.time()) - t_fim_voz) * 1000), "stt_ms": turno.stt_ms,
                   "texto_pronto_ms": int((time.time() - t_fim_voz) * 1000)}
            t_ia = time.time()
            primeiro = {}
            ultimo_evt = [0.0]
            resposta_txt = []
            r["resposta_txt"] = resposta_txt

            def ao_som(t):
                lat["fim_fala_ate_som_ms"] = int((t - t_fim_voz) * 1000)
                if "t" in primeiro:
                    lat["tts_1o_som_ms"] = int((t - primeiro["t"]) * 1000)
                eventos.assistente("falando", resposta="".join(resposta_txt))

            fala = None
            if self.cfg["falar_respostas_pc"]:
                fala = notificacao_pc.FalaStream(ao_primeiro_som=ao_som)
                r["fala"] = fala

            def ao_texto(p):
                if "t" not in primeiro:
                    primeiro["t"] = time.time()
                    lat["ia_1o_texto_ms"] = int((primeiro["t"] - t_ia) * 1000)
                resposta_txt.append(p)
                if fala is not None:
                    fala.enviar(p)
                if time.time() - ultimo_evt[0] > 0.3 and (fala is None or fala.primeiro_som):
                    ultimo_evt[0] = time.time()
                    eventos.assistente("falando", resposta="".join(resposta_txt))
            eventos.assistente("pensando", origem="voz-pc", transcricao=texto, resposta="")
            try:
                res = ia.conversar("voz-pc", texto, origem="voz-pc", contexto={"ip": "microfone do PC"},
                                   registrar=lambda a, d, rr="ok": registrar(a, "microfone do PC", d, rr),
                                   ao_estado=lambda e: None, ao_texto=ao_texto, cancelar=cancelar)
                r["res"] = res
                if fala is not None:
                    fala.terminar()
                    while not fala.esperar(0.1):
                        if cancelar.is_set():
                            fala.parar()
                if cancelar.is_set():
                    if r.get("continuou"):
                        ia.descartar_ultima_troca("voz-pc")      # vai junto com a continuação
                    else:
                        ia.ajustar_ultima_resposta("voz-pc", fala.texto_falado() if fala is not None else "")
                if not cancelar.is_set():
                    eventos.assistente("falando", resposta="".join(resposta_txt).strip() or res.get("resposta", ""))
            except ia.IAErro as e:
                if fala is not None:
                    fala.parar()
                if cancelar.is_set():
                    return                                 # já interrompida: a pessoa está falando de novo
                eventos.assistente("erro", erro=e.mensagem)
                if self.cfg["falar_respostas_pc"]:
                    notificacao_pc.falar(e.mensagem)
                    notificacao_pc.esperar_fim_fala(20)
                r["erro"] = True
            except Exception as e:
                if fala is not None:
                    fala.parar()
                eventos.assistente("erro", erro="Falha na resposta (%s)" % e.__class__.__name__)
                r["erro"] = True
            finally:
                if fala is not None and not fala.acabou.is_set():
                    fala.parar()
                    fala.esperar(2)
                if lat.get("fim_fala_ate_som_ms") is not None and not r["interrompida"]:
                    INFO["latencia"] = lat
                    INFO["latencias"] = (INFO["latencias"] + [lat["fim_fala_ate_som_ms"]])[-10:]
                r["pronto"].set()
        r["thread"] = threading.Thread(target=rodar, daemon=True, name="rannov-voz-resposta")
        r["thread"].start()

    def _interromper(self):
        r = self.resposta
        if r is None:
            return
        r["interrompida"] = True
        r["cancelar"].set()
        if r["fala"] is not None:
            r["fala"].parar()
        INFO["interrupcoes"] += 1
        registrar("voz_interrupcao", "microfone do PC", "usuário falou por cima" if notificacao_pc.audio_tocando() or (r["fala"] and r["fala"].primeiro_som)
                  else "usuário continuou falando")

    # ------------------------------------------------------------ laço
    def rodar(self, sd, nome_mic_cb=None):
        import vosk
        rec = vosk.KaldiRecognizer(self.modelos.vosk, TAXA, json.dumps(self.gramatica))
        vad = self.modelos.vad
        anel = deque(maxlen=int(3.0 * 1000 / MS_QUADRO))      # últimos 3 s (pré-fala da ativação)
        estado = "aguardando"
        turno = None
        sobra = b""
        vosk_buf = []
        anterior_vosk = ["", 0.0]
        ultima_atividade = 0.0
        fim_fala_t = 0.0
        modo_alarme = False                      # v11: escutando "para"/"soneca" sem a frase de ativação
        alarme_ate = alarme_inicio = chk_alarme = 0.0
        alarmes_vistos = set()
        checkins_vistos = set()
        stream = sd.RawInputStream(samplerate=TAXA, blocksize=QUADRO, dtype="int16", channels=1, callback=self._cb,
                                   device=self.cfg["microfone"])
        if nome_mic_cb:
            nome_mic_cb(stream)
        INFO.update(ativo=True, motivo="")
        with stream:
            self.ao_estado("aguardando")
            while not self._parar.is_set():
                try:
                    bloco = sobra + self.audio_q.get(timeout=0.5)
                except queue.Empty:
                    bloco = sobra
                    if not bloco:
                        continue
                n = len(bloco) // (QUADRO * 2)
                sobra = bloco[n * QUADRO * 2:]
                for k in range(n):
                    b = bloco[k * QUADRO * 2:(k + 1) * QUADRO * 2]
                    x = np.frombuffer(b, dtype=np.int16).astype(np.float32) / 32768.0
                    t_q = self.relogio.hora_do_proximo(QUADRO)
                    if self.aec is not None:
                        x = self.aec.limpar(x, t_q)          # v13.4: tira a voz da Íris que volta pela caixa
                    p = vad.prob(x)
                    anel.append((x, p))
                    if _locutor_grava[0]:
                        _alimentar_locutor(x, p)
                    INFO["nivel_mic"] = 0.7 * INFO["nivel_mic"] + 0.3 * float(np.sqrt(np.mean(x * x)))
                    INFO["nivel_t"] = time.time()
                    r = self.resposta
                    # ---------------- respondendo: só escuta para interromper
                    if r is not None:
                        if r["pronto"].is_set():
                            if self.confirma is not None:
                                self.confirma = None
                                notificacao_pc.restaurar_voz()
                            self.resposta = None
                            fim_fala_t = time.time()
                            ultima_atividade = time.time()
                            res_ia = r.get("res") or {}
                            pergunta = _terminou_com_pergunta(res_ia)
                            modo_alarme = False
                            self.prompt_stt = None
                            if res_ia.get("encerrar") and not r.get("erro"):
                                self._fim_conversa("a Íris encerrou (%s)" % (res_ia.get("encerrar_motivo") or "conversa_encerrar"))
                            if (r.get("erro") or str(res_ia.get("local") or "").startswith("alarme") or res_ia.get("encerrar")
                                    or not (self.cfg["modo_conversa"] or pergunta)):
                                estado = "aguardando"
                                rec.Reset()
                                self.ao_estado("aguardando")
                                eventos.assistente("inativo")
                            else:
                                # v11: terminou com pergunta -> espera mais (mínimo 12 s) a resposta, sem "Ei, Íris"
                                estado = "conversa"
                                turno = Turno(self, espera_inicio=max(self.cfg["conversa_s"], 12) if pergunta else self.cfg["conversa_s"])
                                self.ao_estado("conversa")
                                eventos.assistente("ouvindo", origem="voz-pc", transcricao="", continuacao=True)
                            continue
                        if self.confirma is not None:
                            # v13.4: voz abaixada, ouvindo o resto antes de decidir se foi você ou o eco
                            self.confirma["audio"].append(x)
                            if time.time() - self.confirma["t0"] < CONFIRMA_S:
                                continue
                            c, self.confirma = self.confirma, None
                            desc = []
                            try:
                                ouvido = self.stt_transcrever(np.concatenate(c["pre"] + c["audio"]), desc)
                            except Exception:
                                ouvido = ""
                            fala_dela = "".join(r.get("resposta_txt") or [])
                            valida, motivo = interrupcao_valida(ouvido, fala_dela)
                            if not valida:
                                notificacao_pc.restaurar_voz()
                                self.barge_janela.clear()
                                self.sem_interromper_ate = time.time() + 0.8
                                registrar("voz_eco_ignorado", "microfone do PC", "não parei de falar: %s; ouvido: %r%s" % (
                                    motivo, (ouvido or "")[:80], "; eco reduzido %s dB" % self.aec.reducao_db() if self.aec else ""), "ignorado")
                                continue
                            r["continuou"] = False
                            self._interromper()
                            notificacao_pc.restaurar_voz()
                            self.resposta = None
                            self.barge_janela.clear()
                            turno = Turno(self, audio_inicial=c["pre"] + c["audio"], comecou=True)
                            estado = "ouvindo"
                            self.ao_estado("ocupada")
                            eventos.assistente("ouvindo", origem="voz-pc", transcricao=ouvido or "", continuacao=False)
                            continue
                        if self._quer_interromper(x, p):
                            continuou = not (r["fala"] and r["fala"].primeiro_som)
                            if not continuou and self.cfg.get("confirmar_interrupcao", True):
                                # v13.4: falou por cima -> abaixa a voz dela e confere (transcrição) antes de parar
                                notificacao_pc.abaixar_voz(0.3)
                                self.confirma = {"t0": time.time(), "pre": [a for a, _ in list(anel)[-14:]], "audio": []}
                                continue
                            # o que a pessoa já tinha começado a dizer: na pausa, ~0,8 s; falando por cima,
                            # só ~0,45 s (antes disso o microfone tem principalmente o eco da Íris)
                            pre = [a for a, _ in list(anel)[-(25 if continuou else 14):]]
                            r["continuou"] = continuou
                            self._interromper()
                            self.resposta = None                  # a thread antiga termina sozinha
                            self.barge_janela.clear()
                            if _DEPURAR:
                                _DEPURAR.write("INTERROMPEU continuou=%s audio_antigo=%d\n" % (continuou, len(r["turno"].audio)))
                            if continuou:
                                # a pessoa só tinha feito uma pausa: junta com o que ela já tinha dito
                                antigo = r["turno"]
                                turno = Turno(self, audio_inicial=antigo.audio + pre, ativacao=antigo.ativacao, comecou=True)
                            else:
                                turno = Turno(self, audio_inicial=pre, comecou=True)
                            estado = "ouvindo"
                            self.ao_estado("ocupada")
                            eventos.assistente("ouvindo", origem="voz-pc", transcricao="", continuacao=False)
                        continue
                    # ---------------- esperando "Ei, Íris"
                    if estado == "aguardando" and time.time() - chk_alarme > 1.0:
                        chk_alarme = time.time()
                        j = self._janela_alarme(alarmes_vistos)
                        if j is not None:
                            # v11: alarme tocando -> escuta sem "Ei, Íris" enquanto toca (até 60 s)
                            modo_alarme, alarme_inicio, alarme_ate = True, time.time(), time.time() + j[1]
                            self.prompt_stt = PROMPT_ALARME
                            estado = "alarme"
                            vosk_buf = []
                            rec.Reset()
                            turno = Turno(self, espera_inicio=j[1])
                            self.ao_estado("conversa")
                            registrar("voz_alarme_ouvindo", "microfone do PC", "escutando 'para'/'soneca' sem a frase de ativação por %d s" % j[1])
                            continue
                        jc = self._janela_checkin(checkins_vistos)
                        if jc:
                            # v12: a Íris acabou de puxar assunto ("bebeu água?"): escuta a resposta sem "Ei, Íris"
                            estado = "conversa"
                            fim_fala_t = time.time()
                            vosk_buf = []
                            rec.Reset()
                            turno = Turno(self, espera_inicio=jc)
                            self.ao_estado("conversa")
                            eventos.assistente("ouvindo", origem="voz-pc", transcricao="", continuacao=True)
                            registrar("voz_checkin_ouvindo", "microfone do PC", "escutando a resposta do check-in por %d s sem a frase de ativação" % jc)
                            continue
                    if estado == "aguardando":
                        vosk_buf.append(b)
                        if len(vosk_buf) < 3:
                            continue
                        dados = b"".join(vosk_buf); vosk_buf = []
                        if rec.AcceptWaveform(dados):
                            ouvido = json.loads(rec.Result()).get("text", "")
                            final = True
                        else:
                            ouvido = json.loads(rec.PartialResult()).get("partial", "")
                            final = False
                        # o vosk às vezes corta "ei | luther" em dois pedaços: junta com o pedaço anterior (até 2 s)
                        atual = ouvido
                        if ouvido and anterior_vosk[0] and time.time() - anterior_vosk[1] < 2.0:
                            ouvido = anterior_vosk[0] + " " + ouvido
                        if final and atual and atual != "[unk]":
                            anterior_vosk[:] = [atual, time.time()]
                        if _DEPURAR and ouvido:
                            _DEPURAR.write("VOSK: %s\n" % ouvido)
                        if self.achar_ativacao(ouvido) is None:
                            continue
                        rec.Reset()
                        anterior_vosk[:] = ["", 0.0]
                        sens = self.cfg.get("sensibilidade_ativacao", "media")
                        if not voz_suficiente(anel, sens):
                            # v12: ruído curto / estalo que o vosk leu como "luther"
                            registrar("voz_ativacao_descartada", "microfone do PC",
                                      "pouca fala para ser 'Ei, Íris' (vosk ouviu: %r; sensibilidade=%s)" % (ouvido[:80], sens), "ignorado")
                            continue
                        self.ao_estado("ocupada")
                        self._ao_ativar(ouvido)
                        turno = Turno(self, audio_inicial=_desde_inicio_da_fala(anel), ativacao=True, comecou=True)
                        turno.ouvido_vosk = ouvido
                        turno.midia = _midia_tocando() if _checar_midia_ligado() else False
                        estado = "ouvindo"
                        continue
                    # ---------------- ouvindo um turno (pedido ou continuação)
                    if estado == "conversa" and time.time() - fim_fala_t < 0.3:
                        continue                                 # rabo do eco da caixa
                    if modo_alarme:
                        if time.time() - chk_alarme > 1.0:
                            chk_alarme = time.time()
                            if not self._alarme_tocando():      # dispensado no painel/botão: para de escutar
                                modo_alarme = False
                                self.prompt_stt = None
                                if estado == "alarme":
                                    registrar("voz_alarme_fim", "microfone do PC", "alarme respondido em outro lugar")
                                    estado = "aguardando"
                                    rec.Reset()
                                    self.ao_estado("aguardando")
                                    continue
                        if estado == "alarme" and (time.time() - alarme_inicio < ALARME_IGNORA_S or notificacao_pc.acabou_de_falar()):
                            continue                             # bipes e o "Lembrete: ..." falado pelo próprio PC
                    res = turno.quadro(x, p)
                    if res is None:
                        if estado in ("conversa", "alarme") and turno.comecou:
                            estado = "ouvindo"
                            self.ao_estado("ocupada")
                        continue
                    if res == "" and turno.falso:
                        # v12: 2ª checagem reprovou a ativação (TV, conversa, outra voz): volta a esperar em silêncio
                        registrar("voz_ativacao_descartada", "microfone do PC", ("%s; vosk ouviu: %r%s%s" % (
                            turno.falso, turno.ouvido_vosk[:80], "; som tocando no PC" if turno.midia else "",
                            "" if turno.nota_voz is None else "; nota da voz %.2f" % turno.nota_voz))[:400], "ignorado")
                        estado = "aguardando"
                        rec.Reset()
                        self.ao_estado("aguardando")
                        eventos.assistente("inativo")
                        continue
                    if res == "":
                        # falou, mas não deu para entender (ruído, tosse, alucinação descartada): continua ouvindo
                        registrar("voz_nao_entendi", "microfone do PC", ("fala sem texto aproveitável: " + (turno.motivo_vazio or "?"))[:300], "ignorado")
                        if modo_alarme and alarme_ate - time.time() > 1:
                            estado = "alarme"
                            turno = Turno(self, espera_inicio=alarme_ate - time.time())
                            self.ao_estado("conversa")
                        elif self.cfg["modo_conversa"] or turno.ativacao:
                            estado = "conversa"
                            fim_fala_t = time.time()
                            turno = Turno(self, espera_inicio=self.cfg["conversa_s"])
                            self.ao_estado("conversa")
                            eventos.assistente("ouvindo", origem="voz-pc", transcricao="", continuacao=True)
                        else:
                            estado = "aguardando"
                            rec.Reset()
                            self.ao_estado("aguardando")
                            eventos.assistente("inativo")
                        continue
                    if res == NINGUEM and modo_alarme:
                        modo_alarme = False
                        self.prompt_stt = None
                        registrar("voz_alarme_fim", "microfone do PC", "ninguém falou durante o alarme")
                        estado = "aguardando"
                        rec.Reset()
                        self.ao_estado("aguardando")
                        continue
                    if res == NINGUEM:
                        self._fim_conversa("silêncio")
                        estado = "aguardando"
                        rec.Reset()
                        self.ao_estado("aguardando")
                        continue
                    if self._e_fim(res):
                        self._fim_conversa("pedido do usuário")
                        estado = "aguardando"
                        rec.Reset()
                        self.ao_estado("aguardando")
                        continue
                    if turno.ativacao and turno.texto_bruto:
                        registrar("voz_ativacao_confirmada", "microfone do PC", ("Whisper ouviu: %r%s%s" % (
                            turno.texto_bruto[:120], "" if turno.nota_voz is None else "; nota da voz %.2f" % turno.nota_voz,
                            "; " + turno.nota_nome if turno.nota_nome else ""))[:300])
                    INFO["turnos"] += 1
                    if _DEPURAR:
                        _DEPURAR.write("TURNO: %s\n" % res)
                    eventos.assistente("ouvindo", origem="voz-pc", transcricao=res)
                    self._responder(res, turno)
                    estado = "respondendo"
            r = self.resposta
            if r is not None:
                self._interromper()
        INFO["ativo"] = False

    # v11: alarmes
    def _janela_alarme(self, vistos):
        """(chave, segundos) de um alarme que começou a tocar agora e ainda não foi escutado; senão None."""
        try:
            from server import alarmes
            j = alarmes.janela_voz()
        except Exception:
            return None
        if j is None or j[2] in vistos:
            return None
        vistos.add(j[2])
        return j

    def _alarme_vosk(self, audio):
        """v11: reconhece SÓ as frases do alarme ("para", "soneca", "mais dez minutos") com o vosk e uma gramática
        fechada. Devolve o texto se tiver boa confiança e for um comando de alarme; senão "" (aí vale o Whisper)."""
        try:
            import vosk
            from server import alarmes
            rec = vosk.KaldiRecognizer(self.modelos.vosk, TAXA, json.dumps(GRAMATICA_ALARME))
            rec.SetWords(True)
            a = np.clip(np.asarray(audio, dtype=np.float32), -1, 1)
            rec.AcceptWaveform((a * 32767).astype(np.int16).tobytes())
            r = json.loads(rec.FinalResult())
            txt = (r.get("text") or "").strip()
            palavras = r.get("result") or []
            conf = min((w.get("conf", 0) for w in palavras), default=0)
            if txt and "[unk]" not in txt and conf >= 0.6 and alarmes.comando_voz(txt):
                return txt
        except Exception:
            pass
        return ""

    def _alarme_tocando(self):
        try:
            from server import alarmes
            return bool(alarmes.tocando())
        except Exception:
            return False

    def _janela_checkin(self, vistos):
        """v12: segundos para escutar a resposta de um check-in falado agora há pouco (uma vez por check-in)."""
        try:
            from server import cuidador
            u = cuidador.ultima_iniciativa(90)
            if not u or notificacao_pc.falando() or notificacao_pc.acabou_de_falar():
                return None
            chave = cuidador._ultima_iniciativa["quando"]
            if chave in vistos:
                return None
            vistos.add(chave)
            return 12
        except Exception:
            return None

    # ganchos preenchidos pelo voz.py
    def _ao_ativar(self, ouvido=None):
        pass

    def _e_fim(self, texto):
        return False

    def _fim_conversa(self, motivo):
        pass
