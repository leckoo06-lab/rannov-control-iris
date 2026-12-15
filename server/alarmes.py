"""Relógio dos lembretes da agenda — RANNOV CONTROL v7.

A cada 5 s confere a agenda. Quando um lembrete vence:
  * todos os painéis abertos mostram o alarme grande com som (via /api/eventos)
  * o PC toca um som, mostra a notificação do Windows e (se ligado) fala o lembrete
  * registra "alarme" no log (só o id e o horário, não o texto)
"""
import threading
import time

from server import agenda, notificacao_pc
from server.registro import registrar

INTERVALO = 5
_thread = None


def _texto(a):
    quando = "agora" if not a.get("lembrete_min") else "às %s" % a.get("hora")
    return "%s %s" % (a["titulo"], quando)


def disparar(a):
    from server import voz
    registrar("alarme", "", "id=%s dia=%s hora=%s%s" % (a["id"], a["dia"], a.get("hora"), (" (%s)" % a["origem"]) if a.get("origem") else ""))
    notificacao_pc.tocar_som(3)
    notificacao_pc.notificar("Lembrete · RANNOV", _texto(a))
    try:
        if voz.ler_cfg()["falar_alarmes_pc"]:
            notificacao_pc.falar("Lembrete: " + _texto(a))
    except Exception:
        pass


def verificar():
    for a in agenda.lembretes_vencidos():
        try:
            disparar(a)
        except Exception:
            pass
    # v12: despertadores recorrentes, lembretes fixos (lixo, louça, água) e timers
    try:
        from server import despertador, modos
        novos, pulados = despertador.verificar(modo=modos.atual())
    except Exception:
        novos, pulados = [], []
    for a in novos:
        try:
            disparar(a)
        except Exception:
            pass
    for rotulo in pulados:
        registrar("lembrete_pulado", "", "%s (modo dormir)" % str(rotulo)[:60])


def _laco():
    while True:
        try:
            verificar()
        except Exception:
            pass
        time.sleep(INTERVALO)


def iniciar():
    global _thread
    if _thread is None or not _thread.is_alive():
        _thread = threading.Thread(target=_laco, daemon=True, name="rannov-alarmes")
        _thread.start()


# ---------------------------------------------------------------- v11: responder alarmes (painel, Íris e voz)
import re
import unicodedata

from server import eventos

JANELA_VOZ_S = 60          # o microfone do PC escuta "para"/"soneca" sem a frase de ativação por até 60 s
_NUMEROS = {"um": 1, "uma": 1, "dois": 2, "duas": 2, "tres": 3, "quatro": 4, "cinco": 5, "seis": 6, "sete": 7,
            "oito": 8, "nove": 9, "dez": 10, "onze": 11, "doze": 12, "treze": 13, "quatorze": 14, "catorze": 14,
            "quinze": 15, "dezesseis": 16, "dezessete": 17, "dezoito": 18, "dezenove": 19, "vinte": 20,
            "vinte e cinco": 25, "trinta": 30, "quarenta": 40, "quarenta e cinco": 45, "cinquenta": 50,
            "sessenta": 60, "meia hora": 30, "uma hora": 60}
_DISPENSAR = {"para", "pare", "parar", "pode parar", "desliga", "desligar", "desliga o alarme", "desliga isso",
              "desliga ai", "chega", "ok", "okay", "ta bom", "beleza", "cala", "cala a boca", "silencio",
              "ja acordei", "ja vi", "ja sei", "dispensa", "dispensar", "para o alarme", "para alarme",
              "para com isso", "desativa", "desativar", "cancela", "cancela o alarme", "obrigado", "valeu",
              "ok obrigado", "ok valeu", "entendi", "certo", "ja levantei", "pode desligar", "para de tocar"}
# o Whisper às vezes ouve "Para." curtinho como "Paz." / "Pra." — só vale com alarme tocando e frase curta
_PARECIDOS = {"paz", "pa", "pra", "parou", "parra", "pará", "bara", "pada", "par", "pare ai", "para ai", "para para", "para para para",
              "chega chega", "desliga desliga", "ta", "ta ta", "tchau"}
_NOMES = ("iris", "luther", "lutero", "luter", "lu ter", "louther", "ei", "hey", "oi")


def _norm(texto):
    t = unicodedata.normalize("NFD", str(texto or "").lower())
    t = "".join(c for c in t if unicodedata.category(c) != "Mn")
    t = re.sub(r"[^a-z0-9 ]+", " ", t)
    palavras = [p for p in t.split() if p not in _NOMES]
    return " ".join(palavras)


