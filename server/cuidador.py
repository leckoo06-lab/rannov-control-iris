"""Cuidador 24h da Íris — RANNOV CONTROL v12: check-ins leves, briefing da manhã e alertas proativos.

Regras (config/cuidador.json, editável no painel em CONFIGURAÇÕES > ROTINA):
  * Check-ins curtos e espaçados ao acaso ("já tomou água?", almoço/janta, trabalho em andamento,
    descanso se estiver acordado muito tarde). Nunca em sequência: intervalo aleatório (frequência),
    limite por dia, horário de silêncio, modo DORMIR, modo jogo / jogo na frente e Íris ocupado.
    Se o PC está parado há mais de 15 min (ninguém no teclado/mouse), não fala para a sala vazia.
  * Briefing da manhã (hora configurável): data, clima (se ligado), agenda e lembretes do dia. Montado
    aqui no PC com dados reais, sem IA. Se algo não estiver disponível, diz que não está.
  * Alertas proativos: chuva chegando (Open-Meteo, se ligado), compromisso da agenda em ~30 min (sem
    lembrete próprio) e PC quente (só com leitura REAL acima do limite crítico; sem leitura = nada).
Tudo vai para o log (tipo do aviso; nada de conteúdo pessoal além do texto curto do aviso).
"""
import os
import random
import re
import threading
import time
from datetime import datetime, timedelta

from server import eventos, notificacao_pc
from server.configuracao import _ler_json, _gravar_json
from server.plataforma import PASTA_CONFIG, PASTA_DADOS
from server.registro import registrar

ARQUIVO = os.path.join(PASTA_CONFIG, "cuidador.json")
ARQ_ESTADO = os.path.join(PASTA_DADOS, "cuidador_estado.json")
INTERVALO_TICK = 30
FREQUENCIAS = {"baixa": (90, 180), "media": (60, 120), "alta": (40, 80)}
TIPOS = ("agua", "refeicao", "trabalho", "descanso")
PADRAO = {
    "ligado": True, "falar_no_pc": True, "silencio_inicio": "23:30", "silencio_fim": "08:00", "frequencia": "media",
    "max_por_dia": 8, "tipos": {t: True for t in TIPOS}, "descanso_apos": "00:30",
    "briefing": {"ligado": True, "hora": "07:30", "falar": True},
    "alertas": {"chuva": True, "compromissos": True, "pc_quente": True},
}
FRASES = {
    "agua": ["Já tomou água, Mr. Rannov?", "Ô parceiro, bora uma água?", "Pausa rápida: já bebeu água hoje?",
             "Hidratação em dia? Um copo d'água cai bem agora.", "Mr. Rannov, cadê a água?"],
    "almoco": ["Já almoçou, Mr. Rannov?", "Hora do rango: já comeu alguma coisa?", "Bora almoçar? Saco vazio não para em pé."],
    "janta": ["Já jantou, Mr. Rannov?", "E a janta, já rolou?", "Bora comer alguma coisa? Já tá no horário da janta."],
    "trabalho": ["Tem algum trabalho em andamento? Quer que eu ajude a puxar o próximo passo?",
                 "Como tá o corre hoje? Quer organizar o próximo passo?",
                 "Mr. Rannov, algum projeto parado que dá pra destravar hoje? Um passo pequeno já vale."],
    "descanso": ["Mr. Rannov, já tá tarde. Que tal fechar por hoje e descansar?",
                 "Passou da meia-noite, parceiro. Amanhã a cabeça rende mais. Bora descansar?",
                 "Tá tarde, Mr. Rannov. Salva o que tá fazendo e vai dormir, que amanhã tem mais."],
}
_RE_HORA = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
_trava = threading.RLock()
_thread = None
_quente = {"cpu": 0, "gpu": 0}
_ultima_iniciativa = {"texto": "", "quando": 0.0}
_rng = random.Random()


