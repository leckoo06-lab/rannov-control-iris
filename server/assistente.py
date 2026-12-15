"""Fluxo único da Íris (texto, microfone do celular ou "Ei, Íris" no PC) — RANNOV CONTROL v7.

Atualiza o estado mostrado na tela "Jarvis" de todos os painéis:
  ouvindo -> pensando -> falando (resposta) -> inativo
"""
import threading
import time

from server import eventos, ia, notificacao_pc
from server.registro import registrar

ORIGENS = ("painel", "voz-celular", "voz-pc", "teste")


def _volta_inativo(seq, atraso):
    def f():
        time.sleep(atraso)
        if eventos.ler_assistente()["seq"] == seq:
            eventos.assistente("inativo")
    threading.Thread(target=f, daemon=True).start()


def terminou_com_pergunta(res, conversa=None):
    """v11: a Íris perguntou algo no fim da resposta (ou há um "tem certeza?" pendente nesta conversa)?
    Aí a escuta continua sem "Ei, Íris" (conversa de várias falas)."""
    import re
    if conversa:
        from server import confirmacao_voz
        if confirmacao_voz.pendente(conversa) is not None:
            return True
    if not isinstance(res, dict) or res.get("cancelado"):
        return False
    frases = [f for f in re.split(r"(?<=[.!?])\s+", str(res.get("resposta") or "").strip()) if f.strip()]
    return any(f.rstrip(" \"')»").endswith("?") for f in frases[-2:])


def atender(texto, origem="painel", conversa="painel", ip="", falar_no_pc=False):
    """Envia ao Claude e publica os estados. Devolve o dict do ia.conversar ou levanta ia.IAErro."""
    origem = origem if origem in ORIGENS else "painel"
    eventos.assistente("pensando", origem=origem, transcricao=texto, resposta="")

    def reg(acao, detalhe, resultado="ok"):
        registrar(acao, ip, detalhe, resultado)
    try:
        r = ia.conversar(conversa, texto, origem=origem, contexto={"ip": ip}, registrar=reg,
                         ao_estado=lambda e: eventos.assistente(e))
    except ia.IAErro as e:
        a = eventos.assistente("erro", erro=e.mensagem)
        if falar_no_pc:
            notificacao_pc.falar(e.mensagem)
        _volta_inativo(a["seq"], 8)
        raise
    a = eventos.assistente("falando", resposta=r["resposta"])
    if falar_no_pc:
        notificacao_pc.falar(r["resposta"])
        notificacao_pc.esperar_fim_fala(limite=60)
        if eventos.ler_assistente()["seq"] == a["seq"]:
            _volta_inativo(a["seq"], 2.5)
    else:
        # sem fala no PC: a tela fica com a resposta alguns segundos (proporcional ao tamanho)
        _volta_inativo(a["seq"], min(20, 4 + len(r["resposta"]) / 18))
    return r
