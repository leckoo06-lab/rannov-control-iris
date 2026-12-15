"""Camada comando × conversa da Íris — RANNOV CONTROL v12.3.

Inspirada no Assist do Home Assistant (frases no estilo hassil) e no shouldEndSession
da Alexa. Os modelos de frase vêm CONOSCO neste arquivo: o dono nunca precisa
cadastrar nem editar comando nenhum. O que não bater com um modelo vai para a IA
(Claude ou Ollama), que continua com o mesmo jeito de responder.

Três caminhos:
  1. atalho rápido (frase bate com um modelo) — executa no PC, confirma curto, encerra;
  2. IA — Claude decide com conversa_encerrar, e uma rede de segurança no código
     encerra se todas as ferramentas do turno foram de ação rápida, deram certo e
     a resposta não tem pergunta;
  3. preferência aprendida — se ele disser "isso era só um comando" ou
     "continua falando comigo", gravamos e usamos da próxima vez (vai para o registro).

Alarme, lembrete e check-in que a Íris puxou seguem as regras antigas (não passam daqui).
A chave "encerrar após comando" (config/voz.json, padrão LIGADA) desliga a rede de segurança
e o encerramento automático do atalho, se o dono quiser.
"""
import os
import re
import threading
import time
import unicodedata

from server.configuracao import _ler_json, _gravar_json
from server.plataforma import PASTA_DADOS
from server.registro import registrar as _reg_padrao

ARQ_PREF = os.path.join(PASTA_DADOS, "comando_preferencias.json")
_trava = threading.RLock()

# ferramentas de ação rápida (Alexa: cumpriu, confirma, encerra)
RAPIDAS = frozenset({
    "volume_definir", "volume_ajustar", "volume_mudo", "midia", "tocar_musica",
    "abrir_site", "abrir_app", "jogo_abrir", "janela_mostrar", "audio_trocar_saida",
    "casa_comando", "timer_criar", "timer_cancelar",
    "alarme_dispensar", "alarme_adiar", "modo_definir",
})
# estas só sinalizam o fim; não contam como "ação" nem como "não-rápida"
SINAIS_FIM = frozenset({"conversa_encerrar"})

NUMEROS = {
    "zero": 0, "um": 1, "uma": 1, "dois": 2, "duas": 2, "tres": 3, "quatro": 4, "cinco": 5,
    "seis": 6, "sete": 7, "oito": 8, "nove": 9, "dez": 10, "onze": 11, "doze": 12, "treze": 13,
    "quatorze": 14, "catorze": 14, "quinze": 15, "dezesseis": 16, "dezessete": 17, "dezoito": 18,
    "dezenove": 19, "vinte": 20, "trinta": 30, "quarenta": 40, "cinquenta": 50, "sessenta": 60,
    "setenta": 70, "oitenta": 80, "noventa": 90, "cem": 100, "meia": 30,
}
ONDE_MUSICA = {"youtube": "youtube", "youtuba": "youtube", "youtu": "youtube",
               "spotify": "spotify", "spotifai": "spotify", "spotfy": "spotify", "spotifi": "spotify"}

# frases que o dono usa para ensinar (já normalizadas, sem acento)
_PREF_ENCERRAR = (
    "isso era so um comando", "isso era so comando", "era so um comando", "era so comando",
    "nao precisa continuar", "nao precisa ficar me ouvindo", "nao precisa me ouvir",
    "nao precisa de resposta", "nao precisa ficar falando", "pode parar de ouvir",
    "para de ouvir", "nao fica me esperando",
)
_PREF_CONTINUAR = (
    "continua falando comigo", "continua me ouvindo", "pode continuar ouvindo",
    "nao era comando", "nao era um comando", "eu tava conversando", "eu estava conversando",
    "continua a conversa", "pode continuar", "fica me ouvindo",
)


def norm(t):
    t = "".join(c for c in unicodedata.normalize("NFD", str(t or "").lower()) if unicodedata.category(c) != "Mn")
    return " ".join(re.sub(r"[^a-z0-9 ]+", " ", t).split())


