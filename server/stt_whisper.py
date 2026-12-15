r"""Transcrição de fala com faster-whisper (Whisper rodando no PC, sem internet) — RANNOV CONTROL v9.

  * Placa de vídeo NVIDIA (CUDA) quando disponível: muito mais rápido (float16).
  * Senão: processador, int8 (mais lento, mas funciona em qualquer PC).
  * A GPU é testada num PROCESSO SEPARADO antes de ser usada: se faltar alguma DLL da NVIDIA,
    o teste falha sozinho (sem derrubar o servidor) e o Rannov usa o processador — e o painel diz isso.
  * DLLs da NVIDIA instaladas por pip (nvidia-cublas-cu12 / nvidia-cudnn-cu12) são encontradas
    automaticamente dentro da .venv.
Uso direto (diagnóstico):  python -m server.stt_whisper --testar-gpu modelos\whisper-small
"""
import glob
import json
import os
import subprocess
import sys
import time

from server.plataforma import E_WINDOWS, PASTA_PROJETO, SEM_JANELA

PROMPT = "Ei, Íris. Conversa em português do Brasil com a Íris, assistente do PC."
# frases que o Whisper "inventa" em silêncio/ruído (aparecem em legendas de vídeos)
ALUCINACOES = ("amara.org", "legendas pela comunidade", "legenda adriana", "obrigado por assistir", "inscreva-se",
               "se inscreva", "ative o sininho", "transcrição e legendas", "♪", "www.", ".com")
_dlls_ok = [False]


def adicionar_dlls_nvidia():
    """Windows: deixa o ctranslate2 achar cublas/cudnn instalados por pip (site-packages\\nvidia\\*\\bin)."""
    if not E_WINDOWS or _dlls_ok[0]:
        return []
    _dlls_ok[0] = True
    achadas = []
    for base in sys.path:
        for d in glob.glob(os.path.join(base, "nvidia", "*", "bin")):
            if os.path.isdir(d) and d not in achadas:
                achadas.append(d)
                try:
                    os.add_dll_directory(d)
                except OSError:
                    pass
    if achadas:
        os.environ["PATH"] = os.pathsep.join(achadas + [os.environ.get("PATH", "")])
    return achadas


def gpus_cuda():
    try:
        import ctranslate2
        return int(ctranslate2.get_cuda_device_count())
    except Exception:
        return 0


def testar_gpu(pasta_modelo, limite=240):
    """(ok, motivo). Roda o Whisper na GPU num processo à parte; se ele morrer por falta de DLL, não afeta o servidor."""
    if gpus_cuda() < 1:
        return False, "nenhuma placa NVIDIA/CUDA encontrada pelo ctranslate2"
    try:
        r = subprocess.run([sys.executable, "-m", "server.stt_whisper", "--testar-gpu", pasta_modelo], cwd=PASTA_PROJETO,
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=limite, creationflags=SEM_JANELA)
    except subprocess.TimeoutExpired:
        return False, "teste da GPU demorou demais"
    except Exception as e:
        return False, "teste da GPU não rodou (%s)" % e.__class__.__name__
    for linha in reversed((r.stdout or "").splitlines()):
        if linha.startswith("{"):
            try:
                d = json.loads(linha)
                return bool(d.get("ok")), d.get("motivo", "")
            except ValueError:
                pass
    erro = " ".join((r.stderr or "").split())[-160:]
    return False, "GPU falhou (código %s)%s" % (r.returncode, (": " + erro) if erro else "")


def _repetitivo(txt):
    """'F-f-f-f-f…', 'ba ba ba ba…', 'obrigado obrigado obrigado…': o mesmo pedaço 6+ vezes seguidas."""
    import re
    pedacos = [p for p in re.split(r"[\s\-,.!?]+", txt.lower()) if p]
    seguidas = 1
    for i in range(1, len(pedacos)):
        seguidas = seguidas + 1 if pedacos[i] == pedacos[i - 1] else 1
        if seguidas >= 6:
            return True
    return False


