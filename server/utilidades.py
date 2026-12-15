"""Utilidades estilo Alexa da Íris — RANNOV CONTROL v12.4. Tudo SEM IA, direto no PC.

  * leitor de horário e duração falados: "seis e meia", "duas da tarde", "meio-dia", "14h30", "uma hora e meia",
    "2 minutos e 30 segundos", "meia hora"
  * timers com nome ("timer de 20 minutos pro arroz"), "quanto falta (pro arroz)?", "quais timers?"
  * lembrete relativo: "me lembra daqui a 30 minutos de tirar o bolo"
  * despertador: "me acorda às 6 e meia" (uma vez, vai para a agenda com alarme) e "todo dia às 6" (despertador fixo)
  * próximo compromisso, "como tá o PC", contas ("quanto é 15% de 230")
  * áudio por programa: "chrome em 50 e brave em 100", "silencia o chrome", "quem tá tocando som?"
  * saída de som: "som no fone"
  * telas: "manda o chrome pra tela 2", "maximiza/minimiza o chrome", "só a tela 1", "estende/duplica as telas"
responder(texto) -> (fala, ferramenta) ou None. Funções públicas também viram ferramentas da IA.
"""
import ctypes
import re
import subprocess
import time
from datetime import date, datetime, timedelta

from server.comando import norm, _preparar, NUMEROS

# ---------------------------------------------------------------- números e horas falados
_NUM_EXTRA = {"meia": 30, "quinze": 15, "vinte e cinco": 25, "trinta e cinco": 35, "quarenta e cinco": 45, "cinquenta e cinco": 55}
_RE_NUMS = "|".join(sorted(list(NUMEROS) + list(_NUM_EXTRA), key=len, reverse=True))


def numero(s):
    """'20' / 'vinte' / 'vinte e cinco' / 'meia' -> int ou None."""
    s = norm(s)
    if not s:
        return None
    if s.isdigit():
        return int(s)
    if s in _NUM_EXTRA:
        return _NUM_EXTRA[s]
    if s in NUMEROS:
        return NUMEROS[s]
    partes = [p for p in s.split(" e ") if p]
    if len(partes) == 2 and all(p in NUMEROS for p in partes):
        return NUMEROS[partes[0]] + NUMEROS[partes[1]]
    return None


_N = r"(\d{1,3}|(?:%s)(?: e (?:%s))?)" % (_RE_NUMS, _RE_NUMS)
_RE_DUR = re.compile(r"(?:(%s|uma|um) (horas?))?(?: e )?(?:(%s|meia) (minutos?))?(?: e )?(?:(%s) (segundos?))?" % (_N, _N, _N))


def duracao(texto):
    """Segundos de uma duração falada, ou None. 'uma hora e meia' -> 5400; 'meia hora' -> 1800."""
    n = norm(texto)
    if re.search(r"\bmeia hora\b", n):
        extra = 0
        m = re.search(r"meia hora e %s minutos?" % _N, n)
        if m:
            extra = (numero(m.group(1)) or 0) * 60
        return 1800 + extra
    m = re.search(r"%s horas? e meia" % _N.replace("(\\d", "(?:\\d") if False else r"(\d{1,2}|uma|um|duas|dois|tres|quatro|cinco) horas? e meia", n)
    if m:
        return (numero(m.group(1)) or 0) * 3600 + 1800
    total, achou = 0, False
    for rx, mult in ((r"%s horas?" % _N, 3600), (r"%s minutos?" % _N, 60), (r"%s segundos?" % _N, 1)):
        m = re.search(r"\b" + rx + r"\b", n)
        if m:
            v = numero(m.group(1))
            if v is not None:
                total += v * mult
                achou = True
    # "2 minutos e 30" (segundos implícitos)
    m = re.search(r"\b%s minutos? e %s$" % (_N, _N), n)
    if m and not re.search(r"segundos?", n):
        v = numero(m.group(2))
        if v is not None and v < 60:
            total += v
    return total if achou and total > 0 else None


_HORAS_PAL = ["vinte e uma", "vinte e um", "vinte e duas", "vinte e dois", "vinte e tres", "vinte", "dezenove", "dezoito",
              "dezessete", "dezesseis", "quinze", "quatorze", "catorze", "treze", "doze", "onze", "dez", "nove", "oito", "sete",
              "seis", "cinco", "quatro", "tres", "duas", "dois", "uma", "um", "zero"]