# ---------------------------------------------------------------- config
def ler_cfg():
    d = _ler_json(ARQUIVO) or {}
    cfg = {k: (dict(v) if isinstance(v, dict) else v) for k, v in PADRAO.items()}
    for k in ("ligado", "falar_no_pc"):
        if isinstance(d.get(k), bool):
            cfg[k] = d[k]
    for k in ("silencio_inicio", "silencio_fim", "descanso_apos"):
        if isinstance(d.get(k), str) and _RE_HORA.match(d[k]):
            cfg[k] = d[k]
    if d.get("frequencia") in FREQUENCIAS:
        cfg["frequencia"] = d["frequencia"]
    if isinstance(d.get("max_por_dia"), int) and not isinstance(d.get("max_por_dia"), bool) and 0 <= d["max_por_dia"] <= 20:
        cfg["max_por_dia"] = d["max_por_dia"]
    for grupo, chaves in (("tipos", TIPOS), ("alertas", ("chuva", "compromissos", "pc_quente"))):
        if isinstance(d.get(grupo), dict):
            for t in chaves:
                if isinstance(d[grupo].get(t), bool):
                    cfg[grupo][t] = d[grupo][t]
    b = d.get("briefing")
    if isinstance(b, dict):
        for k in ("ligado", "falar"):
            if isinstance(b.get(k), bool):
                cfg["briefing"][k] = b[k]
        if isinstance(b.get("hora"), str) and _RE_HORA.match(b["hora"]):
            cfg["briefing"]["hora"] = b["hora"]
    return cfg


def salvar_cfg(mud):
    """Aceita só chaves conhecidas, com validação. Devolve a config nova."""
    if not isinstance(mud, dict) or not mud:
        raise ValueError("nada para salvar")
    with _trava:
        d = _ler_json(ARQUIVO) or {}
        for k, v in mud.items():
            if k in ("ligado", "falar_no_pc"):
                if not isinstance(v, bool):
                    raise ValueError("%s: true/false" % k)
                d[k] = v
            elif k in ("silencio_inicio", "silencio_fim", "descanso_apos"):
                if not isinstance(v, str) or not _RE_HORA.match(v):
                    raise ValueError("%s: hora HH:MM" % k)
                d[k] = v
            elif k == "frequencia":
                if v not in FREQUENCIAS:
                    raise ValueError("frequência: baixa, media ou alta")
                d[k] = v
            elif k == "max_por_dia":
                if isinstance(v, bool) or not isinstance(v, int) or not 0 <= v <= 20:
                    raise ValueError("máximo por dia de 0 a 20")
                d[k] = v
            elif k in ("tipos", "alertas", "briefing"):
                if not isinstance(v, dict):
                    raise ValueError("%s inválido" % k)
                atual = dict(d.get(k) or {})
                validas = {"tipos": TIPOS, "alertas": ("chuva", "compromissos", "pc_quente"), "briefing": ("ligado", "falar", "hora")}[k]
                for kk, vv in v.items():
                    if kk not in validas:
                        raise ValueError("opção inválida: %s.%s" % (k, kk))
                    if kk == "hora":
                        if not isinstance(vv, str) or not _RE_HORA.match(vv):
                            raise ValueError("hora do briefing HH:MM")
                    elif not isinstance(vv, bool):
                        raise ValueError("%s.%s: true/false" % (k, kk))
                    atual[kk] = vv
                d[k] = atual
            else:
                raise ValueError("opção inválida: %s" % k)
        _gravar_json(ARQUIVO, d)
    return ler_cfg()


def _estado():
    d = _ler_json(ARQ_ESTADO) or {}
    hoje = time.strftime("%Y-%m-%d")
    if d.get("dia") != hoje:
        d = {"dia": hoje, "n_hoje": 0, "proximo_ts": d.get("proximo_ts"), "ultimos": d.get("ultimos") or {},
             "briefing_dia": d.get("briefing_dia"), "alertas": d.get("alertas") or {}, "descanso_noite": d.get("descanso_noite"),
             "feitos_hoje": [], "pausa_ate": d.get("pausa_ate"), "perguntados": d.get("perguntados") or []}
    for k, p in (("ultimos", {}), ("alertas", {}), ("feitos_hoje", [])):
        if not isinstance(d.get(k), type(p)):
            d[k] = p
    return d


def _gravar_estado(d):
    _gravar_json(ARQ_ESTADO, d)


# ---------------------------------------------------------------- utilidades
def _min(hhmm):
    h, m = map(int, hhmm.split(":"))
    return h * 60 + m


def em_silencio(cfg, agora):
    a, b, x = _min(cfg["silencio_inicio"]), _min(cfg["silencio_fim"]), agora.hour * 60 + agora.minute
    return (a <= x or x < b) if a > b else (a <= x < b)