def _palavras(t):
    return [w for w in re.split(r"\s+", str(t or "").strip()) if w]


# ---------------------------------------------------------------- preferências aprendidas
def ler_pref():
    d = _ler_json(ARQ_PREF) or {}
    vies = d.get("vies")
    if vies not in ("encerrar", "continuar"):
        vies = None
    ev = d.get("eventos") if isinstance(d.get("eventos"), list) else []
    return {"vies": vies, "eventos": ev[-40:]}


def _gravar_pref(tipo, frase, origem=""):
    with _trava:
        d = ler_pref()
        d["vies"] = "encerrar" if tipo == "encerrar" else "continuar"
        d["eventos"] = (d.get("eventos") or []) + [{
            "quando": time.strftime("%Y-%m-%dT%H:%M:%S"), "tipo": tipo,
            "frase": str(frase)[:80], "origem": str(origem)[:30],
        }]
        d["eventos"] = d["eventos"][-40:]
        _gravar_json(ARQ_PREF, d)
    return d


def _e_preferencia(texto):
    n = _preparar(texto)
    if not n or len(n.split()) > 12:
        return None
    for tipo, lista in (("encerrar", _PREF_ENCERRAR), ("continuar", _PREF_CONTINUAR)):
        for f in lista:
            if n == f or n.endswith(" " + f) or n.startswith(f + " ") or (" " + f + " ") in (" " + n + " "):
                return tipo
    return None


def tratar_preferencia(texto, origem="painel", registrar=None):
    """Se a fala é um recado sobre 'era comando' / 'continua comigo', grava e responde. Senão None."""
    tipo = _e_preferencia(texto)
    if not tipo:
        return None
    _gravar_pref(tipo, texto, origem)
    fn = registrar or (lambda *a, **k: _reg_padrao(a[0], "", a[1] if len(a) > 1 else "", a[2] if len(a) > 2 else "ok"))
    try:
        fn("comando_preferencia", "tipo=%s; frase='%s'" % (tipo, str(texto)[:80]))
    except Exception:
        pass
    if tipo == "encerrar":
        resp, enc = "Fechado, paro de ouvir.", True
    else:
        resp, enc = "Beleza, continuo aqui.", False
    from server import ia
    return {"resposta": resp, "ferramentas": [], "tokens": {"entrada": 0, "saida": 0, "cache": 0},
            "pedidos_painel": [], "nome": ia.ler_cfg()["nome"], "cancelado": False, "local": "preferencia",
            "cerebro": "comando", "encerrar": enc, "encerrar_motivo": "preferencia:" + tipo}


# ---------------------------------------------------------------- toggle
def encerrar_apos_comando_ligado():
    try:
        from server import voz
        return bool(voz.ler_cfg().get("encerrar_apos_comando", True))
    except Exception:
        return True


# ---------------------------------------------------------------- rede de segurança
def tem_pergunta(resposta, conversa=None):
    from server import assistente
    return assistente.terminou_com_pergunta({"resposta": resposta or ""}, conversa)


def _acoes_do_turno(usadas, detalhes):
    """Lista de {nome, erro} sem os sinais de fim. detalhes tem prioridade (sabe se falhou)."""
    if detalhes:
        return [x for x in detalhes if x.get("nome") and x["nome"] not in SINAIS_FIM]
    return [{"nome": n, "erro": False} for n in (usadas or []) if n not in SINAIS_FIM]