_RE_H = r"(\d{1,2}|%s)" % "|".join(_HORAS_PAL)
_RE_M = r"(meia|\d{1,2}|(?:vinte|trinta|quarenta|cinquenta)(?: e (?:um|uma|dois|duas|tres|quatro|cinco|seis|sete|oito|nove))?|"         r"quinze|dez|cinco|doze|treze|quatorze|catorze|dezesseis|dezessete|dezoito|dezenove|onze)"


def hora(texto):
    """'seis e meia' -> '06:30'; 'duas da tarde' -> '14:00'; '14h30' / '7:15' -> '14:30' / '07:15'; 'meio dia' -> '12:00'. Ou None."""
    bruto = str(texto or "").lower()
    n = norm(texto)
    if re.search(r"\bmeio ?dia\b", n):
        return "12:30" if re.search(r"meio ?dia e meia", n) else "12:00"
    if re.search(r"\bmeia noite\b", n):
        return "00:00"
    h = mi = None
    m = re.search(r"\b(\d{1,2})\s*[:h]\s*(\d{2})\b", bruto) or re.search(r"\b(\d{1,2})\s*h\b()", bruto)
    if m:
        h, mi = int(m.group(1)), int(m.group(2) or 0)
    else:
        m = re.search(r"(?:^|\b(?:as|a|pras|pra|para as|la pelas|umas)\s+)%s(?: horas?)?(?: e %s(?: minutos?)?)?(?=\s|$)" % (_RE_H, _RE_M), n)
        if m:
            h = numero(m.group(1))
            mi = 30 if m.group(2) == "meia" else (numero(m.group(2)) if m.group(2) else 0)
    if h is None or mi is None or not (0 <= h <= 23 and 0 <= mi <= 59):
        return None
    if re.search(r"\b(da tarde|da noite)\b", n) and h < 12:
        h += 12
    if re.search(r"\bda madrugada\b", n) and h == 12:
        h = 0
    return "%02d:%02d" % (h, mi)


def _falar_duracao(s):
    s = int(round(s))
    h, r = divmod(s, 3600)
    m, seg = divmod(r, 60)
    partes = []
    if h:
        partes.append("%d hora%s" % (h, "s" if h > 1 else ""))
    if m:
        partes.append("%d minuto%s" % (m, "s" if m > 1 else ""))
    if seg and not h:
        partes.append("%d segundo%s" % (seg, "s" if seg > 1 else ""))
    if not partes:
        return "menos de um segundo"
    return partes[0] if len(partes) == 1 else ", ".join(partes[:-1]) + " e " + partes[-1]


def _quando(dia_iso, hhmm):
    d = date.fromisoformat(dia_iso)
    dif = (d - date.today()).days
    base = {0: "hoje", 1: "amanhã"}.get(dif) or "dia %d" % d.day
    h, m = map(int, hhmm.split(":"))
    return base + " às %dh%s" % (h, "%02d" % m if m else "")


# ---------------------------------------------------------------- timers e lembretes
def timer_criar(segundos, rotulo=""):
    from server import despertador
    t = despertador.timer_criar(int(segundos), rotulo or "Timer")
    nome = (" pro %s" % rotulo) if rotulo and rotulo.lower() != "timer" else ""
    return {"ok": True, "timer": t, "fala": "Timer de %s%s, valendo!" % (_falar_duracao(segundos), nome)}


def timers_status(rotulo=None):
    from server import despertador
    ts = despertador.timers()
    if rotulo:
        r = norm(rotulo)
        ts = [t for t in ts if r in norm(t["rotulo"])] or ts
    if not ts:
        return {"timers": [], "fala": "Não tem nenhum timer rodando."}
    if len(ts) == 1:
        t = ts[0]
        nome = "" if t["rotulo"].lower() == "timer" else " do %s" % t["rotulo"]
        return {"timers": ts, "fala": "Faltam %s no timer%s." % (_falar_duracao(t["resta_s"]), nome)}
    partes = ["%s: %s" % (t["rotulo"], _falar_duracao(t["resta_s"])) for t in ts[:5]]
    return {"timers": ts, "fala": "Tem %d timers: %s." % (len(ts), "; ".join(partes))}


def lembrete_em(segundos, texto):
    from server import despertador
    texto = " ".join(str(texto).split())[:60] or "Lembrete"
    despertador.timer_criar(int(segundos), "Lembrete: " + texto)
    return {"ok": True, "fala": "Fechado, daqui a %s eu te lembro de %s." % (_falar_duracao(segundos), texto)}


