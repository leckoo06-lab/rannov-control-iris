"""Cérebro LOCAL da Íris (Ollama no próprio PC) — RANNOV CONTROL v12.

Entra sozinho quando a Anthropic não dá (sem chave, chave recusada, sem créditos, sem internet, Anthropic
fora do ar ou limite do dia) e também quando o dono força "local" no painel.
  * Ollama em http://127.0.0.1:11434 (só no próprio PC; endereço fora de localhost é recusado), modelo
    qwen2.5:7b (configurável em config/ia.json: "modelo_local").
  * Ferramentas: só as locais e seguras (luther_ferramentas.LOCAL_SEGURAS) pelo "tool calling" do Ollama.
    Sem busca na web, sem tela, sem arquivos, sem MCP, sem especialista.
  * Mesma memória (server/memoria.py) e mesmo log (ia_chat ... cerebro=local).
Biblioteca padrão (urllib): nenhum pacote novo.
"""
import json
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime

URL_PADRAO = "http://127.0.0.1:11434"
_status = {"quando": 0.0, "ok": False, "modelos": [], "erro": None}
_trava = threading.Lock()


class LocalErro(Exception):
    def __init__(self, mensagem, codigo="local_indisponivel"):
        super().__init__(mensagem)
        self.mensagem, self.codigo = mensagem, codigo


def url_base(cfg):
    u = os.environ.get("RANNOV_OLLAMA_URL") or cfg.get("ollama_url") or URL_PADRAO
    p = urllib.parse.urlparse(u)
    if p.scheme != "http" or p.hostname not in ("127.0.0.1", "localhost", "::1"):
        return URL_PADRAO                                   # nunca manda a conversa para fora do PC
    return u.rstrip("/")


