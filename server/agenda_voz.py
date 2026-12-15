"""v13.3 — AGENDA PELA VOZ SEM IA (à prova de "marquei" falso).

O modelo local às vezes dizia "marquei" / "vou checar a agenda" sem usar a agenda de verdade. Os pedidos
principais de agenda agora são entendidos AQUI, pelo código, com as datas calculadas pelo PC:

  marcar     "amanhã eu tenho uma instalação às 9h", "marca dentista sexta às 3 da tarde",
             "me lembra que às 7 da manhã eu tenho jiu-jitsu", "audiência dia 11 às 2 da tarde"
  consultar  "o que eu tenho amanhã", "me fala dos compromissos da semana que vem", "tenho algo na sexta?"
  conferir   "você agendou a reunião do dia 11?", "o jiu-jitsu tá marcado?"
  desmarcar  "desmarca o jiu-jitsu", "cancela a audiência"

Se faltar o dia/hora, pergunta ("Pra quando eu marco Dentista?") e entende a resposta seguinte ("sexta às 3").
Qualquer frase que não for claramente sobre a agenda devolve None e segue para a IA normalmente.
responder(texto) -> (resposta, ferramenta) | None
"""
import re
import time
import unicodedata
from datetime import date, datetime, timedelta

DIAS = ["segunda-feira", "terça-feira", "quarta-feira", "quinta-feira", "sexta-feira", "sábado", "domingo"]
_DIA_N = {"segunda": 0, "terca": 1, "quarta": 2, "quinta": 3, "sexta": 4, "sabado": 5, "domingo": 6}
_MES_N = {"janeiro": 1, "fevereiro": 2, "marco": 3, "abril": 4, "maio": 5, "junho": 6, "julho": 7, "agosto": 8,
          "setembro": 9, "outubro": 10, "novembro": 11, "dezembro": 12}
_NUM = {"um": 1, "uma": 1, "primeiro": 1, "dois": 2, "duas": 2, "tres": 3, "quatro": 4, "cinco": 5, "seis": 6, "sete": 7,
        "oito": 8, "nove": 9, "dez": 10, "onze": 11, "doze": 12, "treze": 13, "catorze": 14, "quatorze": 14, "quinze": 15,
        "dezesseis": 16, "dezessete": 17, "dezoito": 18, "dezenove": 19, "vinte": 20, "trinta": 30}

_PENDENTE = {"titulo": None, "ate": 0.0}     # "marca dentista" sem dia: espera a próxima frase (60 s)


def _norm(t):
    t = "".join(c for c in unicodedata.normalize("NFD", str(t or "").lower()) if unicodedata.category(c) != "Mn")
    return " ".join(re.sub(r"[^a-z0-9 ]+", " ", t).split())


def _tokens(texto):
    """[(original, normalizado, fim_de_frase_depois)]"""
    t = re.sub(r"(\d{1,2}):(\d{2})", r"\1h\2", str(texto or ""))
    out = []
    for m in re.finditer(r"[0-9A-Za-zÀ-ÿ]+(?:-[A-Za-zÀ-ÿ]+)*", t):
        resto = t[m.end():m.end() + 2]
        out.append([m.group(0), _norm(m.group(0)), bool(re.match(r"\s*[.!?;,]", resto))])
    return out


def _numero(ns, i):
    """Número em ns[i] (dígitos ou por extenso, inclusive 'vinte e um'). -> (valor, qtd_tokens) | (None, 0)"""
    if i >= len(ns):
        return None, 0
    w = ns[i]
    if w.isdigit():
        return int(w), 1
    if w in _NUM:
        v = _NUM[w]
        if v in (20, 30) and i + 2 < len(ns) and ns[i + 1] == "e" and ns[i + 2] in _NUM and _NUM[ns[i + 2]] < 10:
            return v + _NUM[ns[i + 2]], 3
        return v, 1
    return None, 0


# ---------------------------------------------------------------- datas
def _proximo_dia_semana(hoje, wd, que_vem=False):
    dif = (wd - hoje.weekday()) % 7
    if dif == 0:
        dif = 7
    if que_vem and dif < 7 and (hoje + timedelta(days=dif)).isocalendar()[1] == hoje.isocalendar()[1]:
        dif += 7
    return hoje + timedelta(days=dif)