def despertar(hhmm, todo_dia=False, dias=None):
    if todo_dia or dias:
        from server import despertador
        despertador.criar("Despertar", [hhmm], dias or "todos")
        h, m = map(int, hhmm.split(":"))
        return {"ok": True, "fala": "Pronto, despertador %s às %dh%s." % ("todo dia" if not dias else "fixo", h, "%02d" % m if m else "")}
    from server import agenda
    agora = datetime.now()
    alvo = datetime.combine(agora.date(), datetime.strptime(hhmm, "%H:%M").time())
    if alvo <= agora + timedelta(minutes=1):
        alvo += timedelta(days=1)
    agenda.criar({"tipo": "evento", "titulo": "Despertar", "data": alvo.date().isoformat(), "hora": hhmm, "lembrete_min": 0})
    falta = alvo - agora
    return {"ok": True, "fala": "Despertador marcado pra %s. Dá %s de sono." % (_quando(alvo.date().isoformat(), hhmm), _falar_duracao(falta.total_seconds()))}


# ---------------------------------------------------------------- agenda, PC, contas
def proximo_compromisso():
    from server import agenda
    hoje = date.today()
    agora = datetime.now().strftime("%H:%M")
    for o in sorted(agenda.ocorrencias(hoje.isoformat(), (hoje + timedelta(days=30)).isoformat()),
                    key=lambda o: (o.get("dia") or "", o.get("hora") or "99")):
        if o.get("feito") or (o.get("dia") == hoje.isoformat() and (o.get("hora") or "99") < agora):
            continue
        quando = _quando(o["dia"], o["hora"]) if o.get("hora") else ("hoje" if o["dia"] == hoje.isoformat() else "dia %s" % o["dia"][8:])
        return {"fala": "O próximo é %s, %s." % (o.get("titulo"), quando)}
    return {"fala": "Não tem nenhum compromisso nos próximos 30 dias."}


def pc_resumo():
    import json
    from server import luther_ferramentas as ferr
    c, _ = ferr.executar("pc_status", {}, {"ip": "", "cerebro": "comando"})
    d = json.loads(c)
    p = []
    if d.get("cpu_uso_pct") is not None:
        p.append("processador em %d%%" % round(d["cpu_uso_pct"]))
    if d.get("cpu_temperatura_c") is not None:
        p.append("%d graus" % round(d["cpu_temperatura_c"]))
    if d.get("ram_uso_pct") is not None:
        p.append("memória em %d%%" % round(d["ram_uso_pct"]))
    if d.get("gpu_temperatura_c") is not None:
        p.append("placa de vídeo a %d graus" % round(d["gpu_temperatura_c"]))
    if not p:
        return {"fala": "Não consegui ler os sensores agora."}
    quente = (d.get("cpu_temperatura_c") or 0) >= 85 or (d.get("gpu_temperatura_c") or 0) >= 83
    return {"fala": "PC tranquilo: " + ", ".join(p) + "." if not quente else "Atenção, tá quente: " + ", ".join(p) + "."}


_PALAVRAS_CONTA = [(r"\bvezes\b|\bx\b", "*"), (r"\bmais\b", "+"), (r"\bmenos\b", "-"), (r"\bdividido por\b", "/"),
                   (r"\bao quadrado\b", "**2"), (r"\bao cubo\b", "**3")]


def conta(expr):
    from server import calculadora
    e = norm(expr).replace(" virgula ", ".")
    m = re.match(r"^raiz (?:quadrada )?de (\S+)$", e)
    if m:
        v = float(m.group(1).replace(",", "."))
        r = v ** 0.5
        txt = ("%g" % r).replace(".", ",")
        return {"fala": "A raiz de %s é %s." % (m.group(1), txt)}
    for de, para in _PALAVRAS_CONTA:
        e = re.sub(de, " %s " % para, e)
    e = re.sub(r"(\d+) por cento de", r"\1% de", e)
    r = calculadora.calcular(e)
    return {"fala": "Dá %s." % r["resultado_texto"]}


# ---------------------------------------------------------------- áudio por programa
_APELIDOS_APP = {"chrome": "chrome", "google chrome": "chrome", "brave": "brave", "edge": "msedge", "spotify": "spotify",
                 "discord": "discord", "youtube": "chrome", "firefox": "firefox", "steam": "steam", "whatsapp": "whatsapp",
                 "vlc": "vlc", "jogo": None}