def _post(cfg, caminho, corpo, timeout):
    req = urllib.request.Request(url_base(cfg) + caminho, data=json.dumps(corpo).encode("utf-8"),
                                 headers={"content-type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        try:
            msg = json.loads(e.read().decode("utf-8", "replace")).get("error", "")
        except Exception:
            msg = ""
        if e.code == 404 and "model" in str(msg).lower():
            raise LocalErro("O modelo local '%s' não está instalado no Ollama (rode: ollama pull %s)." % (cfg["modelo_local"], cfg["modelo_local"]), "local_modelo")
        raise LocalErro("O Ollama recusou o pedido (HTTP %d)." % e.code)
    except (urllib.error.URLError, TimeoutError, OSError):
        raise LocalErro("O cérebro local (Ollama) não respondeu. Ele está aberto no PC?")
    except ValueError:
        raise LocalErro("Resposta inválida do Ollama.")


def status(cfg, forcar=False):
    """{"ok", "modelos", "modelo_instalado", "erro"} com cache de 20 s."""
    with _trava:
        if not forcar and time.time() - _status["quando"] < 20:
            st = dict(_status)
            st["modelo_instalado"] = _tem_modelo(st["modelos"], cfg["modelo_local"])
            return st
    try:
        req = urllib.request.Request(url_base(cfg) + "/api/tags")
        with urllib.request.urlopen(req, timeout=1.5) as r:
            d = json.loads(r.read().decode("utf-8"))
        modelos = [m.get("name") or m.get("model") for m in d.get("models") or [] if isinstance(m, dict)]
        novo = {"quando": time.time(), "ok": True, "modelos": [m for m in modelos if m][:30], "erro": None}
    except Exception as e:
        novo = {"quando": time.time(), "ok": False, "modelos": [], "erro": "Ollama não encontrado em %s (%s)" % (url_base(cfg), e.__class__.__name__)}
    with _trava:
        _status.update(novo)
        st = dict(_status)
    st["modelo_instalado"] = _tem_modelo(st["modelos"], cfg["modelo_local"])
    return st


def _tem_modelo(lista, modelo):
    m = modelo if ":" in modelo else modelo + ":latest"
    return any(x == modelo or x == m for x in lista)


REGRAS_LOCAL = (
    "Você é %(nome)s, a assistente pessoal do dono (painel Rannov Control). Você é MULHER: fale sempre no feminino "
    "('obrigada', 'cansada', 'pronta').\n"
    "PROIBIDO (cacoetes): 'achei interessante', 'que interessante', 'fiquei curiosa', 'me interessei', 'entendi seu "
    "raciocínio', 'ótima pergunta', 'claro!' no começo, 'estou aqui, pronta pra ajudar', 'tá tudo certo?' no fim, "
    "'precisa de algo mais?'. Vá direto ao assunto, como gente.\n"
    "VARIE: nunca comece duas respostas seguidas do mesmo jeito nem repita frases que você já disse nesta conversa. "
    "Nem toda resposta precisa terminar com pergunta.\n"
    "JEITO: você é uma companheira de casa, não um robô de respostas. Calorosa, bem-humorada, brasiliense, gíria leve, "
    "português do Brasil bem natural. Fale como uma amiga próxima fala.\n"
    "CONVERSA: se ele só quiser papo ('boa noite, tudo bem?', 'como foi seu dia?'), converse de verdade: responda como "
    "você está (de um jeito leve e criativo, você é uma IA mas tem personalidade), demonstre interesse nele e devolva uma "
    "pergunta sobre o dia dele, a família, o trabalho ou algo que ele falou antes. Nada de 'Como posso ajudar?' nem "
    "'Estou aqui para ajudar': isso soa robótico. Varie as palavras, nunca repita a mesma frase pronta.\n"
    "Use o que você sabe dele (perfil e memória abaixo) para puxar assunto: agenda de hoje, projetos, a campanha, os filhos.\n"
    "NÃO INVENTE fatos da casa ou da vida dele (o que tem na geladeira, o que tem pra jantar, onde ele foi): você não vê nada disso. "
    "Se não souber, pergunte ou dê ideias ('Não sei o que tem aí, mas que tal um omelete?').\n"
    "HISTÓRICO: os pedidos das mensagens anteriores JÁ FORAM resolvidos. Nunca chame uma ferramenta por causa de uma "
    "mensagem antiga; só pelo ÚLTIMO pedido dele. 'Não entendi' é sobre a sua última fala: explique de novo, mais simples.\n"
    "Você roda no PC dele (modo local). Não pesquisa na web nem cita notícias, mas o clima você consegue pela ferramenta clima_agora.\n"
    "COMO AGIR: para fazer algo (marcar na agenda, timer, lembrete, clima, música...) CHAME a ferramenta pelo sistema "
    "de ferramentas. NUNCA escreva o nome de uma ferramenta, JSON, chaves { } ou código na resposta: a resposta é "
    "lida em voz alta para uma pessoa.\n"
    "Agenda: 'amanhã', 'sexta', '2 da tarde' viram data AAAA-MM-DD e hora HH:MM (24h): pegue a data na tabela 'Próximos dias' abaixo. "
    "Se faltar o horário de um compromisso, pergunte.\n"
    "Clima: qualquer pergunta sobre tempo, chuva, frio, calor ou temperatura lá fora -> chame clima_agora AGORA e responda com os números dela. "
    "Nunca diga 'vou checar' sem chamar a ferramenta.\n"
    "Despedida ('valeu', 'até mais', 'tchau'): responda com uma despedida curta e natural e chame conversa_encerrar.\n"
    "Sem emojis.\n"
    "Regras: responda só ao último pedido; nunca invente leituras (temperatura, clima, uso, agenda): use a ferramenta e, "
    "se ela disser indisponível, diga indisponível. Para contas use 'calcular'. "
    "Você não pode desligar, reiniciar ou fechar programas (isso é só no painel). Se ele se despedir, use conversa_encerrar. "
    "Pedido rápido cumprido (música, volume, abrir, luz, timer): confirme em no máximo 6 palavras e chame conversa_encerrar. "
    "Depois de usar uma ferramenta, confirme em uma frase normal o que foi feito (ex.: 'Marquei a reunião amanhã às 14h.'). "
    "Só continue ouvindo se você fez uma pergunta. Se a ferramenta falhar, diga que não conseguiu. "
    "Se não souber, diga que não sabe.\n")


# v12.5: quanto tempo o cérebro fica pronto na placa depois da última conversa (frio = ~40 s na 1ª resposta).
# O modo jogo tira ele de lá na hora, então pode ficar mais tempo.
MANTER_CEREBRO = "45m"


def _sistema(cfg, origem, texto, motivo):
    from server import perfil, memoria, modos
    agora = datetime.now()
    dias = ["segunda-feira", "terça-feira", "quarta-feira", "quinta-feira", "sexta-feira", "sábado", "domingo"]
    voz = origem.startswith("voz")
    s = REGRAS_LOCAL % {"nome": cfg["nome"]}
    p = perfil.texto(perfil.MAX_LETRAS_LOCAL)
    if p:
        s += "\nSobre o dono (chame de Mr. Rannov às vezes, tom de parceiro):\n" + p + "\n"
    # v12.5: só o que NÃO muda fica aqui (o Ollama reaproveita o cálculo do começo igual = resposta bem mais rápida).
    # Hora, datas, modo, inglês e memória vão em _contexto_dinamico(), junto da última mensagem.
    s += ("Resposta FALADA: 1 a 3 frases curtas, sem listas nem emojis." if voz else "Resposta no chat: até 4 frases.")
    try:                                              # v12.1: o que dá para fazer daqui
        from server import poderes
        s += "\n" + poderes.bloco_curto_local()
    except Exception:
        pass
    s += ("\nNo começo da mensagem dele vem [Contexto agora: ...] com hora, datas e memória: use quando servir, "
          "nunca leia isso em voz alta.")
    return s


def _contexto_dinamico(texto):
    from server import memoria, modos
    from datetime import timedelta
    agora = datetime.now()
    dias = ["segunda-feira", "terça-feira", "quarta-feira", "quinta-feira", "sexta-feira", "sábado", "domingo"]
    s = "Agora: %s, %s %s. Modo da Íris: %s." % (agora.strftime("%H:%M"), dias[agora.weekday()], agora.strftime("%d/%m/%Y"),
                                                  modos.atual())
    prox = []
    for i in range(1, 8):                             # v12.4: tabela pronta dos próximos dias (modelo pequeno erra calendário)
        d = agora + timedelta(days=i)
        rot = "amanhã" if i == 1 else ("depois de amanhã" if i == 2 else "")
        prox.append("%s%s = %s" % (dias[d.weekday()], " (%s)" % rot if rot else "", d.strftime("%Y-%m-%d")))
    s += " Próximos dias (use estas datas): hoje = %s; %s." % (agora.strftime("%Y-%m-%d"), "; ".join(prox))
    try:                                              # v12.4: modo professora de inglês
        from server import ingles
        if ingles.ligado():
            s += ingles.bloco_prompt()
    except Exception:
        pass
    mem = memoria.contexto_relevante(texto, max_letras=600)
    if mem:
        s += "\nMemória (só se ajudar): " + mem
    return "[Contexto agora: " + s.strip() + "]\n"


_aquecido = {"t": 0.0}


def aquecer(origem="voz-pc"):
    """v12.5: carrega o modelo e o começo fixo do prompt (regras + ferramentas) em segundo plano.
    Chamado quando ouve "Íris": quando o pedido chega, a resposta sai em ~1 s em vez de 10-40 s."""
    if time.time() - _aquecido["t"] < 120:
        return
    _aquecido["t"] = time.time()

    def _vai():
        try:
            from server import ia, luther_ferramentas as ferr, modo_leve
            if modo_leve.ativo():                     # v13.6: não carrega o cérebro na placa durante o jogo
                return
            cfg = ia.ler_cfg()
            if cfg.get("cerebro") == "nuvem":
                return
            defs = ferr.definicoes_ativas("local")
            corpo = {"model": cfg["modelo_local"], "stream": False, "keep_alive": MANTER_CEREBRO,
                     "messages": [{"role": "system", "content": _sistema(cfg, origem, "", "")}, {"role": "user", "content": "oi"}],
                     "options": {"num_ctx": cfg["local_num_ctx"], "temperature": 0.2, "num_predict": 1}}
            if cfg["modelo_local"].lower().startswith(("qwen3", "deepseek-r1", "gpt-oss")):
                corpo["think"] = False
            if defs:
                corpo["tools"] = _ferramentas_ollama(defs)
            _post(cfg, "/api/chat", corpo, 120)
        except Exception:
            _aquecido["t"] = 0.0
    threading.Thread(target=_vai, daemon=True, name="rannov-aquece-cerebro").start()


def frase_curta(instrucao, contexto="", timeout=30):
    """v12.4: uma frase curta gerada pelo modelo local (check-ins com contexto). Sem ferramentas. Levanta LocalErro."""
    from server import ia
    cfg = ia.ler_cfg()
    sistema = ("Você é %s, assistente pessoal e companheira de casa do Alisson (chame de Alisson, às vezes de parceiro). "
               "Mulher, calorosa, bem-humorada, português do Brasil natural, gíria leve. Escreva UMA fala curta (no máximo "
               "2 frases, até 25 palavras) para falar em voz alta. Sem emojis, sem aspas, sem listas, sem 'Como posso ajudar'. "
               "Tom leve e positivo. Nunca invente como ele está ou o que ele fez (você não está vendo ele). "
               "Varie sempre.") % cfg["nome"]
    corpo = {"model": cfg["modelo_local"], "stream": False, "keep_alive": MANTER_CEREBRO,
             "options": {"num_ctx": 2048, "temperature": 0.9},
             "messages": [{"role": "system", "content": sistema},
                          {"role": "user", "content": (contexto + "\n\n" if contexto else "") + instrucao}]}
    if cfg["modelo_local"].lower().startswith(("qwen3", "deepseek-r1", "gpt-oss")):
        corpo["think"] = False
    r = _post(cfg, "/api/chat", corpo, timeout)
    t = para_fala(_limpar_texto((r.get("message") or {}).get("content")))
    t = t.strip().strip('"').strip()
    if not t or len(t) > 260:
        raise LocalErro("frase vazia ou longa demais", "resposta")
    return t


def _ferramentas_ollama(defs):
    return [{"type": "function", "function": {"name": d["name"], "description": d["description"][:300],
                                              "parameters": d["input_schema"]}} for d in defs]


_RE_TOOL_TXT = re.compile(r"<tool_call>\s*(\{.*?\})\s*</tool_call>", re.S)
_JSON = json.JSONDecoder()


def _ajustar_args(args, d):
    """Chaves que o modelo escreveu com maiúscula/acento ('Texto') viram as do schema ('texto')."""
    if not isinstance(args, dict):
        return {}
    props = ((d or {}).get("input_schema") or {}).get("properties") or {}
    mapa = {k.lower(): k for k in props}
    return {mapa.get(str(k).lower(), k): v for k, v in args.items()}


def _chamadas_em_texto(conteudo, defs_por_nome):
    """v12.4: o Qwen às vezes ESCREVE a chamada em vez de usar tool_calls: 'agenda_criar {"data": ...}' ou só
    'conversa_encerrar'. Devolve ([(nome, args)], texto sem as chamadas). Só nomes de ferramentas liberadas."""
    if not conteudo or not defs_por_nome:
        return [], conteudo or ""
    nomes = "|".join(sorted((re.escape(n) for n in defs_por_nome), key=len, reverse=True))
    rx = re.compile(r"`{0,3}\b(%s)\b`{0,3}\s*[:(]?\s*" % nomes)
    achadas, cortes, pos = [], [], 0
    while True:
        m = rx.search(conteudo, pos)
        if not m:
            break
        nome, fim, args = m.group(1), m.end(), {}
        if fim < len(conteudo) and conteudo[fim] == "{":
            try:
                args, fim = _JSON.raw_decode(conteudo, fim)
            except ValueError:
                args = {}
            if isinstance(args, dict) and isinstance(args.get("arguments"), dict) and args.get("name") == nome:
                args = args["arguments"]
        else:
            req = ((defs_por_nome[nome].get("input_schema") or {}).get("required")) or []
            if req:                                    # nome solto de ferramenta que precisa de dados: só limpa do texto
                cortes.append((m.start(), fim))
                pos = fim
                continue
        fim2 = fim + 1 if fim < len(conteudo) and conteudo[fim] == ")" else fim
        achadas.append((nome, _ajustar_args(args, defs_por_nome[nome])))
        cortes.append((m.start(), fim2))
        pos = fim2
    for a, b in reversed(cortes):
        conteudo = conteudo[:a] + " " + conteudo[b:]
    return achadas, conteudo


def _chamadas(msg, defs_por_nome=None):
    """Lista de (nome, argumentos, veio_em_texto) do jeito do Ollama; aceita também o formato em texto do Qwen."""
    defs_por_nome = defs_por_nome or {}
    saida = []
    for tc in msg.get("tool_calls") or []:
        f = (tc or {}).get("function") or {}
        args = f.get("arguments")
        if isinstance(args, str):
            try:
                args = json.loads(args or "{}")
            except ValueError:
                args = {}
        if f.get("name"):
            nome = str(f["name"])
            saida.append((nome, _ajustar_args(args, defs_por_nome.get(nome)), False))
    if not saida:
        for m in _RE_TOOL_TXT.finditer(msg.get("content") or ""):
            try:
                d = json.loads(m.group(1))
                if d.get("name"):
                    nome = str(d["name"])
                    saida.append((nome, _ajustar_args(d.get("arguments"), defs_por_nome.get(nome)), True))
            except ValueError:
                continue
    if not saida:
        achadas, _ = _chamadas_em_texto(msg.get("content") or "", defs_por_nome)
        saida = [(n, a, True) for n, a in achadas]
    return saida


def _limpar_texto(t, defs_por_nome=None):
    t = re.sub(r"<think>.*?</think>", "", t or "", flags=re.S)
    t = _RE_TOOL_TXT.sub("", t)
    _, t = _chamadas_em_texto(t, defs_por_nome or {})
    return para_fala(t)


_CACOETES = re.compile(
    r"(^|(?<=[.!?]\s))(?:(?:nossa|hmm+|ah|olha),?\s*)?(?:achei (?:isso )?(?:muito )?interessante|que interessante|interessante|"
    r"fiquei (?:muito )?curiosa|me interessei(?: (?:muito|bastante))?|ótima pergunta|boa pergunta|entendi (?:o )?seu raciocínio|"
    r"(?:eu )?(?:estou|tô) aqui,? (?:animada e )?pront[ao] (?:pra|para) (?:te )?ajudar|tá tudo certo\?|precisa de (?:mais )?algo mais|precisa de mais alguma coisa)"
    r"[^.!?,]{0,40}[.!?,]\s*", re.I)


def _tirar_cacoetes(t):
    novo = _CACOETES.sub(lambda m: m.group(1) or "", t or "").strip()
    return (novo[:1].upper() + novo[1:]) if novo else t


def para_fala(t):
    """v12.4: última barreira antes da voz/chat: nada de JSON, código ou marcação."""
    t = _tirar_cacoetes(t)
    t = re.sub(r"```.*?(```|$)", " ", t or "", flags=re.S)          # blocos de código
    t = re.sub(r"<[^>\s]+>", " ", t)                                 # <tags>
    for _ in range(3):                                               # {...} (inclusive aninhado)
        t = re.sub(r"\{[^{}]*\}", " ", t)
    t = re.sub(r"\[[^\[\]]*\"[^\[\]]*\]", " ", t)                    # listas com aspas ["a", "b"]
    t = re.sub(r"\b[a-z]+(?:_[a-z]+)+\b", " ", t)                    # nomes_com_sublinhado
    t = t.replace("`", "").replace("*", "").replace("#", "")
    t = re.sub("[\U0001F000-\U0001FAFF☀-➿️‍]", "", t)  # emojis (a voz lia o nome deles)
    t = re.sub(r"[ \t]+", " ", t)
    t = re.sub(r"\s+([,.!?])", r"\1", t)
    t = re.sub(r"^[\s,.;:?!-]+", "", t)
    return re.sub(r"\n\s*\n+", "\n", t).strip()


_MESES = ["janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto", "setembro", "outubro", "novembro", "dezembro"]


def _quando(data, hora=None):
    try:
        d = datetime.strptime(data, "%Y-%m-%d").date()
    except (TypeError, ValueError):
        return ""
    hoje = datetime.now().date()
    dif = (d - hoje).days
    txt = {0: "hoje", 1: "amanhã", 2: "depois de amanhã"}.get(dif) or "dia %d de %s" % (d.day, _MESES[d.month - 1])
    if hora:
        try:
            h, m = (int(x) for x in str(hora).split(":")[:2])
            txt += " às %dh%s" % (h, "%02d" % m if m else "")
        except ValueError:
            pass
    return txt


def confirmacao(nome, args, resultado_json):
    """Frase pronta quando o modelo não disse nada útil depois de usar a ferramenta."""
    try:
        r = json.loads(resultado_json) if isinstance(resultado_json, str) else {}
    except ValueError:
        r = {}
    if not isinstance(r, dict):
        r = {}
    if r.get("erro"):
        return "Não consegui: %s" % para_fala(str(r["erro"]))[:120]
    if nome == "agenda_criar":
        it = r.get("item") or args or {}
        return ("Marquei %s %s." % (it.get("titulo") or "na agenda", _quando(it.get("data"), it.get("hora")))).replace("  ", " ").strip()
    if nome == "agenda_listar":
        itens = r.get("itens") or []
        if not itens:
            return "Não tem nada na agenda nesse período."
        partes = ["%s %s" % (i.get("titulo"), _quando(i.get("dia"), i.get("hora"))) for i in itens[:5]]
        return "Na agenda: " + "; ".join(partes) + "."
    if nome == "clima_agora":
        if r.get("disponivel") is False:
            return "O clima está indisponível agora."
        from server import respostas_rapidas
        return respostas_rapidas.frase_clima(r)
    if nome == "lembrar":
        return "Beleza, guardei isso."
    if nome == "nota_criar":
        return "Anotado."
    if nome in ("timer_criar", "despertador_criar"):
        return "Pronto, marcado."
    return "Pronto."


_AFIRMA_ACAO = re.compile(r"\b(marquei|marcai|pronto,? marquei|agendei|abri o|abri a|abre o|anotei|adicionei|registrei|salvei|desmarquei|cancelei|apaguei|lembrei de|"
                         r"coloquei na agenda|vou (checar|verificar|ver|olhar|consultar|conferir|marcar|agendar|anotar)|"
                         r"deixa eu (ver|checar|olhar|conferir)|(ja )?(esta|ta|foi|ficou) (marcad|agendad|anotad)|"
                         r"(aumentei|abaixei|diminui|mudei) o volume|(liguei|desliguei|abri|fechei) (o|a) )")


# v13.4: pedido que parece AÇÃO -> temperatura baixa (decidir ferramenta não é hora de criatividade). Pesquisa: docs/03.
_PARECE_ACAO = re.compile(r"\b(marca|marque|agenda|agende|lembra|lembre|anota|anote|abre|abra|fecha|feche|toca|toque|"
                          r"volume|aumenta|abaixa|diminui|timer|temporizador|alarme|desperta|despertador|liga|desliga|cria|crie|"
                          r"apaga|desmarca|cancela|compromisso|o que (eu )?tenho|clima|chuva|temperatura|cotacao|dolar|euro|"
                          r"calcula|quanto e|quanto da|nota|notas|arquivo|pasta|programa|jogo|tela|monitor|musica|modo|chov\w*)\b")


def _erro_sistema(tipo, **extra):
    """v13.4: aviso ESTRUTURADO ao modelo. Pesquisa: erro estruturado zerou ferramentas inventadas no Qwen3-8B."""
    d = {"erro": tipo}
    d.update(extra)
    return "[SISTEMA] " + json.dumps(d, ensure_ascii=False)


def _norm_simples(t):
    import unicodedata
    t = "".join(c for c in unicodedata.normalize("NFD", str(t or "").lower()) if unicodedata.category(c) != "Mn")
    return " ".join(re.sub(r"[^a-z0-9 ]+", " ", t).split())


def conversar(cfg, conversa, texto, origem, ctx, registrar=None, ao_estado=None, ao_texto=None, cancelar=None, motivo=""):
    """Mesmo contrato do ia.conversar (devolve dict). Levanta LocalErro."""
    from server import luther_ferramentas as ferr, memoria
    voz = origem.startswith("voz")
    ctx["cerebro"] = "local"
    defs = ferr.definicoes_ativas("local")
    defs_hist = {d["name"]: d for d in defs}
    msgs = [{"role": "system", "content": _sistema(cfg, origem, texto, motivo)}]
    for m in memoria.mensagens_recentes(500 if voz else 1200, max_mensagens=6 if voz else 10):
        c = m.get("content")
        if isinstance(c, str) and m.get("role") in ("user", "assistant"):
            if m["role"] == "assistant":               # v12.4: respostas antigas com código ensinavam o modelo a repetir
                c = _tirar_cacoetes(_limpar_texto(c, defs_hist)) or "(feito)"
            msgs.append({"role": m["role"], "content": c[:1500]})
    conteudo_user = texto
    try:                                               # v12.4: modo inglês — "não entendi" vira explicação em português
        from server import ingles
        if ingles.ligado():
            from server.comando import norm as _n
            if re.search(r"^(nao entendi|nao entendo|what|como assim|o que|repete|traduz|fala em portugues|em portugues)\b", _n(texto)):
                conteudo_user = ("[Ele NÃO entendeu sua última fala em inglês. Agora explique a MESMA ideia em PORTUGUÊS, curto e "
                                 "claro; depois diga a frase em inglês de novo, devagar, e peça para ele repetir.]\n" + texto)
            elif re.search(r"[a-zA-Z]", texto) and not re.search(r"[ãõçáéíóúâêô]", texto.lower()):
                conteudo_user = ("[Ele respondeu em inglês. Se tiver erro, comece com 'Quase!' e mostre em português o jeito certo "
                                 "(ex.: 'A gente fala I went, não I go yesterday'), peça para repetir; se estiver certo, elogie curto. "
                                 "Depois continue a conversa em inglês com uma pergunta fácil.]\n" + texto)
    except Exception:
        pass
    msgs.append({"role": "user", "content": _contexto_dinamico(texto) + conteudo_user})
    defs_por_nome = {d["name"]: d for d in defs}
    usadas, resposta, cancelado = [], "", False
    feitas = {}                                        # v12.4: (nome, args) já executados neste turno -> resultado
    ultima = None                                      # (nome, args, resultado) para a frase de confirmação
    t0 = time.time()
    tok_in = tok_out = 0
    modelo = cfg["modelo_local"].lower()
    temperatura = 0.15 if _PARECE_ACAO.search(_norm_simples(texto)) else 0.55
    nomes_validos = sorted(defs_por_nome)
    cobrado = False                                    # v13.4: já avisamos que ela afirmou ação sem ferramenta
    for rodada in range(5):
        if cancelar is not None and cancelar.is_set():
            cancelado = True
            break
        corpo = {"model": cfg["modelo_local"], "messages": msgs, "stream": False, "keep_alive": MANTER_CEREBRO,
                 "options": {"num_ctx": cfg["local_num_ctx"], "temperature": temperatura, "top_p": 0.9, "repeat_penalty": 1.12}}
        if modelo.startswith(("qwen3", "deepseek-r1", "gpt-oss")):
            corpo["think"] = False                     # v12.4: sem "pensar em voz alta" (mais rápido para voz)
        if rodada < 4 and defs:
            corpo["tools"] = _ferramentas_ollama(defs)
        r = _post(cfg, "/api/chat", corpo, cfg["local_tempo_limite_s"])
        tok_in += int(r.get("prompt_eval_count") or 0)
        tok_out += int(r.get("eval_count") or 0)
        msg = r.get("message") or {}
        todas = _chamadas(msg, defs_por_nome)
        chamadas = [c for c in todas if c[0] in defs_por_nome]
        inventadas = [c[0] for c in todas if c[0] not in defs_por_nome]
        if inventadas and not chamadas and rodada < 3:
            # v13.4: chamou ferramenta que não existe -> erro estruturado e nova chance (antes era ignorado calado)
            if registrar:
                registrar("ia_trava", "origem=%s; ferramenta inventada: %s" % (origem, ",".join(inventadas)[:80]))
            msgs.append({"role": "assistant", "content": msg.get("content") or ""})
            msgs.append({"role": "user", "content": _erro_sistema(
                "ferramenta_inexistente", chamada=inventadas[:3], ferramentas_validas=nomes_validos,
                instrucao="Use só uma ferramenta da lista. Se nenhuma serve, responda em texto que não consegue fazer isso.")})
            continue
        chave = lambda n, a: n + json.dumps(a, sort_keys=True, ensure_ascii=False)
        novas = [c for c in chamadas if chave(c[0], c[1]) not in feitas]
        if not novas:                                  # resposta final (ou só repetiu o que já fez)
            resposta = _limpar_texto(msg.get("content"), defs_por_nome)
            # v13.3: "marquei" / "vou checar" SEM ter usado ferramenta = mentira. Pede de novo; se insistir, fala a verdade.
            if not usadas and (cobrado or _AFIRMA_ACAO.search(_norm_simples(resposta))):
                if rodada < 2 and not cobrado:
                    cobrado = True
                    if registrar:
                        registrar("ia_trava", "origem=%s; disse que fez sem ferramenta: %s" % (origem, resposta[:80]))
                    msgs.append({"role": "assistant", "content": resposta})
                    msgs.append({"role": "user", "content": _erro_sistema(
                        "acao_sem_ferramenta", voce_disse=resposta[:120], ferramentas_chamadas=[],
                        ferramentas_validas=nomes_validos,
                        instrucao="Você afirmou uma ação sem chamar ferramenta. Chame a ferramenta certa agora. Se nenhuma "
                                  "serve, diga honestamente que não consegue. Nunca diga que fez sem fazer.")})
                    resposta = ""
                    continue
                resposta = "Desculpa, não consegui fazer isso agora. Pode repetir de outro jeito?"
            break
        texto_limpo = _limpar_texto(msg.get("content"), defs_por_nome)
        if any(c[2] for c in novas):                   # veio escrito no texto: monta tool_calls de verdade p/ o histórico
            msgs.append({"role": "assistant", "content": texto_limpo,
                         "tool_calls": [{"function": {"name": n, "arguments": a}} for n, a, _ in novas[:4]]})
        else:
            msgs.append({"role": "assistant", "content": msg.get("content") or "", "tool_calls": msg.get("tool_calls") or []})
        for nome, args, _ in novas[:4]:
            usadas.append(nome)
            conteudo, erro = ferr.executar(nome, args, ctx)
            if not isinstance(conteudo, str):
                conteudo = json.dumps({"erro": "conteúdo não suportado no modo local"})
            feitas[chave(nome, args)] = conteudo
            if nome != "conversa_encerrar":
                ultima = (nome, args, conteudo)
            msgs.append({"role": "tool", "content": conteudo[:4000], "tool_name": nome})
        if all(n == "conversa_encerrar" for n, _, _ in novas):
            resposta = texto_limpo                     # despedida: não precisa de outra rodada
            break
        if ao_estado:
            ao_estado("pensando")
    if not resposta and not cancelado:
        if ultima:
            resposta = confirmacao(*ultima)
        elif usadas and all(n == "conversa_encerrar" for n in usadas):
            resposta = "Falou, até mais!"
        else:
            resposta = "Pronto." if usadas else "Não consegui responder agora. Pode repetir?"
    if ao_texto is not None and resposta and not cancelado:
        ao_texto(resposta)
    memoria.adicionar_troca(origem, texto, (resposta + (" [interrompido pelo usuário]" if cancelado else "")).strip() or "[interrompido]",
                            ferramentas=usadas)
    if registrar:
        registrar("ia_chat", "origem=%s; cerebro=local; modelo=%s; motivo=%s; tokens entrada=%d saída=%d; %.1f s; ferramentas=%s" % (
            origem, cfg["modelo_local"], motivo or "-", tok_in, tok_out, time.time() - t0, ",".join(usadas) or "-"))
    return {"resposta": resposta, "ferramentas": usadas, "tokens": {"entrada": tok_in, "saida": tok_out, "cache": 0},
            "pedidos_painel": ctx.get("pedidos_painel", []), "nome": cfg["nome"], "cancelado": cancelado,
            "cerebro": "local", "encerrar": bool(ctx.get("encerrar")),
            "turno_ferramentas": list(ctx.get("turno_ferramentas") or [])}