def _jogo_na_frente():
    try:
        from server import ajustes_jogo
        if ajustes_jogo.estado_modo().get("ativo"):
            return True
    except Exception:
        pass
    try:
        from server import jogo_atual
        if jogo_atual.suportado():
            j = (jogo_atual.detectar() or {}).get("jogo")
            return bool(isinstance(j, dict) and j.get("em_frente"))
    except Exception:
        pass
    return False


def _ocupado():
    try:
        from server import alarmes
        if alarmes.tocando():
            return True
    except Exception:
        pass
    if eventos.ler_assistente()["estado"] in ("ouvindo", "pensando", "falando"):
        return True
    try:
        return bool(notificacao_pc.falando())
    except Exception:
        return False


def _falar_permitido(cfg):
    if not cfg["falar_no_pc"]:
        return False
    try:
        from server import voz
        return bool(voz.ler_cfg()["falar_respostas_pc"])
    except Exception:
        return True


def entregar(tipo, texto, cfg=None, falar=True, motivo_log=""):
    """Mostra o aviso nos painéis e (se permitido) fala no PC. Registra no log."""
    cfg = cfg or ler_cfg()
    eventos.aviso(tipo, texto)
    falou = False
    if falar and _falar_permitido(cfg) and not _jogo_na_frente():
        try:
            notificacao_pc.falar(texto)
            falou = True
        except Exception:
            pass
    if tipo in ("checkin", "briefing") and falou:
        with _trava:
            _ultima_iniciativa.update(texto=texto, quando=time.time())
    registrar("cuidador_" + tipo, "", (motivo_log or texto)[:200], "falado" if falou else "só no painel")
    return falou


def ultima_iniciativa(max_s=300):
    """O que a Íris puxou por conta própria há menos de max_s (para a IA entender "já tomei")."""
    with _trava:
        if _ultima_iniciativa["texto"] and time.time() - _ultima_iniciativa["quando"] < max_s:
            return _ultima_iniciativa["texto"], int(time.time() - _ultima_iniciativa["quando"])
    return None


def janela_resposta(max_s=15):
    """Segundos restantes para responder ao último check-in falado SEM "Ei, Íris" (escuta fluida)."""
    u = ultima_iniciativa(max_s + 30)
    if not u:
        return 0
    try:
        if notificacao_pc.falando():
            return max_s
    except Exception:
        pass
    return max(0, max_s - max(0, u[1] - 4))


# ---------------------------------------------------------------- check-ins
def _escolher(cfg, est, agora, modo):
    x = agora.hour * 60 + agora.minute
    ult = est["ultimos"]
    ts = agora.timestamp()
    feitos = est["feitos_hoje"]
    opcoes = []
    if cfg["tipos"]["agua"] and ts - float(ult.get("agua") or 0) > 90 * 60:
        opcoes += ["agua"] * 3
    if cfg["tipos"]["refeicao"]:
        if 11 * 60 + 30 <= x <= 13 * 60 + 30 and "almoco" not in feitos:
            opcoes += ["almoco"] * 4
        if 19 * 60 <= x <= 21 * 60 and "janta" not in feitos:
            opcoes += ["janta"] * 4
    if cfg["tipos"]["trabalho"] and modo != "dormir":
        if 14 * 60 <= x <= 18 * 60 + 30 and "trabalho" not in feitos:
            opcoes += ["trabalho"] * 2
        if modo == "trabalho" and 9 * 60 + 30 <= x <= 11 * 60 + 30 and "trabalho_manha" not in feitos:
            opcoes += ["trabalho_manha"] * 2
    return _rng.choice(opcoes) if opcoes else None


def _agendar(cfg, est, agora):
    a, b = FREQUENCIAS[cfg["frequencia"]]
    est["proximo_ts"] = agora.timestamp() + _rng.uniform(a, b) * 60