def decidir_encerrar(resposta="", usadas=None, detalhes=None, sinal_claude=False,
                     origem="painel", conversa=None, proativo=False, toggle=None, vies=None):
    """Decide se a escuta deve parar depois desta resposta. Sempre devolve um dict estruturado.

    Prioridade:
      1. iniciativa da Íris (alarme/lembrete/check-in): não mexe (encerrar=False aqui);
      2. ferramenta falhou: continua ouvindo;
      3. a resposta termina com pergunta: continua ouvindo;
      4. toggle desligado: só encerra se o Claude chamou conversa_encerrar;
      5. preferência 'continuar': não encerra automático (Claude ainda pode encerrar);
      6. Claude chamou conversa_encerrar: encerra;
      7. todas as ferramentas do turno são rápidas, deram certo e não há '?': encerra;
      8. conversa / pergunta / sem ferramenta: continua ouvindo.
    """
    usadas = list(usadas or [])
    acoes = _acoes_do_turno(usadas, detalhes)
    falhou = any(a.get("erro") for a in acoes)
    pergunta = tem_pergunta(resposta, conversa)
    if toggle is None:
        toggle = encerrar_apos_comando_ligado()
    if vies is None:
        vies = ler_pref().get("vies")
    if proativo or str(origem or "").startswith("alarme") or str(origem or "") in ("cuidador",):
        return {"encerrar": False, "fonte": "proativo", "motivo": "iniciativa da Íris (regra antiga)"}
    if falhou:
        return {"encerrar": False, "fonte": "rede", "motivo": "ferramenta falhou"}
    if pergunta:
        return {"encerrar": False, "fonte": "rede", "motivo": "Íris perguntou"}
    if not toggle:
        return {"encerrar": bool(sinal_claude), "fonte": "claude" if sinal_claude else "toggle",
                "motivo": "Claude encerrou (toggle desligado)" if sinal_claude else "toggle desligado: só encerra se o Claude pedir"}
    if vies == "continuar" and not sinal_claude:
        return {"encerrar": False, "fonte": "preferencia", "motivo": "preferência: continua falando comigo"}
    if sinal_claude:
        return {"encerrar": True, "fonte": "claude", "motivo": "Claude chamou conversa_encerrar"}
    if acoes and all((not a.get("erro") and a.get("nome") in RAPIDAS) for a in acoes):
        return {"encerrar": True, "fonte": "rede",
                "motivo": "ação rápida cumprida, sem pergunta"}
    return {"encerrar": False, "fonte": "rede", "motivo": "conversa ou pergunta"}


def fechar_turno(r, origem="painel", registrar=None, proativo=False):
    """Aplica a rede de segurança no dict devolvido por ia.conversar / cérebro local / rotina."""
    if not isinstance(r, dict):
        return r
    if r.get("local") in ("alarme_por_voz",) or str(r.get("local") or "").startswith("alarme"):
        return r
    d = decidir_encerrar(
        resposta=r.get("resposta") or "",
        usadas=r.get("ferramentas") or [],
        detalhes=r.get("turno_ferramentas"),
        sinal_claude=bool(r.get("encerrar")),
        origem=origem, conversa=(None),
        proativo=proativo,
    )
    r["encerrar"] = bool(d["encerrar"])
    r["encerrar_motivo"] = d["motivo"]
    if registrar and str(origem or "").startswith("voz"):
        try:
            registrar("comando_sessao", "encerrar=%s; fonte=%s; motivo=%s; ferramentas=%s" % (
                "sim" if d["encerrar"] else "nao", d["fonte"], d["motivo"],
                ",".join(r.get("ferramentas") or []) or "-"))
        except Exception:
            pass
    return r


# ---------------------------------------------------------------- atalho (templates)
def _preparar(texto):
    """Tira 'Ei, Íris', o nome e pedidos de cortesia ('pode', 'por favor')."""
    n = norm(texto)
    n = re.sub(r"^(ei|hey|oi|ola|ok)\s+", "", n)
    n = re.sub(r"^(iris|luther|lutero|luter)\s+", "", n)
    n = re.sub(r"^(por favor|favore|pode|consegue|quero que voce|quero que)\s+", "", n)
    n = re.sub(r"^(pode|consegue)\s+", "", n)
    n = re.sub(r"^me\s+(toca|tocar|abre|abrir|liga|desliga|poe|coloca|aumenta|abaixa|cancela|marca|pausa)\b", r"\1", n)
    n = re.sub(r"\s+(por favor|pf|valeu)$", "", n)
    n = re.sub(r"^tocar\b", "toca", n)
    n = re.sub(r"^abrir\b", "abre", n)
    return n.strip()


