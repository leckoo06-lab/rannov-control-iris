"""v13.4 — CANCELAMENTO DE ECO da Íris (AEC3 do WebRTC, o mesmo do Chrome/Meet), 100% no PC.

Por quê: com caixa de som, o microfone ouve a própria Íris e ela se interrompia sozinha ("E um.", "Aqui, cinco."
transcritos enquanto ela falava "51%"). A guarda antiga só comparava VOLUME; aqui o som que está saindo na caixa
(a "referência", guardada em notificacao_pc._tocando) é SUBTRAÍDO do microfone, como fazem as videochamadas.
Pesquisa e armadilhas: docs/03-pesquisa-dialogo-por-voz.md.

Cuidados que outros projetos documentaram e que estão tratados aqui:
  * o AEC só aceita blocos de 10 ms: os quadros de 32 ms do microfone são reagrupados (atraso fixo de 10 ms);
  * a referência precisa estar no tempo certo: cada amostra do microfone ganha a hora em que foi gravada
    (pelo relógio da placa de som) e a referência é o trecho que estava tocando naquela hora, descontada a
    latência da saída de som; o estimador de atraso do AEC3 corrige o resto;
  * se a referência falhar, o AEC passa o eco direto SEM AVISAR: contamos as falhas e registramos.
Sem o pacote pywebrtc-audio, nada muda (volta para a guarda antiga).
"""
import time

import numpy as np

TAXA = 16000
BLOCO = 160                                   # 10 ms


def disponivel():
    try:
        import pywebrtc_audio  # noqa: F401
        return True
    except Exception:
        return False


class Aec:
    def __init__(self, referencia, atraso_ms=0):
        """referencia(t_inicio, n) -> float32[n] a 16 kHz do que a caixa tocava a partir de t_inicio (ou None)."""
        from pywebrtc_audio import EchoCanceller
        self.ec = EchoCanceller(sample_rate=TAXA, num_channels=1, stream_delay_ms=int(atraso_ms))
        self.referencia = referencia
        self.entrada = np.zeros(0, np.float32)
        self.t_entrada = 0.0                  # hora da 1ª amostra de self.entrada
        self.saida = np.zeros(BLOCO, np.float32)   # 10 ms de folga: sempre há um quadro inteiro para devolver
        self.falhas = 0
        self.blocos_com_ref = 0
        self.energia_antes = 0.0
        self.energia_depois = 0.0

    def limpar(self, x, t_quadro):
        """x: float32 (-1..1) de um quadro; t_quadro: hora da 1ª amostra. Devolve um quadro do mesmo tamanho, sem eco."""
        if not len(self.entrada):
            self.t_entrada = t_quadro
        self.entrada = np.concatenate([self.entrada, x.astype(np.float32)])
        saidas = []
        while len(self.entrada) >= BLOCO:
            perto = self.entrada[:BLOCO]
            self.entrada = self.entrada[BLOCO:]
            t = self.t_entrada
            self.t_entrada += BLOCO / TAXA
            try:
                ref = self.referencia(t, BLOCO)
            except Exception:
                ref = None
                self.falhas += 1
            if ref is None or len(ref) != BLOCO:
                ref = np.zeros(BLOCO, np.float32)
            else:
                self.blocos_com_ref += 1
            try:
                limpo = np.asarray(self.ec.process(perto, ref.astype(np.float32)), np.float32).reshape(-1)
            except Exception:
                limpo = perto
                self.falhas += 1
            if self.blocos_com_ref and float(np.abs(ref).max()) > 0.01:
                self.energia_antes = 0.98 * self.energia_antes + 0.02 * float(np.mean(perto * perto))
                self.energia_depois = 0.98 * self.energia_depois + 0.02 * float(np.mean(limpo * limpo))
            saidas.append(limpo)
        if saidas:
            self.saida = np.concatenate([self.saida] + saidas)
        n = len(x)
        out, self.saida = self.saida[:n], self.saida[n:]
        if len(out) < n:
            out = np.concatenate([out, np.zeros(n - len(out), np.float32)])
        return out

    def reducao_db(self):
        """Quanto o eco foi reduzido enquanto ela falava (ERLE aproximado, em dB). None sem medida."""
        if self.energia_antes <= 1e-9 or self.energia_depois <= 0:
            return None
        return round(10 * np.log10(self.energia_antes / max(self.energia_depois, 1e-12)), 1)


def reamostrar(a, de, para):
    if de == para or not len(a):
        return a
    n = int(round(len(a) * para / de))
    return np.interp(np.linspace(0, len(a) - 1, n), np.arange(len(a)), a).astype(np.float32)


class RelogioMic:
    """Hora de cada amostra do microfone, pelo relógio da placa (callback do sounddevice)."""

    def __init__(self):
        self.t_cb = 0.0
        self.n_cb = 0                         # amostras entregues pelo callback até t_cb
        self.n_lido = 0                       # amostras já processadas

    def ao_callback(self, frames, tempo=None):
        agora = time.time()
        # tempo.inputBufferAdcTime é a hora (no relógio da placa) da 1ª amostra; convertemos pela diferença ao "agora"
        atraso = 0.0
        try:
            atraso = max(0.0, float(tempo.currentTime) - float(tempo.inputBufferAdcTime))
        except Exception:
            pass
        self.n_cb += frames
        self.t_cb = agora - atraso + frames / TAXA    # hora da amostra seguinte à última entregue

    def hora_do_proximo(self, n):
        """Hora da 1ª amostra do próximo quadro de n amostras; avança o contador."""
        t = self.t_cb - (self.n_cb - self.n_lido) / TAXA if self.t_cb else time.time()
        self.n_lido += n
        return t
