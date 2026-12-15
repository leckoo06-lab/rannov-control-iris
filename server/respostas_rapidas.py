"""Respostas rápidas SEM IA — RANNOV CONTROL v12.4.

Perguntas simples que não precisam de cérebro nenhum: hora, data, clima e "o que eu tenho na agenda".
Respondidas direto pelo PC: instantâneo, sem chance de o modelo falar código ou inventar número.
Criar/marcar compromisso continua com a IA (ela entende "amanhã às 2 da tarde").
Só pega frases curtas e claras; qualquer coisa diferente segue para a IA normalmente.
"""
import random
import re
from datetime import date, datetime, timedelta

from server.comando import norm, _preparar

DIAS = ["segunda-feira", "terça-feira", "quarta-feira", "quinta-feira", "sexta-feira", "sábado", "domingo"]
MESES = ["janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto", "setembro", "outubro", "novembro", "dezembro"]

_CRIAR = re.compile(r"\b(marca|marcar|agenda (pra|para|ai|isso|uma|um)|agendar|agende|cria|criar|coloca|colocar|poe|bota|anota|anotar|lembra|lembrar|lembre|desmarca|apaga|cancela|muda|adiciona)\b")
_HORA = re.compile(r"^(e |me )?(que horas (sao|e|eh|seria)|quantas horas|(fala|diz|fala ai|diz ai) (a|as) horas?|horas)( agora| ai| por favor)?$")
_DATA = re.compile(r"^(que dia (e|eh) hoje|hoje (e|eh) que dia|qual (e |eh )?a data( de hoje)?|que dia (e|eh) amanha|qual (e |eh )?o dia de hoje|em que dia (estamos|a gente ta))$")
_CLIMA = re.compile(r"\b(clima|previsao do tempo|previsao|como (ta|esta|vai estar|vai ficar|fica) o tempo|vai chover|ta chovendo|esta chovendo|chuva|vai fazer (frio|calor)|(ta|esta) (frio|calor)|qual (e |eh )?a temperatura|temperatura (la fora|hoje|agora|amanha|de hoje|de amanha|aqui|em \w+))\b")
_QUIETA = re.compile(r"^(agora nao|agora nao da|depois a gente (conversa|fala)|fica quieta( um pouco)?|me deixa (quieto|em paz)( um pouco)?|"
                     r"para de puxar (assunto|papo)|nao (puxa|puxe) (assunto|papo)( agora)?|silencio( um pouco)?|me da um tempo)$")
_rng = random.Random()
_NAO_CLIMA = re.compile(r"\b(cpu|gpu|placa|pc|computador|processador|ssd|disco|memoria)\b")
_AGENDA = re.compile(r"\b(o que (eu )?tenho|tenho (algum|alguma|algo|compromisso|reuniao|evento)|minha agenda|meus compromissos|o que tem na (minha )?agenda|como (ta|esta) (a )?(minha )?agenda|agenda (de )?(hoje|amanha|da semana))\b")


def _n(v):
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return int(round(f))


def frase_clima(p, dia=0):
    """Frase falada a partir do clima.previsao(). dia=0 hoje (com 'agora'), 1 amanhã."""
    cidade = (p.get("cidade") or "").split(" - ")[0] or "aqui"
    dias = p.get("dias") or []
    if dia == 1 and len(dias) > 1:
        d = dias[1]
        t = "Amanhã em %s: %s, mínima de %s e máxima de %s graus" % (cidade, d.get("condicao") or "?", _n(d.get("min_c")), _n(d.get("max_c")))
        if (d.get("chuva_prob_max_pct") or 0) >= 30:
            t += ", com %s%% de chance de chuva" % _n(d.get("chuva_prob_max_pct"))
        return t + "."
    a = p.get("agora") or {}
    t = "Agora em %s: %s graus, %s" % (cidade, _n(a.get("temperatura_c")), a.get("condicao") or "?")
    s = _n(a.get("sensacao_c"))
    if s is not None and abs(s - (_n(a.get("temperatura_c")) or s)) >= 2:
        t += ", sensação de %s" % s
    t += "."
    if dias:
        d = dias[0]
        t += " Hoje vai de %s a %s graus" % (_n(d.get("min_c")), _n(d.get("max_c")))
        pr = d.get("chuva_prob_max_pct") or 0
        t += (", com %s%% de chance de chuva." % _n(pr)) if pr >= 30 else ", sem previsão de chuva."
    return t


def _quando_txt(dia_iso, hora):
    try:
        d = date.fromisoformat(dia_iso)
    except (TypeError, ValueError):
        return ""
    dif = (d - date.today()).days
    base = {0: "hoje", 1: "amanhã"}.get(dif) or "%s, dia %d" % (DIAS[d.weekday()], d.day)
    if hora:
        try:
            h, m = (int(x) for x in str(hora).split(":")[:2])
            base += " às %dh%s" % (h, "%02d" % m if m else "")
        except ValueError:
            pass
    return base