def _compilar(padrao, slots=None):
    """Compila um modelo estilo hassil: [opcional], (a|b), {slot}.

    '[]' é opcional; '()' é escolha obrigatória. O espaço em volta de um
    bloco opcional também é opcional, para 'pausa' e 'pausa a música' casarem
    no mesmo modelo.
    """
    slots = slots or {}

    def subst(m):
        nome = m.group(1)
        if nome in slots:
            alts = slots[nome]
            return "(?P<%s>%s)" % (nome, "|".join(re.escape(a) for a in alts))
        if nome == "n":
            return r"(?P<n>\d{1,3}|(?:%s))" % "|".join(sorted(NUMEROS, key=len, reverse=True))
        return r"(?P<%s>.+?)" % nome

    def conv(body):
        body = re.sub(r"\{(\w+)\}", subst, body)
        body = re.sub(r"\((?!\?)([^)]+)\)", r"(?:\1)", body)
        body = body.replace(" ", r"\s+")
        if "|" in body and not body.startswith("("):
            body = "(?:" + body + ")"
        return body

    # tokeniza respeitando [grupos com espaço]
    parts, buf, depth = [], "", 0
    for ch in re.sub(r"\s+", " ", padrao.strip()):
        if ch == "[":
            depth += 1
            buf += ch
        elif ch == "]":
            depth = max(0, depth - 1)
            buf += ch
        elif ch == " " and depth == 0:
            if buf:
                parts.append(buf)
                buf = ""
        else:
            buf += ch
    if buf:
        parts.append(buf)

    pieces, visto_obrigatorio = [], False
    for i, tok in enumerate(parts):
        opt = tok.startswith("[") and tok.endswith("]")
        body = conv(tok[1:-1] if opt else tok)
        last = i == len(parts) - 1
        if opt:
            if not visto_obrigatorio:
                pieces.append("(?:" + body + r"\s+)?")
            else:
                pieces.append(r"(?:\s+" + body + ")?")
        else:
            if visto_obrigatorio:
                pieces.append(r"\s+")
            pieces.append(body)
            visto_obrigatorio = True
    return re.compile("^" + "".join(pieces) + "$")


def _int_n(s):
    s = norm(s)
    if s.isdigit():
        v = int(s)
        return v if 0 <= v <= 180 else None
    return NUMEROS.get(s)