def tick_checkin(agora=None, cfg=None):
    """Um passo do relógio dos check-ins. Devolve o tipo entregue ou um motivo (str) ou None."""
    agora = agora or datetime.now()
    cfg = cfg or ler_cfg()
    from server import modos
    modo = modos.atual()
    if not cfg["ligado"]:
        return "desligado"
    with _trava:
        est = _estado()
        if not est.get("proximo_ts"):
            _agendar(cfg, est, agora)
            _gravar_estado(est)
            return "agendado"
        ocioso = _ocioso()
        # descanso: madrugada, PC em uso de verdade, uma vez por noite
        if (cfg["tipos"]["descanso"] and modo != "dormir" and _apos_descanso(cfg, agora) and ocioso is not None and ocioso < 300
                and est.get("descanso_noite") != _noite(agora) and not _jogo_na_frente() and not _ocupado()):
            est["descanso_noite"] = _noite(agora)
            _gravar_estado(est)
            entregar("checkin", _frase_viva("descanso", agora), cfg, motivo_log="descanso")
            return "descanso"
        if modo == "dormir":
            return "modo dormir"
        if em_silencio(cfg, agora):
            return "silêncio"
        if agora.timestamp() < float(est.get("pausa_ate") or 0):     # v12.4: "agora não, Íris"
            return "pausado pelo dono"
        if agora.timestamp() < est["proximo_ts"]:
            return None
        if est["n_hoje"] >= cfg["max_por_dia"]:
            return "limite do dia"
        if _jogo_na_frente():
            est["proximo_ts"] = agora.timestamp() + 20 * 60
            _gravar_estado(est)
            return "jogo"
        if _ocupado():
            est["proximo_ts"] = agora.timestamp() + 5 * 60
            _gravar_estado(est)
            return "ocupado"
        if ocioso is not None and ocioso > 15 * 60:
            est["proximo_ts"] = agora.timestamp() + 10 * 60
            _gravar_estado(est)
            return "ninguém no PC"
        tipo = _escolher(cfg, est, agora, modo)
        comp = _compromisso_para_perguntar(est, agora)              # v12.4: "e aí, como foi a reunião?"
        if comp is not None and (tipo is None or _rng.random() < 0.7):
            tipo = "acompanhamento"
            est.setdefault("perguntados", []).append(comp["chave"])
            est["perguntados"] = est["perguntados"][-30:]
        _agendar(cfg, est, agora)
        if tipo is None:
            _gravar_estado(est)
            return "nada a perguntar agora"
        est["n_hoje"] += 1
        chave = "agua" if tipo == "agua" else tipo
        est["ultimos"][chave] = agora.timestamp()
        if tipo != "agua":
            est["feitos_hoje"].append(tipo)
        _gravar_estado(est)
    frase = _frase_viva(tipo, agora, comp if tipo == "acompanhamento" else None)
    entregar("checkin", frase, cfg, motivo_log=tipo)
    return tipo


# ---------------------------------------------------------------- v12.4: check-ins com contexto (IA local)
_PEDIDOS = {
    "agua": "Lembre ele de beber água, de um jeito diferente e leve.",
    "almoco": "Pergunte se ele já almoçou, puxando um papo leve sobre comida.",
    "janta": "Pergunte o que tem para o jantar ou se ele já jantou, como uma amiga curiosa.",
    "trabalho": "Pergunte como está o trabalho/projeto de hoje e ofereça ajuda com o próximo passo pequeno.",
    "trabalho_manha": "Bom começo de dia de trabalho: pergunte qual é a prioridade de hoje.",
    "descanso": "Já está tarde da noite: sugira com carinho fechar o dia e descansar, sem sermão.",
}


def _compromisso_para_perguntar(est, agora):
    """Compromisso da agenda que terminou há 30 min a 4 h e ainda não foi perguntado. {chave, titulo} ou None."""
    try:
        from server import agenda
        hoje = agora.date().isoformat()
        for o in agenda.ocorrencias(hoje, hoje):
            if o.get("tipo") != "evento" or not o.get("hora"):
                continue
            h, m = map(int, o["hora"].split(":"))
            ini = agora.replace(hour=h, minute=m, second=0, microsecond=0)
            passou = (agora - ini).total_seconds() / 60
            chave = "%s@%s" % (o.get("id"), hoje)
            if 60 <= passou <= 300 and chave not in (est.get("perguntados") or []):
                return {"chave": chave, "titulo": o.get("titulo") or "compromisso"}
    except Exception:
        pass
    return None


def _contexto_agora(agora):
    partes = ["Agora: %s, %s." % (agora.strftime("%H:%M"), ["segunda", "terça", "quarta", "quinta", "sexta", "sábado", "domingo"][agora.weekday()])]
    try:
        from server import agenda
        hoje = agora.date().isoformat()
        its = [o for o in agenda.ocorrencias(hoje, hoje) if not o.get("feito")]
        if its:
            partes.append("Agenda de hoje: " + "; ".join("%s %s" % (o.get("hora") or "", o.get("titulo")) for o in its[:4]))
    except Exception:
        pass
    try:
        from server import clima
        p = clima.previsao()
        partes.append("Clima: %s graus, %s." % (round(p["agora"]["temperatura_c"]), p["agora"]["condicao"]))
    except Exception:
        pass
    try:
        from server import memoria
        rec = [m for m in memoria.mensagens_recentes(400, max_mensagens=4) if m.get("role") == "user"]
        if rec:
            partes.append("Última coisa que ele falou com você: " + str(rec[-1].get("content"))[:160])
    except Exception:
        pass
    return "\n".join(partes)


