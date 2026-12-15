"""Servidor da VOZ da Íris — RANNOV CONTROL v12.4.

XTTS-v2 (Coqui, roda na placa de vídeo) clonando a voz a partir das gravações em iris-voz\\amostras\\*.wav
(gravadas e autorizadas pela dona da voz). Mesma voz em português e inglês.
  * Só escuta em 127.0.0.1:8766 (nada sai do PC).
  * POST /falar {"texto": "...", "idioma": "pt"|"en"} -> audio/wav (24 kHz, mono, 16 bits)
  * GET  /estado -> pronto?, placa de vídeo?, amostras usadas
  * POST /liberar -> tira o modelo da placa de vídeo (modo jogo); a próxima fala recarrega
Licença do modelo XTTS-v2: Coqui Public Model License (uso pessoal / não comercial).
Roda num ambiente Python separado (iris-voz\\.venv, Python 3.12) para não mexer no servidor principal.
"""
import glob
import io
import os
import re
import queue
import threading
import time
import wave

os.environ.setdefault("COQUI_TOS_AGREED", "1")

import numpy as np
import torch
from fastapi import FastAPI, HTTPException
from fastapi.responses import JSONResponse, Response, StreamingResponse
from pydantic import BaseModel

PASTA = os.path.dirname(os.path.abspath(__file__))
PASTA_AMOSTRAS = os.path.join(PASTA, "amostras")
# a1 tem ruído de fundo e estoura: fica de fora se houver outras
EXCLUIR = {"a1.wav"}
TAXA = 24000
# sem falar por este tempo, a voz sai da placa de vídeo. v12.5: padrão é ficar sempre pronta (descarregar = voz robótica
# do Windows enquanto recarrega). O modo jogo libera a placa na hora.
OCIOSO_S = int(os.environ.get("IRIS_VOZ_OCIOSO_S", "0"))   # 0 = nunca (o modo jogo libera)

app = FastAPI(title="Íris - voz")
_trava = threading.Lock()
_uso = {"ultimo": time.time()}
# v13.2: só a fala MAIS NOVA vale. Uma fala nova (ou /parar) faz a antiga parar no próximo pedaço e
# liberar a placa — antes a frase interrompida seguia gerando e a seguinte ficava esperando (Íris "travava").
_vez = {"n": 0}
_vez_trava = threading.Lock()


def _nova_vez():
    with _vez_trava:
        _vez["n"] += 1
        return _vez["n"]
_m = {"modelo": None, "latente": None, "falante": None, "erro": None, "carga_s": None, "amostras": [], "dispositivo": None}


def _amostras():
    arqs = sorted(glob.glob(os.path.join(PASTA_AMOSTRAS, "*.wav")))
    boas = [a for a in arqs if os.path.basename(a) not in EXCLUIR]
    return boas or arqs


def carregar():
    with _trava:
        if _m["modelo"] is not None:
            return
        t = time.time()
        from TTS.api import TTS
        disp = "cuda" if torch.cuda.is_available() else "cpu"
        tts = TTS("tts_models/multilingual/multi-dataset/xtts_v2").to(disp)
        modelo = tts.synthesizer.tts_model
        arqs = _amostras()
        if not arqs:
            raise RuntimeError("nenhuma gravação em iris-voz\\amostras")
        lat, fal = modelo.get_conditioning_latents(audio_path=arqs, gpt_cond_len=30, max_ref_length=60, sound_norm_refs=True)
        _m.update(modelo=modelo, latente=lat, falante=fal, erro=None, carga_s=round(time.time() - t, 1),
                  amostras=[os.path.basename(a) for a in arqs], dispositivo=disp)


def _partes(texto, limite=180):
    """v13.2: divide o texto em frases curtas (o XTTS aceita ~200 letras em português por vez). Antes isso era feito
    pelo próprio XTTS com o spaCy, que não está instalado: resposta longa dava erro e a voz do Windows assumia."""
    frases = [f.strip() for f in re.split(r"(?<=[.!?…;:])\s+", texto) if f.strip()]
    saida = []
    for f in frases:
        while len(f) > limite:
            corte = max(f.rfind(", ", 0, limite), f.rfind(" ", 0, limite))
            if corte < limite // 3:
                corte = limite
            saida.append(f[:corte + 1].strip())
            f = f[corte + 1:].strip()
        if f:
            saida.append(f)
    juntas = []                                # frases curtas vizinhas vão juntas (menos pausas)
    for f in saida:
        if juntas and len(juntas[-1]) + 1 + len(f) <= limite:
            juntas[-1] += " " + f
        else:
            juntas.append(f)
    return juntas or [texto[:limite]]