def _agenda(n):
    from server import agenda
    hoje = date.today()
    if "amanha" in n:
        de = ate = hoje + timedelta(days=1)
        rotulo = "amanhã"
    elif "semana" in n:
        de, ate = hoje, hoje + timedelta(days=6)
        rotulo = "nos próximos 7 dias"
    else:
        de = ate = hoje
        rotulo = "hoje"
    itens = [o for o in agenda.ocorrencias(de.isoformat(), ate.isoformat()) if not o.get("feito")]
    if not itens:
        return "Você não tem nada na agenda %s." % rotulo
    itens.sort(key=lambda o: (o.get("dia") or "", o.get("hora") or "99"))
    partes = ["%s %s" % (o.get("titulo"), _quando_txt(o.get("dia"), o.get("hora"))) for o in itens[:5]]
    extra = " e mais %d." % (len(itens) - 5) if len(itens) > 5 else "."
    return "Na agenda %s: %s%s" % (rotulo, "; ".join(partes), extra)


def responder(texto):
    """(resposta, ferramenta) se for pergunta simples; senão None."""
    n = _preparar(texto)
    if not n:
        return None
    if len(n.split()) > 12:                          # v13.3: frase longa só pode ser pedido de agenda
        from server import agenda_voz
        return agenda_voz.responder(texto)
    if _QUIETA.search(n):                            # v12.4: "agora não, Íris" -> sem puxar papo por 3 h
        from server import cuidador
        cuidador.pausar(3)
        return _rng.choice(["Tá bom, fico quietinha. É só me chamar.", "Beleza, não te atrapalho. Tô aqui se precisar.",
                            "Combinado, vou ficar na minha um tempo."]), "cuidador_pausa"
    from server import ingles                        # v12.4: liga/desliga a professora de inglês
    cmd = ingles.frase_de_comando(n)
    if cmd == "ligar":
        ingles.definir(True)
        return ingles.abertura(), "ingles_modo"
    if cmd == "desligar":
        if ingles.ligado():
            ingles.definir(False)
            return "Fechado, voltei pro português! Mandou bem hoje.", "ingles_modo"
        return None
    from server import utilidades                    # v12.4: timers, lembretes, despertador, áudio por app, telas, contas
    u = utilidades.responder(texto)
    if u is not None:
        return u
    from server import agenda_voz                    # v13.3: marcar/consultar/conferir/desmarcar pelo código
    ag = agenda_voz.responder(texto)
    if ag is not None:
        return ag
    if _HORA.search(n):
        agora = datetime.now()
        return "São %dh%s." % (agora.hour, "%02d" % agora.minute if agora.minute else ""), "hora"
    if _DATA.search(n):
        d = date.today() + (timedelta(days=1) if "amanha" in n else timedelta())
        return "%s é %s, %d de %s." % ("Amanhã" if "amanha" in n else "Hoje", DIAS[d.weekday()], d.day, MESES[d.month - 1]), "data"
    if _CRIAR.search(n):
        return None                                  # pedido para criar/mudar algo: a IA cuida
    if _CLIMA.search(n) and not _NAO_CLIMA.search(n):
        from server import clima
        try:
            p = clima.previsao()
        except clima.Indisponivel as e:
            return "Não consegui ver o clima agora (%s)." % e.motivo, "clima_agora"
        return frase_clima(p, 1 if "amanha" in n else 0), "clima_agora"
    if _AGENDA.search(n):
        return _agenda(n), "agenda_listar"
    return None


def tentar(texto, origem="painel", registrar=None, ao_texto=None):
    """Mesmo formato de dict do ia.conversar, ou None."""
    try:
        r = responder(texto)
    except Exception:
        return None                                  # na dúvida, deixa a IA responder
    if r is None:
        return None
    resposta, ferramenta = r
    from server import ia, memoria
    if ao_texto is not None:
        ao_texto(resposta)
    try:
        with ia._trava_conversa("luther"):
            memoria.adicionar_troca(origem, texto, resposta, ferramentas=[ferramenta])
    except Exception:
        pass
    if registrar:
        try:
            registrar("ia_local", "origem=%s; resposta rápida %s (sem IA)" % (origem, ferramenta))
        except Exception:
            pass
    return {"resposta": resposta, "ferramentas": [ferramenta], "tokens": {"entrada": 0, "saida": 0, "cache": 0},
            "pedidos_painel": [], "nome": ia.ler_cfg()["nome"], "cancelado": False, "local": "resposta_rapida",
            "cerebro": "comando", "encerrar": False, "turno_ferramentas": [{"nome": ferramenta, "erro": False}]}