def _achar_data(ns, hoje):
    """-> (data, (ini, fim) dos tokens usados) ou (None, None). Uma data só (para marcar)."""
    for i, w in enumerate(ns):
        if w == "depois" and ns[i + 1:i + 3] == ["de", "amanha"]:
            return hoje + timedelta(days=2), (i, i + 3)
        if w == "amanha":
            return hoje + timedelta(days=1), (i, i + 1)
        if w == "hoje":
            return hoje, (i, i + 1)
        if w == "daqui" and ns[i + 1:i + 2] == ["a"]:
            v, k = _numero(ns, i + 2)
            if v and ns[i + 2 + k:i + 3 + k] in (["dias"], ["dia"]):
                return hoje + timedelta(days=v), (i, i + 3 + k)
        # "dia 11", "dia onze de dezembro", "11 de dezembro"
        if w == "dia" or (w.isdigit() and ns[i + 1:i + 2] == ["de"] and ns[i + 2:i + 3] and ns[i + 2] in _MES_N):
            j = i + 1 if w == "dia" else i
            v, k = _numero(ns, j)
            if v and 1 <= v <= 31:
                fim = j + k
                mes, ano = None, hoje.year
                if ns[fim:fim + 1] in (["de"], ["do"]) and fim + 1 < len(ns) and ns[fim + 1] in _MES_N:
                    mes = _MES_N[ns[fim + 1]]
                    fim += 2
                elif ns[fim:fim + 4] in (["do", "mes", "que", "vem"],):
                    mes = hoje.month % 12 + 1
                    fim += 4
                try:
                    if mes is None:
                        d = date(hoje.year, hoje.month, v)
                        if d < hoje:
                            d = date(hoje.year + (hoje.month == 12), hoje.month % 12 + 1, v)
                    else:
                        d = date(ano, mes, v)
                        if d < hoje:
                            d = date(ano + 1, mes, v)
                except ValueError:
                    continue
                return d, (i, fim)
        base = w.replace("feira", "")
        if base in _DIA_N:
            fim = i + 1
            if ns[fim:fim + 1] == ["feira"]:
                fim += 1
            que_vem = ns[fim:fim + 2] == ["que", "vem"] or (i > 0 and ns[i - 1] in ("proxima", "proximo"))
            if ns[fim:fim + 2] == ["que", "vem"]:
                fim += 2
            ini = i - 1 if i > 0 and ns[i - 1] in ("na", "no", "nessa", "nesse", "essa", "esse", "proxima", "proximo") else i
            return _proximo_dia_semana(hoje, _DIA_N[base], que_vem), (ini, fim)
    return None, None


def _achar_periodo(n, ns, hoje):
    """Intervalo para CONSULTAR. -> (de, ate, rotulo) | None"""
    if re.search(r"\b(semana que vem|proxima semana)\b", n):
        seg = hoje + timedelta(days=7 - hoje.weekday())
        return seg, seg + timedelta(days=6), "na semana que vem"
    if re.search(r"\b(essa|esta|nessa|nesta) semana\b", n):
        return hoje, hoje + timedelta(days=6 - hoje.weekday()), "nesta semana"
    if re.search(r"\b(fim de semana|final de semana)\b", n):
        sab = hoje + timedelta(days=(5 - hoje.weekday()) % 7)
        return sab, sab + timedelta(days=1), "no fim de semana"
    if re.search(r"\b(mes que vem|proximo mes)\b", n):
        ini = date(hoje.year + (hoje.month == 12), hoje.month % 12 + 1, 1)
        fim = date(ini.year + (ini.month == 12), ini.month % 12 + 1, 1) - timedelta(days=1)
        return ini, fim, "no mês que vem"
    if re.search(r"\b(esse|este|nesse|neste) mes\b", n):
        fim = date(hoje.year + (hoje.month == 12), hoje.month % 12 + 1, 1) - timedelta(days=1)
        return hoje, fim, "neste mês"
    if re.search(r"\b(semana|proximos dias|proximos 7 dias)\b", n):
        return hoje, hoje + timedelta(days=6), "nos próximos 7 dias"
    d, _ = _achar_data(ns, hoje)
    if d:
        return d, d, _quando(d)
    return None


# ---------------------------------------------------------------- hora
_PERIODO_TARDE = re.compile(r"\b(da tarde|a tarde|de tarde|na parte da tarde|da noite|a noite|de noite)\b")
_PERIODO_MANHA = re.compile(r"\b(da manha|de manha|pela manha|na parte da manha|da madrugada)\b")