def _minutos(t):
    m = re.search(r"(\d{1,2})\s*(min|minuto|minutos)?\b", t)
    if m:
        return int(m.group(1))
    for nome in sorted(_NUMEROS, key=len, reverse=True):
        if re.search(r"\b%s\b" % nome, t):
            return _NUMEROS[nome]
    return None


def comando_voz(texto):
    """Entende frases curtas ditas enquanto o alarme toca. Devolve ("dispensar", None),
    ("soneca", minutos) ou None (não é comando de alarme -> segue para a Íris)."""
    t = _norm(texto)
    if not t or len(t.split()) > 8:
        return None
    if t in _DISPENSAR or t in _PARECIDOS:
        return ("dispensar", None)
    if t in ("mais um pouco", "mais um pouquinho", "so mais um pouco", "deixa eu dormir mais um pouco"):
        return ("soneca", 5)
    m = re.fullmatch(r"(so )?mais (\w+( e \w+)?)", t)
    if m and _minutos(m.group(2)):
        return ("soneca", max(1, min(60, _minutos(m.group(2)))))
    if re.search(r"\b(soneca|adia|adiar|adie|depois|mais|daqui)\b", t):
        if "soneca" in t or re.search(r"\b(adia|adiar|adie)\b", t) or re.search(r"\bmin|minuto|hora\b", t):
            n = _minutos(t)
            return ("soneca", max(1, min(60, n if n else 5)))
    return None


def tocando():
    """Alarmes tocando agora (agenda + v12: despertadores/lembretes fixos/timers + alarme de teste do painel)."""
    try:
        from server import despertador
        extras = despertador.tocando()
    except Exception:
        extras = []
    return agenda.alarmes_tocando() + extras + eventos.alarmes_teste()


def janela_voz(agora=None):
    """Alarme que começou a tocar há menos de JANELA_VOZ_S: (chave, segundos que faltam, id do toque) ou None.
    O id muda quando a soneca vence e o alarme toca de novo."""
    agora = agora or time.time()
    melhor = None
    for a in tocando():
        resta = JANELA_VOZ_S - (agora - float(a.get("desde") or 0))
        if resta > 1 and (melhor is None or resta > melhor[1]):
            melhor = (a["chave"], resta, "%s#%s" % (a["chave"], a.get("desde")))
    return melhor


def responder(chave, acao, minutos=10, ip="", origem="painel"):
    """Dispensa ou adia UM alarme (mesmo caminho dos botões SONECA/DISPENSAR). Levanta KeyError/AgendaErro."""
    if acao not in ("dispensar", "soneca"):
        raise agenda.AgendaErro("Ação deve ser dispensar ou soneca")
    from server import despertador
    if isinstance(chave, str) and chave.startswith("teste@"):
        if not eventos.responder_teste(chave):
            raise KeyError(chave)
    elif despertador.e_chave(chave):                  # v12
        try:
            despertador.responder(chave, acao, minutos)
        except despertador.DespertadorErro as e:
            raise agenda.AgendaErro(str(e))
    else:
        agenda.responder_alarme(chave, acao, minutos)
    notificacao_pc.parar_fala()
    detalhe = "%s%s" % (str(chave)[:40], " %s min" % str(minutos)[:4] if acao == "soneca" else "")
    if origem != "painel":
        detalhe += " (por %s)" % origem
    registrar("alarme_" + acao, ip, detalhe)
    return True


def responder_todos(acao, minutos=5, ip="", origem="voz"):
    """Dispensa/adia todos os alarmes que estão tocando. Devolve quantos."""
    n = 0
    for a in tocando():
        try:
            responder(a["chave"], acao, minutos, ip, origem)
            n += 1
        except (KeyError, agenda.AgendaErro):
            pass
    return n


def tratar_voz(texto, ip="", origem="voz"):
    """Atalho local (sem IA): se há alarme tocando e a frase é "para"/"soneca"/"mais 10 minutos",
    resolve na hora e devolve a frase de confirmação. Senão devolve None."""
    cmd = comando_voz(texto)
    if cmd is None:
        return None
    try:
        lista = tocando()
    except Exception:
        return None
    if not lista:
        return None
    acao, minutos = cmd
    n = responder_todos(acao, minutos or 5, ip, origem)
    if not n:
        return None
    eventos.sucesso()
    if acao == "dispensar":
        return "Alarme desligado." if n == 1 else "Alarmes desligados."
    return "Beleza, toco de novo em %d minuto%s." % (minutos, "" if minutos == 1 else "s")