def _frase_viva(tipo, agora, comp=None):
    """Frase gerada na hora pela IA local, com contexto. Sem IA (ou se falhar): uma das frases fixas."""
    if tipo == "acompanhamento" and comp:
        pedido = "Ele teve '%s' hoje mais cedo. Pergunte com interesse genuíno como foi." % comp["titulo"]
        reserva = "E aí, como foi %s?" % comp["titulo"].lower()
    else:
        pedido = _PEDIDOS.get(tipo, _PEDIDOS["agua"])
        reserva = _rng.choice(FRASES["trabalho" if tipo.startswith("trabalho") else tipo])
    try:
        from server import cerebro_local
        return cerebro_local.frase_curta(pedido, _contexto_agora(agora))
    except Exception:
        return reserva


def pausar(horas=2.0):
    """'Agora não, Íris': sem check-ins por algumas horas (alertas importantes e alarmes continuam)."""
    with _trava:
        est = _estado()
        est["pausa_ate"] = time.time() + float(horas) * 3600
        _gravar_estado(est)
    registrar("cuidador_pausa", "", "check-ins pausados por %.1f h" % horas, "ok")


def _ocioso():
    try:
        from server import pc_extras
        return pc_extras.segundos_ocioso()
    except Exception:
        return None


def _apos_descanso(cfg, agora):
    x = agora.hour * 60 + agora.minute
    d = _min(cfg["descanso_apos"])
    return d <= x < 5 * 60 if d < 5 * 60 else (x >= d or x < 5 * 60)


def _noite(agora):
    return (agora - timedelta(hours=12)).strftime("%Y-%m-%d")


# ---------------------------------------------------------------- briefing
DIAS = ["segunda", "terça", "quarta", "quinta", "sexta", "sábado", "domingo"]
MESES = ["janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto", "setembro", "outubro", "novembro", "dezembro"]


def _num(v, casas=0):
    if v is None:
        return None
    v = round(float(v), casas)
    return str(int(v)) if casas == 0 or float(v).is_integer() else str(v).replace(".", ",")


def montar_briefing(agora=None):
    """Texto do briefing (para falar) + partes (para o painel). Só dados reais; o que faltar é dito."""
    agora = agora or datetime.now()
    partes = {}
    saud = "Bom dia" if agora.hour < 12 else ("Boa tarde" if agora.hour < 18 else "Boa noite")
    frases = ["%s, Mr. Rannov! Hoje é %s, %d de %s." % (saud, DIAS[agora.weekday()], agora.day, MESES[agora.month - 1])]
    from server import clima
    try:
        p = clima.previsao()
        a = p["agora"]
        hoje = p["dias"][0] if p["dias"] else {}
        t = "Agora faz %s graus, %s" % (_num(a["temperatura_c"]), a["condicao"])
        if hoje.get("max_c") is not None:
            t += "; máxima de %s" % _num(hoje["max_c"])
        if hoje.get("chuva_prob_max_pct") is not None:
            t += " e chance de chuva de %s%%" % _num(hoje["chuva_prob_max_pct"])
        frases.append(t + ".")
        partes["clima"] = p
    except clima.Indisponivel as e:
        partes["clima"] = None
        frases.append("Previsão do tempo indisponível (%s)." % e.motivo.split(" (")[0])
    from server import agenda
    try:
        oc = [o for o in agenda.ocorrencias(agora.date().isoformat(), agora.date().isoformat()) if not o.get("feito")]
    except Exception:
        oc = []
    partes["agenda"] = oc
    if oc:
        itens = ["%s%s" % ((o["hora"] + " ") if o.get("hora") else "", o["titulo"]) for o in oc[:4]]
        frases.append("Na agenda: %s%s." % ("; ".join(itens), " e mais %d" % (len(oc) - 4) if len(oc) > 4 else ""))
    else:
        frases.append("Agenda livre hoje.")
    from server import despertador
    try:
        prox = [x for x in despertador.proximos(18, agora) if x["quando"][:10] == agora.date().isoformat() and x["fixo"] in ("lixo", "louca")]
    except Exception:
        prox = []
    partes["lembretes"] = prox
    if any(x["fixo"] == "lixo" for x in prox):
        frases.append("Hoje é dia de lixo: o caminhão passa entre 19 e 22 horas.")
    try:
        from server import integracoes
        if integracoes.ligada("cotacao"):
            c = clima.cotacao(["USD"])["cotacoes"][0]
            frases.append("Dólar a %s reais." % _num(c["em_reais"], 2))
            partes["dolar"] = c
    except Exception:
        pass
    return {"texto": " ".join(frases), "partes": partes}