def _achar_hora(ns, n):
    """-> ("HH:MM", (ini, fim)) | (None, None)"""
    for i, w in enumerate(ns):
        if w == "meio" and ns[i + 1:i + 2] == ["dia"]:
            return "12:00", (i, i + 2)
        if w == "meia" and ns[i + 1:i + 2] == ["noite"]:
            return "00:00", (i, i + 2)
        m = re.fullmatch(r"(\d{1,2})h(\d{2})?", w)
        v, k, minuto, explicito = None, 0, 0, False
        if m:
            v, k, minuto, explicito = int(m.group(1)), 1, int(m.group(2) or 0), True
        else:
            # número precisa de "às/as/pras/para as" antes OU "horas/h/da manhã..." depois (não confunde com "dia 11")
            antes = ns[i - 1] if i > 0 else ""
            if antes in ("as", "a", "pras", "pra", "umas", "lá") or (antes == "das"):
                v, k = _numero(ns, i)
            if v is None:
                v2, k2 = _numero(ns, i)
                if v2 is not None and ns[i + k2:i + k2 + 1] in (["horas"], ["hora"], ["h"]):
                    v, k = v2, k2
            if v is not None and i > 0 and ns[i - 1] == "dia":
                v = None
        if v is None or not 0 <= v <= 23:
            continue
        fim = i + k
        if ns[fim:fim + 1] in (["horas"], ["hora"], ["h"]):
            fim += 1
            explicito = True
        if ns[fim:fim + 2] == ["e", "meia"]:
            minuto, fim = 30, fim + 2
        elif ns[fim:fim + 1] == ["e"]:
            mm, kk = _numero(ns, fim + 1)
            if mm is not None and mm < 60:
                minuto, fim = mm, fim + 1 + kk
                if ns[fim:fim + 1] == ["minutos"]:
                    fim += 1
        h = v
        resto = " ".join(ns[fim:fim + 4])
        if re.match(r"(da |de |a )?(tarde|noite)", resto) or (_PERIODO_TARDE.search(n) and not _PERIODO_MANHA.search(n)):
            if h < 12:
                h += 12
        elif re.match(r"(da |de )?(manha|madrugada)", resto) or _PERIODO_MANHA.search(n):
            pass
        elif 1 <= h <= 6 and not explicito:
            h += 12                                   # "às 2", "lá pras 5" sem período: tarde
        elif 1 <= h <= 6 and explicito and h < 7:
            h += 12                                   # "5 horas" para compromisso: 17h (dá para corrigir)
        ini = i - 1 if i > 0 and ns[i - 1] in ("as", "a", "pras", "pra", "das", "umas") else i
        if ini > 0 and ns[ini - 1] in ("para", "la") :
            ini -= 1
        if ini > 0 and ns[ini - 1] == "la":
            ini -= 1
        return "%02d:%02d" % (h, minuto), (ini, fim)
    return None, None


# ---------------------------------------------------------------- texto falado
def _quando(d, hora=None):
    hoje = date.today()
    dif = (d - hoje).days
    t = {0: "hoje", 1: "amanhã", 2: "depois de amanhã"}.get(dif) or "%s, dia %d" % (DIAS[d.weekday()], d.day)
    if d.month != hoje.month and dif > 2:
        t += " de " + ["janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto", "setembro",
                       "outubro", "novembro", "dezembro"][d.month - 1]
    if hora:
        h, m = (int(x) for x in hora.split(":"))
        t += " ao meio-dia" if (h, m) == (12, 0) else " às %dh%s" % (h, "%02d" % m if m else "")
    return t


def _hora_txt(hora):
    if not hora:
        return ""
    h, m = (int(x) for x in hora.split(":"))
    return " ao meio-dia" if (h, m) == (12, 0) else " às %dh%s" % (h, "%02d" % m if m else "")


def _lista_falada(itens, rotulo):
    """rotulo: 'amanhã', 'na semana que vem', 'nos próximos 7 dias'..."""
    if not itens:
        return "Você não tem nada na agenda %s." % rotulo
    itens = sorted(itens, key=lambda o: (o.get("dia") or "", o.get("hora") or "99"))
    mesmo_dia = len({o["dia"] for o in itens}) == 1
    partes = []
    for o in itens[:8]:
        if mesmo_dia:
            partes.append("%s%s" % (o.get("titulo"), _hora_txt(o.get("hora"))))
        else:
            partes.append("%s, %s" % (o.get("titulo"), _quando(date.fromisoformat(o["dia"]), o.get("hora"))))
    extra = " E mais %d." % (len(itens) - 8) if len(itens) > 8 else ""
    cab = _quando(date.fromisoformat(itens[0]["dia"])) if mesmo_dia else rotulo
    cab = cab[:1].upper() + cab[1:] + " você tem"
    qtd = "" if len(itens) == 1 else " %d compromissos:" % len(itens)
    return "%s%s %s.%s" % (cab, qtd, "; ".join(partes), extra)