def _sessoes():
    from server import audio
    e = audio.estado()
    return [s for s in e.get("sessoes") or [] if s.get("pid")]


def _achar_sessoes(app):
    a = norm(app)
    alvo = _APELIDOS_APP.get(a, a)
    if not alvo:
        return []
    return [s for s in _sessoes() if alvo in norm(s["nome"]) or norm(s["nome"]) in a]


def app_volume(app, volume=None, mudo=None):
    from server import audio
    ss = _achar_sessoes(app)
    if not ss:
        return {"ok": False, "fala": "Não achei o %s tocando som agora." % app}
    for s in ss:
        if volume is not None:
            audio.sessao_volume(s["pid"], max(0, min(100, int(volume))))
        if mudo is not None:
            audio.sessao_mudo(s["pid"], bool(mudo))
    if volume is not None:
        return {"ok": True, "fala": "%s em %d%%." % (app.capitalize(), int(volume))}
    return {"ok": True, "fala": "%s %s." % (app.capitalize(), "no mudo" if mudo else "com som de volta")}


def apps_com_som():
    ss = [s for s in _sessoes() if norm(s["nome"]) not in ("msedgewebview2",)]
    if not ss:
        return {"fala": "Nenhum programa com som agora."}
    return {"fala": "Com som: " + ", ".join("%s em %d%%%s" % (s["nome"], s["volume"], " (mudo)" if s["mudo"] else "") for s in ss[:6]) + "."}


# ---------------------------------------------------------------- telas
def _janela_de(app):
    import psutil
    from server import programas
    a = norm(app)
    alvo = _APELIDOS_APP.get(a, a) or a
    for hwnd, pid, titulo in programas.janelas():
        try:
            nome = norm(psutil.Process(pid).name().replace(".exe", ""))
        except Exception:
            nome = ""
        if alvo in nome or alvo in norm(titulo):
            return hwnd, pid, titulo
    return None


def _tecla(*vks):
    u = ctypes.windll.user32
    for vk in vks:
        u.keybd_event(vk, 0, 0, 0)
    for vk in reversed(vks):
        u.keybd_event(vk, 0, 2, 0)


def janela_tela(app, tela):
    """Move o programa para a tela N (Win+Shift+setas, igual ao Windows)."""
    from server import programas, tela as telas
    j = _janela_de(app)
    if not j:
        return {"ok": False, "fala": "Não achei o %s aberto." % app}
    mons = telas.monitores()
    alvo = next((m for m in mons if m["numero"] == int(tela)), None)
    if not alvo:
        return {"ok": False, "fala": "Só tem %d tela%s aqui." % (len(mons), "s" if len(mons) > 1 else "")}
    u = ctypes.windll.user32
    hwnd = j[0]
    for _ in range(len(mons)):
        hmon = u.MonitorFromWindow(hwnd, 2)

        class MI(ctypes.Structure):
            _fields_ = [("cb", ctypes.c_ulong), ("r", ctypes.c_long * 4), ("w", ctypes.c_long * 4), ("f", ctypes.c_ulong)]
        mi = MI(); mi.cb = ctypes.sizeof(MI)
        u.GetMonitorInfoW(hmon, ctypes.byref(mi))
        atual_x = mi.r[0]
        cand = sorted(mons, key=lambda m: abs(m["x"] - atual_x))
        if cand and cand[0]["numero"] == alvo["numero"] and abs(atual_x - alvo["x"]) < 50 or (mi.f & 1 and alvo["principal"]):
            break
        try:
            programas._focar_windows(hwnd)
        except Exception:
            u.SetForegroundWindow(hwnd)
        time.sleep(0.25)
        _tecla(0x5B, 0x10, 0x25 if alvo["x"] < atual_x else 0x27)     # Win+Shift+← ou →
        time.sleep(0.35)
    return {"ok": True, "fala": "Mandei o %s pra tela %d." % (app, int(tela))}


def janela_estado(app, acao):
    j = _janela_de(app)
    if not j:
        return {"ok": False, "fala": "Não achei o %s aberto." % app}
    cmd = {"maximizar": 3, "minimizar": 6, "restaurar": 9}[acao]
    ctypes.windll.user32.ShowWindow(j[0], cmd)
    if acao != "minimizar":
        ctypes.windll.user32.SetForegroundWindow(j[0])
    return {"ok": True, "fala": {"maximizar": "Maximizei o %s.", "minimizar": "Minimizei o %s.", "restaurar": "Restaurei o %s."}[acao] % app}