class Stt:
    def __init__(self, pasta_modelo, dispositivo="auto", threads=4):
        from faster_whisper import WhisperModel
        self.pasta = pasta_modelo
        self.descartado = []
        self.info = {"modelo": os.path.basename(pasta_modelo.rstrip("\\/")), "dispositivo": "cpu", "precisao": "int8",
                     "motivo": "", "carga_s": None, "ultimo_ms": None}
        motivo = ""
        usar_gpu = False
        if dispositivo in ("auto", "cuda"):
            adicionar_dlls_nvidia()
            usar_gpu, motivo = testar_gpu(pasta_modelo)
        else:
            motivo = "escolhido: processador"
        t = time.time()
        if usar_gpu:
            try:
                self.modelo = WhisperModel(pasta_modelo, device="cuda", compute_type="float16")
                self.info.update(dispositivo="cuda", precisao="float16", motivo="placa de vídeo NVIDIA")
            except Exception as e:
                usar_gpu, motivo = False, "GPU falhou ao carregar (%s)" % e.__class__.__name__
        if not usar_gpu:
            self.modelo = WhisperModel(pasta_modelo, device="cpu", compute_type="int8", cpu_threads=threads)
            self.info.update(dispositivo="cpu", precisao="int8", motivo=motivo or "sem GPU")
        self.info["carga_s"] = round(time.time() - t, 2)
        self.transcrever([0.0] * 8000)                      # 1ª transcrição prepara tudo (não conta)
        self.info["ultimo_ms"] = None

    def transcrever(self, audio, prompt=None):
        """audio: float32 16 kHz (-1..1). Devolve o texto ('' se só ruído/alucinação).
        prompt: (v11) dica de vocabulário para esta fala (ex.: alarme tocando -> "para", "soneca")."""
        import numpy as np
        t = time.time()
        a = np.asarray(audio, dtype=np.float32)
        gpu = self.info["dispositivo"] == "cuda"
        # temperatura 0; só se sair texto repetitivo (alucinação "ba-ba-ba…") tenta de novo com 0,4
        idioma, dica = "pt", prompt or PROMPT
        try:                                               # v12.4: modo inglês -> escolhe entre pt e en pela própria fala
            from server import ingles
            if ingles.ligado():
                dica = prompt or "Conversa em inglês e português. English practice: I went, I want, how are you."
                _, _, probs = self.modelo.detect_language(a)
                p = dict(probs or [])
                if p.get("en", 0) > p.get("pt", 0):
                    idioma = "en"
        except Exception:
            pass
        segs, _ = self.modelo.transcribe(a, language=idioma, beam_size=3 if gpu else 1, best_of=1, temperature=(0.0, 0.4),
                                         compression_ratio_threshold=2.4, condition_on_previous_text=False,
                                         initial_prompt=dica, vad_filter=False, without_timestamps=True,
                                         no_speech_threshold=0.6, max_new_tokens=160)
        partes = []
        self.descartado = []                               # v10: o que foi jogado fora e por quê (vai para o log)
        for s in segs:
            txt = s.text.strip()
            if s.no_speech_prob > 0.6 and s.avg_logprob < -0.8:
                self.descartado.append((txt, "parecia silêncio/ruído"))
                continue
            if s.compression_ratio > 2.4 or _repetitivo(txt):
                self.descartado.append((txt, "repetição (alucinação)"))
                continue                                   # alucinação de repetição: descarta
            if txt and any(a_ in txt.lower() for a_ in ALUCINACOES):
                self.descartado.append((txt, "frase típica de alucinação"))
                continue
            if txt:
                partes.append(txt)
        self.info["ultimo_ms"] = int((time.time() - t) * 1000)
        return " ".join(partes).strip()


def _testar_gpu_aqui(pasta):
    adicionar_dlls_nvidia()
    try:
        import numpy as np
        from faster_whisper import WhisperModel
        m = WhisperModel(pasta, device="cuda", compute_type="float16")
        segs, _ = m.transcribe(np.zeros(16000, dtype=np.float32), language="pt", beam_size=1)
        list(segs)
        print(json.dumps({"ok": True, "motivo": "GPU ok"}))
    except Exception as e:
        print(json.dumps({"ok": False, "motivo": "GPU indisponível: %s" % (str(e)[:150] or e.__class__.__name__)}))
    sys.stdout.flush()


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--testar-gpu":
        _testar_gpu_aqui(sys.argv[2])
    else:
        print("uso: python -m server.stt_whisper --testar-gpu PASTA_DO_MODELO")