# ---------------------------------------------------------------- título
_ANTES_TITULO = {"um", "uma", "o", "a", "os", "as", "meu", "minha", "tambem", "so", "ai", "la", "mais", "outro", "outra", "de",
                 "que", "pra", "para", "mim", "me"}
_PARA_TITULO = {"na", "no", "pra", "para", "por", "favor", "e", "que", "gostaria", "voce", "por", "la", "as", "ate", "mim", "me",
                "agenda", "hoje", "amanha", "dia", "de", "do", "da", "eu", "ai", "entao", "tambem", "ok", "isso"}


def _titulo(tk, usados):
    """Acha o 'o quê' do compromisso. Âncoras: 'nome de X', 'tenho (uma) X', 'marca (um) X', 'lembra de X'."""
    ns = [t[1] for t in tk]
    livres = [not any(a <= i < b for a, b in usados) for i in range(len(tk))]

    def pegar(j, parar_no_periodo=True):
        while j < len(tk) and ns[j] in _ANTES_TITULO:
            j += 1
        pal = []
        while j < len(tk) and livres[j] and len(pal) < 6:
            if parar_no_periodo and ns[j] in ("tarde", "manha", "noite") and pal and ns[j - 1] in ("a", "da", "de"):
                pal.pop()
                break
            if pal and ns[j] in ("gostaria", "voce", "pode", "por", "agenda", "agendar", "agendasse", "marca", "coloca", "la"):
                break
            pal.append(tk[j][0])
            if tk[j][2]:
                break
            j += 1
        while pal and _norm(pal[-1]) in _PARA_TITULO:
            pal.pop()
        t = " ".join(pal).strip()
        return t[:1].upper() + t[1:] if t else None

    for i, w in enumerate(ns):
        if w == "nome" and ns[i + 1:i + 2] in (["de"], ["do"], ["da"]):
            t = pegar(i + 2, parar_no_periodo=False)
            if t:
                return t
    for i, w in enumerate(ns):
        if w in ("tenho", "temos", "vou", "tem") and i + 1 < len(ns):
            j = i + 1
            if w == "vou" and ns[j:j + 1] in (["ter"], ["no"], ["na"], ["ao"], ["a"]):
                j += 1
            t = pegar(j)
            if t and _norm(t) not in ("que", "algo", "alguma coisa", "compromisso"):
                return t
    for i, w in enumerate(ns):
        if _e_verbo_criar(ns, i):
            j = i + 1
            if ns[j:j + 1] in (["de"], ["que"]):
                j += 1
            t = pegar(j)
            if t and _norm(t) not in ("que", "isso", "pra mim", "pra"):
                return t
    return None


# ---------------------------------------------------------------- intenções
_CRIAR_V = re.compile(r"marca|marque|marcar|marcasse|agenda|agende|agendar|agendasse|anota|anote|anotar|coloca|coloque|colocar|"
                      r"poe|bota|adiciona|adicione|cria|crie|registra|lembra|lembrar|lembre|lembrete|salva|salve")
_LISTAR = re.compile(r"\b(compromissos?|agenda|o que (eu )?tenho|o que (vai )?ter|o que tem|tenho (algo|alguma coisa|algum|alguma|compromisso)|"
                     r"(tem|tenho) (algo|alguma coisa) marcad[oa]|marcad[oa]s?)\b")
_PERGUNTA = re.compile(r"^(me )?(fala|diz|conta|mostra|lista|ve|olha|confere|quais|qual|que|o que|como|tem|tenho|e |sera|quero saber|"
                       r"gostaria de saber|preciso saber)|\b(quais|o que|me fala|me diz|me conta|quero saber|tem algo|tenho algo|"
                       r"tenho alguma|tenho algum)\b")