def tick_briefing(agora=None, cfg=None):
    agora = agora or datetime.now()
    cfg = cfg or ler_cfg()
    b = cfg["briefing"]
    if not b["ligado"]:
        return None
    from server import modos
    if modos.atual() == "dormir":
        return None
    x = agora.hour * 60 + agora.minute
    if not _min(b["hora"]) <= x < 12 * 60:
        return None
    with _trava:
        est = _estado()
        if est.get("briefing_dia") == agora.date().isoformat():
            return None
        ocioso = _ocioso()
        if ocioso is not None and ocioso > 120:
            return "esperando alguém no PC"
        if _ocupado():
            return "ocupado"
        est["briefing_dia"] = agora.date().isoformat()
        _gravar_estado(est)
    br = montar_briefing(agora)
    entregar("briefing", br["texto"], cfg, falar=b["falar"], motivo_log="briefing da manhã")
    return "briefing"


def _auto_acordar(cfg, agora):
    """Modo dormir volta a normal sozinho no fim do horário de silêncio."""
    from server import modos
    st = modos.estado()
    if st["modo"] != "dormir" or not st.get("desde"):
        return
    fim = agora.replace(hour=_min(cfg["silencio_fim"]) // 60, minute=_min(cfg["silencio_fim"]) % 60, second=0, microsecond=0)
    if agora >= fim and datetime.fromtimestamp(st["desde"]) < fim:
        modos.definir("normal", "cuidador (fim do horário de silêncio)")


# ---------------------------------------------------------------- alertas proativos
def _alerta_uma_vez(est, chave, validade_s, agora):
    ts = agora.timestamp()
    if ts - float(est["alertas"].get(chave) or 0) < validade_s:
        return False
    est["alertas"][chave] = ts
    for k in [k for k, v in est["alertas"].items() if ts - float(v) > 2 * 86400]:
        est["alertas"].pop(k, None)
    return True


def _erro_alerta(e):
    import traceback
    registrar("cuidador_erro", "", "%s: %s" % (e.__class__.__name__, str(e)[:160]), "ignorado")
    if os.environ.get("RANNOV_DEPURAR_CUIDADOR") == "1":
        traceback.print_exc()


def tick_alertas(agora=None, cfg=None):
    agora = agora or datetime.now()
    cfg = cfg or ler_cfg()
    from server import modos
    modo = modos.atual()
    silencio = em_silencio(cfg, agora) or modo == "dormir"
    entregues = []
    # PC quente (leitura real, 2 leituras seguidas acima do crítico)
    if cfg["alertas"]["pc_quente"]:
        try:
            from server import telemetria
            from server.afterburner import ler_temperatura_cpu
            lim = _limites()
            tc = ler_temperatura_cpu()
            g = telemetria.ler_gpu() or {}
            tg = g.get("temperatura") if g.get("disponivel") else None
            for nome, valor, critico in (("cpu", tc, lim["cpu_temp_critico"]), ("gpu", tg, lim["gpu_temp_critico"])):
                if isinstance(valor, (int, float)) and valor >= critico:
                    _quente[nome] += 1
                else:
                    _quente[nome] = 0
                if _quente[nome] >= 2:
                    with _trava:
                        est = _estado()
                        ok = _alerta_uma_vez(est, "quente_" + nome, 30 * 60, agora)
                        _gravar_estado(est)
                    if ok:
                        texto = "Atenção, Mr. Rannov: %s a %s graus, acima do limite de %s." % (nome.upper(), _num(valor), _num(critico))
                        try:
                            notificacao_pc.notificar("PC quente · RANNOV", texto)
                        except Exception:
                            pass
                        entregar("pc_quente", texto, cfg, falar=not silencio, motivo_log="%s %s °C (limite %s)" % (nome, valor, critico))
                        entregues.append("pc_quente_" + nome)
        except Exception as e:
            _erro_alerta(e)
    if silencio:
        return entregues
    # compromisso daqui a ~30 min (só os que não têm lembrete próprio)
    if cfg["alertas"]["compromissos"]:
        try:
            from server import agenda
            for o in agenda.ocorrencias(agora.date().isoformat(), agora.date().isoformat()):
                if not o.get("hora") or o.get("lembrete_min") is not None or o.get("feito"):
                    continue
                h, m = map(int, o["hora"].split(":"))
                falta = (agora.replace(hour=h, minute=m, second=0, microsecond=0) - agora).total_seconds() / 60
                if 0 < falta <= 31:
                    with _trava:
                        est = _estado()
                        ok = _alerta_uma_vez(est, "comp_%s_%s" % (o["id"], o["dia"]), 86400, agora)
                        _gravar_estado(est)
                    if ok:
                        entregar("compromisso", "Daqui a %d minutos: %s, às %s." % (round(falta), o["titulo"], o["hora"]), cfg,
                                 motivo_log="compromisso %s às %s" % (o["id"], o["hora"]))
                        entregues.append("compromisso")
        except Exception as e:
            _erro_alerta(e)
    # chuva nas próximas 2 horas
    if cfg["alertas"]["chuva"]:
        try:
            from server import clima, integracoes
            if integracoes.ligada("clima"):
                with _trava:
                    est = _estado()
                    pode = agora.timestamp() - float(est["alertas"].get("chuva_check") or 0) > 30 * 60
                    if pode:
                        est["alertas"]["chuva_check"] = agora.timestamp()
                        _gravar_estado(est)
                if pode:
                    c = clima.chuva_proxima(2, 60)
                    if c:
                        with _trava:
                            est = _estado()
                            ok = _alerta_uma_vez(est, "chuva", 6 * 3600, agora)
                            _gravar_estado(est)
                        if ok:
                            entregar("chuva", "Mr. Rannov, chance de chuva de %s%% por volta das %s. Se tiver roupa no varal, é bom recolher." % (_num(c[1]), c[0]), cfg,
                                     falar=not _jogo_na_frente(), motivo_log="chuva %s%% às %s (Open-Meteo)" % (c[1], c[0]))
                            entregues.append("chuva")
        except Exception as e:
            _erro_alerta(e)
    return entregues


def _limites():
    from server.plataforma import PASTA_PROJETO
    d = _ler_json(os.path.join(PASTA_PROJETO, "config", "alertas.json")) or {}
    return {"cpu_temp_critico": float(d.get("cpu_temp_critico") or 90), "gpu_temp_critico": float(d.get("gpu_temp_critico") or 88)}


# ---------------------------------------------------------------- laço
def tick(agora=None):
    agora = agora or datetime.now()
    cfg = ler_cfg()
    saida = {}
    for nome, f in (("acordar", lambda: _auto_acordar(cfg, agora)), ("briefing", lambda: tick_briefing(agora, cfg)),
                    ("alertas", lambda: tick_alertas(agora, cfg)), ("checkin", lambda: tick_checkin(agora, cfg))):
        try:
            saida[nome] = f()
        except Exception as e:
            saida[nome] = "erro %s" % e.__class__.__name__
    return saida


def _laco():
    time.sleep(20)
    from server import modo_leve
    while True:
        try:
            if not modo_leve.ativo():                 # v13.6: no MODO LEVE não há check-ins/briefing/alertas da IA
                tick()
        except Exception:
            pass
        time.sleep(INTERVALO_TICK)


def iniciar():
    global _thread
    if os.environ.get("RANNOV_SEM_CUIDADOR") == "1":
        return
    if _thread is None or not _thread.is_alive():
        _thread = threading.Thread(target=_laco, daemon=True, name="rannov-cuidador")
        _thread.start()


def estado():
    cfg = ler_cfg()
    est = _estado()
    return {"cfg": cfg, "hoje": {"checkins": est.get("n_hoje", 0), "proximo": est.get("proximo_ts"),
                                 "briefing_feito": est.get("briefing_dia") == time.strftime("%Y-%m-%d")},
            "frequencias": list(FREQUENCIAS)}