def _max_tokens(texto):
    """v13.3: teto de duração pelo tamanho do texto (~21,5 códigos de áudio por segundo). Sem isso, em frase curtinha
    ("Entendi.") o XTTS às vezes inventa vários segundos de som depois da palavra."""
    return int(21.5 * (len(texto) / 6.5 + 0.6))


def _limpar_fim(a, taxa=24000):
    """v13.3: tira o defeito do XTTS no FIM da fala: o "rabicho" (som curto solto depois de uma pausa, parece que ela
    ia falar mais) e o silêncio longo no final (parece que travou). Mantém 0,2 s de respiro e um fade curto."""
    a = np.asarray(a, dtype=np.float32).reshape(-1)
    jan = taxa // 50                                    # 20 ms
    if len(a) < jan * 5:
        return a
    rms = np.sqrt(np.mean(a[: len(a) // jan * jan].reshape(-1, jan) ** 2, axis=1))
    voz = rms > max(0.02, float(rms.max()) * 0.06)
    trechos, ini = [], None
    for i, v in enumerate(voz):
        if v and ini is None:
            ini = i
        elif not v and ini is not None:
            trechos.append([ini, i])
            ini = None
    if ini is not None:
        trechos.append([ini, len(voz)])
    if not trechos:
        return a[: jan * 10]
    while len(trechos) >= 2:                            # rabicho: último trecho < 0,45 s depois de pausa >= 0,55 s
        (a1, b1), (a2, b2) = trechos[-2], trechos[-1]
        if (b2 - a2) * 0.02 < 0.45 and (a2 - b1) * 0.02 >= 0.55:
            trechos.pop()
        else:
            break
    fim = min(len(a), trechos[-1][1] * jan + int(taxa * 0.2))
    a = a[:fim].copy()
    f = min(len(a), int(taxa * 0.03))
    a[-f:] *= np.linspace(1.0, 0.0, f, dtype=np.float32)
    return a


CURTA = 0                                               # 0 = tudo em fluxo (1º som em ~1 s); o teto _max_tokens já segura o "rabicho". >0 gera frases curtas inteiras e limpa o fim (mais lento)


def _wav(audio):
    a = np.asarray(audio, dtype=np.float32)
    pico = float(np.abs(a).max() or 1.0)
    if pico > 0.98:
        a = a / pico * 0.95
    pcm = (a * 32767).astype(np.int16)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(TAXA); w.writeframes(pcm.tobytes())
    return buf.getvalue()


class Pedido(BaseModel):
    texto: str
    idioma: str = "pt"
    velocidade: float = 1.0


@app.post("/falar")
def falar(p: Pedido):
    texto = " ".join(str(p.texto or "").split())[:600]
    if not any(c.isalnum() for c in texto):
        raise HTTPException(400, "texto vazio")
    idioma = p.idioma if p.idioma in ("pt", "en") else "pt"
    try:
        carregar()
    except Exception as e:
        _m["erro"] = "%s: %s" % (e.__class__.__name__, str(e)[:200])
        raise HTTPException(503, _m["erro"])
    _uso["ultimo"] = time.time()
    if not _trava.acquire(timeout=60):                 # v13.4: nunca espera para sempre
        raise HTTPException(503, "voz ocupada")
    try:
        pedacos = []
        for parte in _partes(texto):
            out = _m["modelo"].inference(parte, idioma, _m["latente"], _m["falante"], temperature=0.65,
                                         length_penalty=1.0, repetition_penalty=5.0, top_k=50, top_p=0.85,
                                         speed=max(0.7, min(1.3, p.velocidade)), enable_text_splitting=False, max_new_tokens=_max_tokens(parte))
            pedacos.append(_limpar_fim(out["wav"]))
    finally:
        _trava.release()
    return Response(_wav(np.concatenate(pedacos)), media_type="audio/wav")


@app.post("/falar_stream")
def falar_stream(p: Pedido):
    """v12.5: áudio PCM cru (24 kHz, mono, int16) mandado aos pedaços enquanto é gerado: começa a tocar em ~1 s."""
    texto = " ".join(str(p.texto or "").split())[:800]
    if not any(c.isalnum() for c in texto):
        raise HTTPException(400, "texto vazio")
    idioma = p.idioma if p.idioma in ("pt", "en") else "pt"
    if _m["modelo"] is None:
        raise HTTPException(503, "voz carregando")
    _uso["ultimo"] = time.time()

    minha = _nova_vez()                       # a fala anterior (se houver) para já

    def produzir(fila, cancelar):
        """v13.4: gera numa thread própria. Antes a trava ficava presa num 'yield' se quem ouvia caísse no meio
        (ex.: o servidor do painel fechou): a voz travava para sempre e tudo ia para a voz do Windows."""
        try:
            if not _trava.acquire(timeout=60):
                return
            try:
                if _m["modelo"] is None or _vez["n"] != minha:
                    return
                for parte in _partes(texto):
                    if _vez["n"] != minha or cancelar.is_set():
                        break
                    if len(parte) <= CURTA:
                        out = _m["modelo"].inference(parte, idioma, _m["latente"], _m["falante"], temperature=0.65,
                                                     length_penalty=1.0, repetition_penalty=5.0, top_k=50, top_p=0.85,
                                                     speed=max(0.7, min(1.3, p.velocidade)), enable_text_splitting=False, max_new_tokens=_max_tokens(parte))
                        if _vez["n"] != minha or cancelar.is_set():
                            break
                        a = np.clip(_limpar_fim(out["wav"]), -0.98, 0.98)
                        fila.put((a * 32767).astype(np.int16).tobytes(), timeout=20)
                        continue
                    for ch in _m["modelo"].inference_stream(parte, idioma, _m["latente"], _m["falante"], temperature=0.65,
                                                            length_penalty=1.0, repetition_penalty=5.0, top_k=50, top_p=0.85,
                                                            speed=max(0.7, min(1.3, p.velocidade)), stream_chunk_size=20,
                                                            enable_text_splitting=False, max_new_tokens=_max_tokens(parte)):
                        if _vez["n"] != minha or cancelar.is_set():   # interrompida / substituída / ouvinte caiu
                            break
                        a = ch.detach().float().cpu().numpy().reshape(-1)
                        a = np.clip(a, -0.98, 0.98)
                        fila.put((a * 32767).astype(np.int16).tobytes(), timeout=20)   # ninguém lendo há 20 s: desiste
            finally:
                _trava.release()
        except Exception:
            pass
        finally:
            _uso["ultimo"] = time.time()
            try:
                fila.put(None, timeout=1)
            except Exception:
                pass

    def gerar():
        fila, cancelar = queue.Queue(maxsize=200), threading.Event()
        threading.Thread(target=produzir, args=(fila, cancelar), daemon=True, name="iris-voz-gerar").start()
        try:
            while True:
                try:
                    item = fila.get(timeout=90)
                except queue.Empty:
                    break
                if item is None:
                    break
                yield item
        finally:
            cancelar.set()
    return StreamingResponse(gerar(), media_type="application/octet-stream")


@app.post("/parar")
def parar():
    """v13.2: cala a fala em andamento (o painel chama quando você fala por cima)."""
    _nova_vez()
    return {"ok": True}


@app.get("/estado")
def estado():
    return JSONResponse({"pronto": _m["modelo"] is not None, "dispositivo": _m["dispositivo"], "carga_s": _m["carga_s"],
                         "amostras": _m["amostras"], "erro": _m["erro"], "cuda": torch.cuda.is_available()})


@app.post("/carregar")
def carregar_fundo():
    """Acorda a voz em segundo plano (o servidor principal chama quando ela está dormindo)."""
    if _m["modelo"] is None:
        _uso["ultimo"] = time.time()
        threading.Thread(target=carregar, daemon=True).start()
    return {"ok": True, "pronto": _m["modelo"] is not None}


@app.post("/liberar")
def liberar():
    with _trava:
        _m.update(modelo=None, latente=None, falante=None)
    import gc
    gc.collect()
    torch.cuda.empty_cache()
    return {"ok": True}


@app.post("/recarregar")
def recarregar():
    """Depois de trocar as gravações: refaz a 'impressão' da voz."""
    liberar()
    carregar()
    return estado()


def _vigia_ocioso():
    while True:
        time.sleep(30)
        if OCIOSO_S > 0 and _m["modelo"] is not None and time.time() - _uso["ultimo"] > OCIOSO_S:
            liberar()


if __name__ == "__main__":
    import uvicorn
    threading.Thread(target=_vigia_ocioso, daemon=True).start()
    threading.Thread(target=lambda: (time.sleep(0.5), carregar()), daemon=True).start()
    uvicorn.run(app, host="127.0.0.1", port=8766, log_level="warning")