_CONFERIR = re.compile(r"\b(voce|vc) (ja )?(agendou|marcou|anotou|colocou|salvou)\b|\b(ta|esta|ficou|foi) (agendad|marcad|anotad)")
_APAGAR = re.compile(r"\b(desmarca|desmarque|desmarcar|cancela|cancele|cancelar|apaga|apague|apagar|remove|remova|tira|exclui)\b")
_NAO_AGENDA = re.compile(r"\b(timer|temporizador|alarme|despertador|musica|volume|som|jogo|programa|aplicativo|janela|tela)\b")


_DET_AGENDA = {"na", "a", "da", "minha", "sua", "tua", "nossa", "o", "de", "pra", "para", "no", "nessa", "essa", "dessa",
               "desta", "esta", "nesta", "toda", "tem", "ver", "olha", "abre", "mostra"}
_GENERICOS = {"evento", "compromisso", "algo", "alguma coisa", "coisa", "um evento", "um compromisso", "marcado", "nada"}


def _e_verbo_criar(ns, i):
    """v13.4: "agenda" só é verbo ("agenda dentista amanhã") — não "o que tem NA agenda", "minha agenda"."""
    w = ns[i]
    if not _CRIAR_V.fullmatch(w):
        return False
    if w == "agenda" and i > 0 and ns[i - 1] in _DET_AGENDA:
        return False
    return True


def _spans_data(ns, hoje):
    """v13.4: TODAS as datas da frase ("quero marcar dia 11, tenho evento dia 11"), para nenhuma virar título."""
    tmp, spans = list(ns), []
    while True:
        d, u = _achar_data(tmp, hoje)
        if not u:
            return spans
        spans.append(u)
        for k in range(u[0], u[1]):
            tmp[k] = "_"


def _agenda():
    from server import agenda
    return agenda


def _ocorrencias(de, ate):
    return [o for o in _agenda().ocorrencias(de.isoformat(), ate.isoformat()) if not o.get("feito")]


def _buscar_futuros(chave):
    hoje = date.today()
    oc = _ocorrencias(hoje, hoje + timedelta(days=62))
    pal = [p for p in _norm(chave).split() if len(p) > 2 and p not in ("dia", "que", "meu", "minha", "uma", "para", "pra")]
    if not pal:
        return []
    return [o for o in oc if all(p in _norm(o.get("titulo")) for p in pal)] or \
           [o for o in oc if any(p in _norm(o.get("titulo")) for p in pal)]


def _criar(titulo, d, hora, ferramenta="agenda_criar"):
    item = _agenda().criar({"tipo": "evento", "titulo": titulo, "data": d.isoformat(), "hora": hora,
                            "lembrete_min": 30 if hora else None})
    try:
        from server import eventos
        eventos.pedir_painel("abrir_agenda", dia=item["data"], silencioso=True)
    except Exception:
        pass
    _PENDENTE.update(titulo=None, ate=0.0)
    lembra = " Te aviso meia hora antes." if hora else ""
    return "Marquei %s, %s.%s" % (titulo, _quando(d, hora), lembra), ferramenta