# modelos: mais específicos primeiro. o dono NÃO edita isto.
# cada item: (padrão hassil, nome da ação, restrições de slot)
MODELOS = (
    # música com destino (os "qualquer/aleatória" vêm antes do pedido livre)
    ("toca [uma] musica [qualquer|aleatoria] no {onde}", "tocar_aleatoria", {"onde": list(ONDE_MUSICA)}),
    ("toca [uma] musica no {onde}", "tocar_aleatoria", {"onde": list(ONDE_MUSICA)}),
    ("poe [uma] musica [qualquer|aleatoria] no {onde}", "tocar_aleatoria", {"onde": list(ONDE_MUSICA)}),
    ("toca [o|a|um|uma] {pedido} no {onde}", "tocar", {"onde": list(ONDE_MUSICA)}),
    ("toca [uma] musica qualquer", "tocar_aleatoria", None),
    ("toca [uma] musica aleatoria", "tocar_aleatoria", None),
    ("toca uma musica", "tocar_aleatoria", None),
    ("toca [uma] musica", "tocar_aleatoria", None),
    ("toca [o|a|um|uma] {pedido}", "tocar", None),
    ("pausa [a musica|o som|a faixa|a midia]", "pausar", None),
    ("pause [a musica|o som|a faixa]", "pausar", None),
    ("para a musica", "pausar", None),
    ("para o som", "parar", None),
    ("para a midia", "parar", None),
    ("proxima [musica|faixa|song]", "proxima", None),
    ("passa [a musica|a faixa]", "proxima", None),
    ("[musica|faixa] anterior", "anterior", None),
    ("volta [a musica|a faixa|a anterior]", "anterior", None),
    ("continua [a] musica", "play", None),
    ("volume [em|no|pra|para] {n}", "volume", None),
    ("poe o volume [em|no|pra|para] {n}", "volume", None),
    ("coloca o volume [em|no|pra|para] {n}", "volume", None),
    ("(aumenta|sobe) um pouco [o volume]", "volume_mais", None),
    ("(abaixa|diminui|abaixe) um pouco [o volume]", "volume_menos", None),
    ("(aumenta|sobe) [o] volume", "volume_mais", None),
    ("(abaixa|diminui|abaixe) [o] volume", "volume_menos", None),
    ("mudo", "mudo_on", None),
    ("silencia [o som]", "mudo_on", None),
    ("tira o mudo", "mudo_off", None),
    ("tira o silencio", "mudo_off", None),
    ("reativa o som", "mudo_off", None),
    ("abre [o|a] {nome}", "abrir", None),
    ("ligar [a|o] (luz|lampada|tomada) (da|do|de) {comodo}", "luz_on", None),
    ("liga [a|o] (luz|lampada|tomada) (da|do|de) {comodo}", "luz_on", None),
    ("liga [a|o] (luz|lampada|tomada) {comodo}", "luz_on", None),
    ("liga [a|o] (luz|lampada|tomada)", "luz_on", None),
    ("acende [a] (luz|lampada) (da|do|de) {comodo}", "luz_on", None),
    ("acende [a] (luz|lampada) {comodo}", "luz_on", None),
    ("acende [a] (luz|lampada)", "luz_on", None),
    ("desliga [a|o] (luz|lampada|tomada) (da|do|de) {comodo}", "luz_off", None),
    ("desliga [a|o] (luz|lampada|tomada) {comodo}", "luz_off", None),
    ("desliga [a|o] (luz|lampada|tomada)", "luz_off", None),
    ("apaga [a] (luz|lampada) (da|do|de) {comodo}", "luz_off", None),
    ("apaga [a] (luz|lampada) {comodo}", "luz_off", None),
    ("apaga [a] (luz|lampada)", "luz_off", None),
    ("[marca|poe|coloca|cria|bota] [um] timer de {n} minutos", "timer_min", None),
    ("[marca|poe|coloca|cria|bota] [um] timer de {n} minuto", "timer_min", None),
    ("timer de {n} minutos", "timer_min", None),
    ("timer de {n} minuto", "timer_min", None),
    ("timer de {n} segundos", "timer_seg", None),
    ("timer de {n} segundo", "timer_seg", None),
    ("timer de {n} horas", "timer_hora", None),
    ("timer de {n} hora", "timer_hora", None),
    ("[me] avisa em {n} minutos", "timer_min", None),
    ("[me] avisa em {n} minuto", "timer_min", None),
    ("cancela [o] timer", "timer_cancelar", None),
)

_COMPILADOS = None


def _compilados():
    global _COMPILADOS
    if _COMPILADOS is None:
        _COMPILADOS = [(padrao, acao, _compilar(padrao, slots)) for padrao, acao, slots in MODELOS]
    return _COMPILADOS


def casar(texto):
    """Devolve {acao, slots, padrao} se a frase inteira (já preparada) bate com um modelo. Senão None.

    Recusa pergunta ('?') e falas longas demais no 'toca {pedido}' solto.
    """
    if "?" in str(texto or ""):
        return None
    n = _preparar(texto)
    if not n:
        return None
    for padrao, acao, rx in _compilados():
        m = rx.fullmatch(n)
        if not m:
            continue
        slots = {k: (v.strip() if isinstance(v, str) else v) for k, v in m.groupdict().items() if v}
        if acao == "tocar" and "pedido" in slots:
            ped = slots["pedido"]
            if len(ped.split()) > 10 or ped in ("uma", "o", "a", "um"):
                continue
            # "toca nisso depois" / conversa: rejeita se parece papo
            if re.search(r"\b(se|quando|porque|por que|depois que|enquanto)\b", ped):
                continue
        return {"acao": acao, "slots": slots, "padrao": padrao, "frase": n}
    return None


