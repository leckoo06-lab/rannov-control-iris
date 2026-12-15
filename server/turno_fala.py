"""Peças da ESCUTA FLUIDA (v9): detector de voz (Silero VAD) e detector de fim de turno (Smart Turn v3).

  * Silero VAD v6 (MIT): diz, a cada 32 ms de áudio, a chance de ser voz humana.
  * Smart Turn v3.2 (Pipecat, BSD-2): olha os últimos 8 s da fala e diz se a pessoa TERMINOU
    (entonação/ritmo), para a Íris não cortar no meio da frase.
  * Regras de texto: frase que termina em "e", "mas", "que", "porque", "então", "tipo"… ou com
    reticências ainda NÃO terminou (espera mais).
Os dois modelos são arquivos .onnx em modelos\\ e rodam no processador com onnxruntime (sem internet).
"""
import re
import unicodedata

import numpy as np

TAXA = 16000
QUADRO = 512                      # 32 ms a 16 kHz (tamanho que o Silero pede)

# palavras que, no FIM da frase, indicam que a pessoa vai continuar
CONTINUA = {"e", "mas", "que", "porque", "pois", "entao", "tipo", "ai", "ou", "nem", "se",
            "de", "da", "do", "das", "dos", "pra", "para", "pro", "com", "sem", "em", "no", "na", "nos", "nas", "a", "o",
            "as", "os", "um", "uma", "uns", "umas", "meu", "minha", "seu", "sua", "esse", "essa", "este", "esta",
            "porem", "contudo", "enquanto", "sobre", "eh", "hum", "hmm", "ahn", "por", "pelo", "pela", "ao", "aos",
            "tipo assim", "e tambem", "e depois", "e ai", "e o", "e a"}


def _norm(t):
    t = unicodedata.normalize("NFKD", str(t).lower())
    t = "".join(c for c in t if not unicodedata.combining(c))
    return " ".join(re.sub(r"[^a-z0-9 ]+", " ", t).split())


def texto_incompleto(texto):
    """True se o texto parece cortado no meio ("…saber a temperatura e", "eu queria…")."""
    t = str(texto or "").strip()
    if not t:
        return False
    if t.endswith(("...", "…", ",", "-", "—")):
        return True
    n = _norm(t).split()
    if not n:
        return False
    return n[-1] in CONTINUA or (len(n) >= 2 and " ".join(n[-2:]) in CONTINUA)


def _sessao(caminho, threads=1):
    import onnxruntime as ort
    so = ort.SessionOptions()
    so.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
    so.inter_op_num_threads = 1
    so.intra_op_num_threads = threads
    so.log_severity_level = 3
    return ort.InferenceSession(caminho, sess_options=so, providers=["CPUExecutionProvider"])


class Vad:
    """Silero VAD (modelo v5/v6 em ONNX): recebe quadros de 512 amostras float32 (-1..1)."""

    def __init__(self, caminho):
        self.s = _sessao(caminho)
        self.reset()

    def reset(self):
        self.estado = np.zeros((2, 1, 128), dtype=np.float32)
        self.contexto = np.zeros((1, 64), dtype=np.float32)

    def prob(self, quadro):
        x = np.asarray(quadro, dtype=np.float32).reshape(1, QUADRO)
        x = np.concatenate([self.contexto, x], axis=1)
        saida, self.estado = self.s.run(None, {"input": x, "state": self.estado, "sr": np.array(TAXA, dtype=np.int64)})
        self.contexto = x[:, -64:]
        return float(saida[0][0])


class SmartTurn:
    """Smart Turn v3.x (ONNX): probabilidade de a pessoa ter TERMINADO de falar (0..1)."""

    def __init__(self, caminho):
        from server.whisper_features import compute_whisper_log_mel_features
        self._feats = compute_whisper_log_mel_features
        self.s = _sessao(caminho)

    def prob_fim(self, audio):
        a = np.asarray(audio, dtype=np.float32)
        n = 8 * TAXA
        a = a[-n:] if len(a) > n else np.pad(a, (n - len(a), 0))
        f = self._feats(a, do_normalize=True)[None]
        return float(self.s.run(None, {"input_features": f})[0][0].item())


# ---------------------------------------------------------------- limpeza do texto do Whisper
_SAUDACOES = {"ei", "hei", "hey", "e", "em", "eh", "rei", "oi", "ok", "o", "a", "ai", "hi", "ey", "ola"}


def _parecido(a, b, limite=2):
    """Distância de edição pequena (nomes 'ouvidos' de jeitos diferentes: luter, lutero, louter…)."""
    if abs(len(a) - len(b)) > limite:
        return False
    ant = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        atual = [i]
        for j, cb in enumerate(b, 1):
            atual.append(min(ant[j] + 1, atual[j - 1] + 1, ant[j - 1] + (ca != cb)))
        ant = atual
    return ant[-1] <= limite


# v12.4: nome curto ("iris") não usa distância de edição ("iria", "pires" passariam): só grafias conhecidas
_GRAFIAS_CURTAS = {"iris": {"iris", "yris", "irys", "iriz", "ires", "eris", "iriis"}}


def _bate_nome(n, nome, limite):
    nome = _norm(nome)
    if len(nome) <= 4:
        return n in _GRAFIAS_CURTAS.get(nome, {nome})
    return _parecido(n, nome, limite)


def posicao_nome(texto, nomes=("iris", "luther"), ate=12):
    """v12: em que palavra (0, 1, 2...) o Whisper escreveu o nome ("Ei, Lúter, ..." -> 1). None se não achou."""
    for i, p in enumerate(str(texto or "").split()[:ate]):
        n = _norm(p)
        if n and len(n) >= 4 and any(_bate_nome(n, x, 2) for x in nomes):
            return i
    return None


def tirar_ativacao(texto, nomes=("iris", "luther"), qualquer_posicao=False):
    """'Em luter, qual é a temperatura?' -> 'qual é a temperatura?'.
    Normal: só se o nome vier nas 4 primeiras palavras, depois de uma saudação ("ei", "hey"…).
    qualquer_posicao (logo após a ativação): corta tudo até o nome, se ele aparecer nas 12 primeiras palavras."""
    palavras = str(texto or "").split()
    for i, p in enumerate(palavras[:12 if qualquer_posicao else 4]):
        n = _norm(p)
        if not n or len(n) < 4:
            continue
        # logo depois da ativação aceita "lutero"/"luter"; no meio da conversa só quase igual (não come "Lutero")
        if any(_bate_nome(n, x, 2 if qualquer_posicao else 1) for x in nomes) and (qualquer_posicao or all(_norm(w) in _SAUDACOES or not _norm(w) for w in palavras[:i])):
            return " ".join(palavras[i + 1:]).lstrip(" ,.!?;:-")
    return str(texto or "").strip()