def responder(texto, agora=None):
    hoje = (agora or datetime.now()).date()
    tk = _tokens(texto)
    ns = [t[1] for t in tk]
    n = " ".join(ns)
    n = re.sub(r"^(ei |hey |oi |ok )?(iris |ires |eris )?", "", n)
    if not n or len(ns) > 45:
        return None

    # 1) resposta a "pra quando eu marco X?"
    if _PENDENTE["titulo"] and time.time() < _PENDENTE["ate"]:
        d, _u = _achar_data(ns, hoje)
        hora, _h = _achar_hora(ns, n)
        if d or hora:
            if not d:
                d = hoje if hora and datetime.combine(hoje, datetime.strptime(hora, "%H:%M").time()) > (agora or datetime.now()) else hoje + timedelta(days=1)
            return _criar(_PENDENTE["titulo"], d, hora)
        if re.search(r"\b(deixa|esquece|cancela|nao precisa|nada)\b", n):
            _PENDENTE.update(titulo=None, ate=0.0)
            return "Tá bom, não marquei.", "agenda_criar"
    if _NAO_AGENDA.search(n) and not re.search(r"\bagenda\b", n):
        return None

    # 2) desmarcar
    if _APAGAR.search(n):
        m = _APAGAR.search(n)
        resto = n[m.end():]
        d, uso = _achar_data(resto.split(), hoje)
        cand = _buscar_futuros(re.sub(r"\b(o|a|os|as|aquele|aquela|meu|minha|da agenda|na agenda|compromisso|evento)\b", " ", resto))
        if d:
            cand = [o for o in cand if o["dia"] == d.isoformat()] or (cand if cand else [o for o in _ocorrencias(d, d)])
        if not cand:
            return None if not re.search(r"\b(agenda|compromisso|evento|marcad)", n) else ("Não achei esse compromisso na agenda.", "agenda_apagar")
        if len({o["id"] for o in cand}) > 1:
            return "Achei mais de um: %s. Qual eu desmarco?" % "; ".join(
                "%s, %s" % (o["titulo"], _quando(date.fromisoformat(o["dia"]), o.get("hora"))) for o in cand[:4]), "agenda_listar"
        o = cand[0]
        _agenda().apagar(o["id"])
        return "Desmarquei %s, %s." % (o["titulo"], _quando(date.fromisoformat(o["dia"]), o.get("hora"))), "agenda_apagar"

    # 3) conferir ("você agendou a reunião do dia 11?")
    if _CONFERIR.search(n):
        d, uso = _achar_data(ns, hoje)
        if d:
            oc = _ocorrencias(d, d)
            if oc:
                return "Sim. %s" % _lista_falada(oc, _quando(d)), "agenda_listar"
            return "Não, %s não tem nada na agenda. Quer que eu marque?" % _quando(d), "agenda_listar"
        chave = re.sub(r"\b(voce|vc|ja|agendou|marcou|anotou|colocou|salvou|ta|esta|ficou|foi|agendad[oa]s?|marcad[oa]s?|"
                       r"anotad[oa]s?|na agenda|o|a|os|as|do|da|de|meu|minha|mesmo)\b", " ", n)
        cand = _buscar_futuros(chave)
        if cand:
            return "Sim, está marcado. %s" % _lista_falada(cand, "marcado"), "agenda_listar"
        return "Não achei isso na agenda. Quer que eu marque?", "agenda_listar"

    # 4) consultar
    criar_v = any(_e_verbo_criar(ns, i) for i in range(len(ns)))
    if _LISTAR.search(n) and _PERGUNTA.search(n) and not criar_v:
        p = _achar_periodo(n, ns, hoje)
        if p is None:
            de, ate, rot = hoje, hoje + timedelta(days=6), "nos próximos 7 dias"
        else:
            de, ate, rot = p
        return _lista_falada(_ocorrencias(de, ate), rot), "agenda_listar"

    # 5) marcar
    tem_um = re.search(r"\b(tenho|temos|vou ter) (tambem |ainda |mais )?(um|uma)\b", n)
    if not (criar_v or tem_um):
        return None
    if re.match(r"^(o que|que|quais|qual|sera|quando)\b", n):
        return None
    d, uso_d = _achar_data(ns, hoje)
    hora, uso_h = _achar_hora(ns, n)
    if not (d or hora) and not criar_v:
        return None                                   # "eu tenho uma ideia" etc.: não é agenda
    usados = _spans_data(ns, hoje) + ([uso_h] if uso_h else [])
    titulo = _titulo(tk, usados)
    if titulo and _norm(titulo) in _GENERICOS:
        # "tenho evento dia 11" / "quero marcar um compromisso amanhã": sem nome não marca; se já há algo no dia, conta
        if hora:
            return "Qual o nome do compromisso de %s?" % _quando(d or hoje, hora), "agenda_criar"
        if d:
            oc = _ocorrencias(d, d)
            if oc:
                return "%s Quer marcar mais alguma coisa nesse dia? Me diz o nome." % _lista_falada(oc, _quando(d)), "agenda_listar"
            return "%s está livre. Qual o nome do compromisso?" % _quando(d).capitalize(), "agenda_criar"
        titulo = None
    if not titulo:
        if not (d or hora):
            return None
        return "Entendi o horário, mas não o que é. Qual o nome do compromisso?", "agenda_criar"
    if not (d or hora):
        if not re.search(r"\b(agenda|marca|marque|marcar|agendar|agende|agendasse|anota|anote|lembra|lembre|lembrete)\b", n):
            return None
        _PENDENTE.update(titulo=titulo, ate=time.time() + 60)
        return "Pra quando eu marco %s?" % titulo, "agenda_criar"
    if not d:
        agora_dt = agora or datetime.now()
        d = hoje if datetime.combine(hoje, datetime.strptime(hora, "%H:%M").time()) > agora_dt else hoje + timedelta(days=1)
    return _criar(titulo, d, hora)