def _confirmar(texto, ok=True):
    t = " ".join(str(texto).split())
    if ok and len(_palavras(t)) > 6:
        t = " ".join(_palavras(t)[:6]).rstrip(".,") + "."
    return t


def _executar_casado(c, ctx):
    """Roda a ferramenta correspondente. Devolve (resposta, ferramentas, detalhes, ok)."""
    from server import luther_ferramentas as ferr
    acao, s = c["acao"], c["slots"]
    nome, entrada, fala_ok = None, {}, "Pronto."

    if acao in ("tocar", "tocar_aleatoria"):
        nome = "tocar_musica"
        onde = ONDE_MUSICA.get(norm(s.get("onde") or ""), "auto")
        aleat = acao == "tocar_aleatoria" or not (s.get("pedido") or "").strip()
        entrada = {"pedido": "" if aleat else s.get("pedido") or "", "onde": onde, "aleatoria": aleat}
        if onde == "youtube":
            fala_ok = "Toquei no YouTube."
        elif onde == "spotify":
            fala_ok = "Toquei no Spotify."
        else:
            fala_ok = "Toquei uma música." if aleat else "Toquei."
    elif acao == "pausar":
        nome, entrada, fala_ok = "midia", {"acao": "play_pause"}, "Pausado."
    elif acao == "parar":
        nome, entrada, fala_ok = "midia", {"acao": "parar"}, "Parei."
    elif acao == "proxima":
        nome, entrada, fala_ok = "midia", {"acao": "proxima"}, "Próxima."
    elif acao == "anterior":
        nome, entrada, fala_ok = "midia", {"acao": "anterior"}, "Voltei."
    elif acao == "play":
        nome, entrada, fala_ok = "midia", {"acao": "play_pause"}, "Toquei."
    elif acao == "volume":
        n = _int_n(s.get("n"))
        if n is None or n > 100:
            return "Qual volume, de 0 a 100?", [], [], False
        nome, entrada, fala_ok = "volume_definir", {"volume": n}, "Volume %d." % n
    elif acao == "volume_mais":
        nome, entrada, fala_ok = "volume_ajustar", {"passo": 10}, "Aumentei o volume."
    elif acao == "volume_menos":
        nome, entrada, fala_ok = "volume_ajustar", {"passo": -10}, "Abaixei o volume."
    elif acao == "mudo_on":
        nome, entrada, fala_ok = "volume_mudo", {"mudo": True}, "Mudo ligado."
    elif acao == "mudo_off":
        nome, entrada, fala_ok = "volume_mudo", {"mudo": False}, "Som ligado."
    elif acao == "abrir":
        alvo = (s.get("nome") or "").strip()
        if not alvo:
            return None
        dec = _decidir_abrir(alvo)
        if not dec:
            return None                      # não está na lista: deixa a IA explicar
        nome, entrada, fala_ok = dec[0], {"nome": dec[1]}, "Abri %s." % dec[1]
    elif acao in ("luz_on", "luz_off"):
        ap = _nome_aparelho(s)
        nome, entrada = "casa_comando", {"aparelho": ap, "acao": "ligar" if acao == "luz_on" else "desligar"}
        fala_ok = "Liguei." if acao == "luz_on" else "Desliguei."
    elif acao in ("timer_min", "timer_seg", "timer_hora"):
        n = _int_n(s.get("n"))
        if not n:
            return "Quantos minutos?", [], [], False
        if acao == "timer_min":
            entrada, fala = {"minutos": n}, "Timer de %d minutos." % n
        elif acao == "timer_seg":
            entrada, fala = {"segundos": n}, "Timer de %d segundos." % n
        else:
            entrada, fala = {"minutos": n * 60}, "Timer de %d hora%s." % (n, "s" if n != 1 else "")
        nome, fala_ok = "timer_criar", fala
    elif acao == "timer_cancelar":
        nome, entrada, fala_ok = "timer_cancelar", {}, "Timer cancelado."
    else:
        return None

    conteudo, erro = ferr.executar(nome, entrada, ctx)
    import json
    try:
        dados = json.loads(conteudo) if isinstance(conteudo, str) else {}
    except ValueError:
        dados = {}
    if erro:
        msg = str(dados.get("erro") or "Não consegui.")
        # curto, e continua ouvindo
        fala = _confirmar(msg if len(_palavras(msg)) <= 8 else "Não consegui.", ok=False)
        return fala, [nome], [{"nome": nome, "erro": True}], False
    return _confirmar(fala_ok), [nome], [{"nome": nome, "erro": False}], True