def telas_modo(modo):
    """'so_principal' | 'estender' | 'duplicar' | 'so_segunda' (igual ao Windows + P)."""
    arg = {"so_principal": "/internal", "estender": "/extend", "duplicar": "/clone", "so_segunda": "/external"}[modo]
    subprocess.Popen(["DisplaySwitch.exe", arg], creationflags=0x08000000)
    return {"ok": True, "fala": {"so_principal": "Deixei só a tela 1.", "estender": "Telas estendidas.",
                                  "duplicar": "Telas duplicadas.", "so_segunda": "Deixei só a tela 2."}[modo]}


# ---------------------------------------------------------------- frases -> ações
_APP = r"(?:o |a |do |da )?(?P<app>chrome|google chrome|brave|edge|spotify|discord|youtube|firefox|steam|whatsapp|vlc|[a-z0-9]+)"


def responder(texto):
    """(fala, ferramenta) se a frase é uma utilidade conhecida; senão None."""
    texto = str(texto or "").replace("%", " por cento")
    n = _preparar(texto)
    if not n or len(n.split()) > 16:
        return None

    # ---- timers
    m = re.match(r"^(?:quanto (?:tempo )?falta|quanto tempo resta|como ta o timer)(?: (?:no|pro|pra|do|para o|para a) (?:timer (?:do |da |de )?)?(?P<r>.+))?$", n)
    if m and ("timer" in n or m.group("r") or True):
        r = m.group("r")
        if r and not re.search(r"timer|arroz|bolo|feijao|forno|pizza|ovo|cafe|massa|macarrao", n) and not _tem_timer(r):
            return None
        return timers_status(None if (not r or r == "timer") else r)["fala"], "timer_status"
    if re.match(r"^(quais|que) timers?( (tem|tao|estao) (rodando|ligados?|ativos?))?$|^tem (algum )?timer( rodando)?$", n):
        return timers_status()["fala"], "timer_status"
    m = re.match(r"^(?:marca |poe |coloca |cria |bota |faz )?(?:um )?timer de (?P<d>.+?) (?:pro|pra|para o|para a|do|da|de) (?P<r>[a-z ]{2,30})$", n)
    if m and duracao(m.group("d")):
        return timer_criar(duracao(m.group("d")), m.group("r").strip())["fala"], "timer_criar"
    m = re.match(r"^(?:marca |poe |coloca |cria |bota |faz )?(?:um )?timer de (?P<d>.+)$", n)
    if m and duracao(m.group("d")):
        return timer_criar(duracao(m.group("d")))["fala"], "timer_criar"

    # ---- lembrete relativo
    m = re.match(r"^(?:me )?(?:lembra|lembre|avisa|avise)(?: me)? (?:daqui a|daqui|em|dentro de) (?P<d>.+?) (?:de|pra|para|que) (?P<t>.+)$", n)
    if m and duracao(m.group("d")):
        return lembrete_em(duracao(m.group("d")), _texto_original(texto, m.group("t")))["fala"], "lembrete"

    # ---- despertador
    m = re.match(r"^(?:me )?(?:acorda|desperta)(?: eu)?(?: amanha)? (?:as |a |pras )?(?P<h>.+?)(?P<sempre> todo dia| todos os dias| todo dia de semana| de segunda a sexta)?$", n) or \
        re.match(r"^(?:poe|coloca|marca|cria|bota) (?:um )?despertador (?:pra |para )?(?:amanha )?(?:as |a |pras )?(?P<h>.+?)(?P<sempre> todo dia| todos os dias| de segunda a sexta)?$", n)
    if m:
        h = hora(m.group("h"))
        if h:
            sempre = (m.group("sempre") or "").strip()
            dias = "uteis" if "segunda" in sempre or "semana" in sempre else None
            return despertar(h, todo_dia=bool(sempre), dias=dias)["fala"], "despertador"

    # ---- agenda / PC / contas
    if re.match(r"^(qual (e |eh )?(o )?meu proximo compromisso|qual (e |eh )?o proximo compromisso|o que (e |eh )?o proximo da agenda|proximo compromisso)$", n):
        return proximo_compromisso()["fala"], "agenda_listar"
    if re.match(r"^(como (ta|esta) o (pc|computador)|status do (pc|computador)|o (pc|computador) (ta|esta) (quente|bem|ok)|temperatura do (pc|computador|processador|cpu))$", n):
        return pc_resumo()["fala"], "pc_status"
    m = re.match(r"^(?:quanto (?:e|eh|da)|calcula|faz a conta(?: de)?) (?P<e>.+)$", n)
    if m and re.search(r"\d", m.group("e")) and re.search(r"\d|raiz|por cento|%", m.group("e")):
        try:
            return conta(m.group("e"))["fala"], "calcular"
        except Exception:
            return None

    # ---- áudio por programa (vários de uma vez: "chrome em 50 e brave em 100")
    if re.search(r"\b(em|no|pra|para) \d{1,3}( por cento)?\b", n) and not n.startswith("volume") and not re.match(r"^(poe|coloca) o volume", n):
        pedidos = re.findall(r"(?:volume )?(?:d[oa] )?(?:o |a )?([a-z]+) (?:em|no|pra|para) (\d{1,3})", n)
        pedidos = [(a, int(v)) for a, v in pedidos if a not in ("volume", "som", "timer", "tela", "e")]
        if pedidos and all(_achar_sessoes(a) for a, _ in pedidos):
            falas = [app_volume(a, volume=v)["fala"] for a, v in pedidos]
            return " ".join(falas), "audio_app"
    m = re.match(r"^(?:silencia|muta|mutar|desliga o som d[oa]|tira o som d[oa]|para o (?:som|audio) d[oa]) " + _APP + "$", n)
    if m and _achar_sessoes(m.group("app")):
        return app_volume(m.group("app"), mudo=True)["fala"], "audio_app"
    m = re.match(r"^(?:tira o mudo d[oa]|volta o som d[oa]|desmuta) " + _APP + "$", n)
    if m and _achar_sessoes(m.group("app")):
        return app_volume(m.group("app"), mudo=False)["fala"], "audio_app"
    if re.match(r"^(quem|que programas?|quais programas?|o que) (ta|esta|estao|tao) (tocando|com) (som|audio)?$|^quem ta tocando som$", n):
        return apps_com_som()["fala"], "audio_app"
    m = re.match(r"^(?:(?:poe|coloca|joga|passa|manda|muda) )?(?:o )?(?:som|audio) (?:no|na|pro|pra|para o|para a) (?P<s>.+)$", n)
    if m:
        import json
        from server import luther_ferramentas as ferr
        c, erro = ferr.executar("audio_trocar_saida", {"nome": m.group("s")}, {"ip": "", "cerebro": "comando"})
        return ("Som no %s." % m.group("s") if not erro else "Não achei a saída %s." % m.group("s")), "audio_trocar_saida"

    # ---- telas
    m = re.match(r"^(?:manda|joga|passa|move|leva|traz|coloca|poe) " + _APP + r" (?:pra|para|na|pro) (?:a )?tela (?P<t>\d|um|uma|dois|duas)$", n)
    if m:
        t = numero(m.group("t"))
        return janela_tela(m.group("app"), t)["fala"], "janela_tela"
    m = re.match(r"^(?P<a>maximiza|minimiza|restaura) " + _APP + "$", n)
    if m:
        acao = {"maximiza": "maximizar", "minimiza": "minimizar", "restaura": "restaurar"}[m.group("a")]
        return janela_estado(m.group("app"), acao)["fala"], "janela_estado"
    if re.match(r"^(deixa )?so (a )?tela (1|um|uma|principal)$", n):
        return telas_modo("so_principal")["fala"], "telas_modo"
    if re.match(r"^(deixa )?so (a )?tela (2|dois|duas|secundaria)$", n):
        return telas_modo("so_segunda")["fala"], "telas_modo"
    if re.match(r"^(estende|estender|expande) (as )?telas$|^usa as duas telas$", n):
        return telas_modo("estender")["fala"], "telas_modo"
    if re.match(r"^(duplica|duplicar|espelha) (as )?telas?$", n):
        return telas_modo("duplicar")["fala"], "telas_modo"
    return None


def _tem_timer(r):
    from server import despertador
    rn = norm(r)
    return any(rn in norm(t["rotulo"]) for t in despertador.timers())


def _texto_original(texto, normalizado):
    """Recupera o trecho com acentos do texto original (para o lembrete ser falado certinho)."""
    palavras = str(texto).split()
    alvo = normalizado.split()
    for i in range(len(palavras)):
        if [norm(p) for p in palavras[i:i + len(alvo)]] == alvo:
            return " ".join(palavras[i:i + len(alvo)]).rstrip(".!?")
    return normalizado
