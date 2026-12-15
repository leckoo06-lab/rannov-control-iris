"""Gera 3 frases de teste com a voz da Íris (teste1..3.wav nesta pasta)."""
import os
import time

os.environ.setdefault("COQUI_TOS_AGREED", "1")
import servidor as s

t = time.time()
s.carregar()
print("carregou em", round(time.time() - t, 1), "s; amostras:", s._m["amostras"], s._m["dispositivo"], flush=True)
FRASES = [("E aí, boa noite! Tô bem sim, e você? Como foi o seu dia hoje?", "pt"),
          ("Marquei a reunião com o Saulo pra amanhã às duas da tarde. Quer que eu te lembre meia hora antes?", "pt"),
          ("Hi! How was your day? Tell me one thing you did today.", "en")]
for i, (txt, lang) in enumerate(FRASES, 1):
    t = time.time()
    out = s._m["modelo"].inference(txt, lang, s._m["latente"], s._m["falante"], temperature=0.65,
                                   repetition_penalty=5.0, top_k=50, top_p=0.85, enable_text_splitting=True)
    with open("teste%d.wav" % i, "wb") as f:
        f.write(s._wav(out["wav"]))
    print("teste", i, round(time.time() - t, 1), "s", flush=True)