def _nome_aparelho(s):
    c = (s.get("comodo") or "").strip()
    if c:
        return c
    return "luz"


def _decidir_abrir(alvo):
    """(ferramenta, nome_oficial) se o alvo está na lista permitida ou nos jogos; senão None."""
    from server import pc_extras
    try:
        lista = pc_extras.lista()
    except Exception:
        lista = {"sites": {}, "apps": {}}
    n = norm(alvo)
    for grupo, ferr in (("sites", "abrir_site"), ("apps", "abrir_app")):
        itens = lista.get(grupo) or []
        nomes = list(itens.keys()) if isinstance(itens, dict) else list(itens)
        for nome in nomes:
            if norm(nome) == n or n in norm(nome) or norm(nome) in n:
                return ferr, nome
    try:
        from server import jogos
        achados = jogos.buscar(alvo) if hasattr(jogos, "buscar") else []
        if isinstance(achados, list) and len(achados) == 1:
            return "jogo_abrir", achados[0].get("nome") or alvo
    except Exception:
        pass
    return None


def tentar(texto, origem="painel", contexto=None, registrar=None, ao_texto=None):
    """Se a frase é um comando conhecido, executa sem a IA e devolve o dict de ia.conversar. Senão None."""
    c = casar(texto)
    if c is None:
        return None
    from server import ia, memoria
    ctx = dict(contexto or {}, origem=origem, texto_usuario=texto, pedidos_painel=[], cerebro="comando")
    saida = _executar_casado(c, ctx)
    if saida is None:
        return None
    resposta, usadas, detalhes, ok = saida
    if ao_texto is not None:
        ao_texto(resposta)
    enc = bool(ok and encerrar_apos_comando_ligado() and not tem_pergunta(resposta) and ler_pref().get("vies") != "continuar")
    motivo = "atalho cumprido" if enc else ("atalho falhou" if not ok else "atalho (sem encerrar)")
    try:
        with ia._trava_conversa("luther"):
            memoria.adicionar_troca(origem, texto, resposta, ferramentas=usadas)
    except Exception:
        pass
    fn = registrar or (lambda *a, **k: _reg_padrao(a[0], "", a[1] if len(a) > 1 else "", a[2] if len(a) > 2 else "ok"))
    try:
        fn("comando_atalho", "padrao='%s'; ferramenta=%s; encerrar=%s" % (
            c["padrao"], ",".join(usadas) or "-", "sim" if enc else "nao"), "ok" if ok else "falhou")
    except Exception:
        pass
    return {"resposta": resposta, "ferramentas": usadas, "tokens": {"entrada": 0, "saida": 0, "cache": 0},
            "pedidos_painel": ctx.get("pedidos_painel") or [], "nome": ia.ler_cfg()["nome"],
            "cancelado": False, "local": "comando", "cerebro": "comando",
            "encerrar": enc, "encerrar_motivo": motivo, "turno_ferramentas": detalhes}
