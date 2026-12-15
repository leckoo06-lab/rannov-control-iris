"""Memória da Íris — RANNOV CONTROL v10 / v10.1.

Uma conversa ÚNICA para tudo (voz do PC, voz do celular e chat do painel), guardada NO PC em
dados/memoria/ e carregada quando o servidor liga. Nada disso vai para o navegador além do que o
painel mostra a quem está logado, e nada vai no pacote (zip) de atualização.

  historico.jsonl  uma linha por mensagem: {"t": hora, "o": origem, "r": "user"|"assistant", "c": texto}
  resumos.json     {"dias": {"AAAA-MM-DD": "resumo"}, "resumido_ate": hora}  — resumo diário feito pelo modelo
  fatos.json       {"fatos": [{"id", "texto", "criado"}], "prox_id"}        — "lembra que…" (ferramentas)

  (v10.1: a resposta guardada ganha "f": [ferramentas usadas], opcional.)

v10.1 — ao mandar um pedido para a Anthropic vão: as mensagens mais recentes (até um orçamento de tokens),
SEM as frases que a Íris só repetia (anti-eco) e com as respostas antigas encurtadas — o disco não muda;
e, da memória, só os fatos e trechos do diário que têm a ver com a pergunta (ou o diário, se a pergunta
for sobre o passado). O resto fica para a ferramenta memoria_buscar. Texto que parece senha, chave ou cartão é trocado por
[removido] antes de ir para o disco; fatos assim são recusados.
"""
import json
import os
import re
import threading
import time
import unicodedata
from datetime import datetime, timedelta

from server.plataforma import PASTA_PROJETO

PASTA = os.path.join(PASTA_PROJETO, "dados", "memoria")
ARQ_HIST = os.path.join(PASTA, "historico.jsonl")
ARQ_RESUMOS = os.path.join(PASTA, "resumos.json")
ARQ_FATOS = os.path.join(PASTA, "fatos.json")
MAX_MENSAGENS_DISCO = 4000          # o arquivo guarda as últimas 4000 mensagens (o mais antigo fica nos resumos)
MAX_FATOS = 200
DIAS_RESUMO_NO_PEDIDO = 7
FICAR_SEM_RESUMIR = 12              # as 12 mensagens mais recentes nunca precisam de resumo (vão inteiras)
PENDENTES_PARA_RESUMIR = 8

_trava = threading.RLock()
_estado = {"carregado": False, "hist": [], "resumos": {"dias": {}, "resumido_ate": 0.0}, "fatos": {"fatos": [], "prox_id": 1},
           "resumindo": False}

# ---------------------------------------------------------------- segredos
_SEGREDOS = [
    re.compile(r"\bsk-[A-Za-z0-9_\-]{8,}"),                                   # chaves de API
    re.compile(r"\b(?=[A-Za-z0-9_\-]*\d)(?=[A-Za-z0-9_\-]*[A-Za-z])[A-Za-z0-9_\-]{28,}\b"),  # tokens longos
    re.compile(r"\b(?:\d[ .\-]?){15,19}\b"),                                  # número de cartão
    # "senha do wifi é batata123", "pin: 1234", "token = abc"…  (até 4 palavras entre a palavra e o "é"/":")
    re.compile(r"\b(senhas?|password|passwd|pin|token|api[ _-]?key|chave de api|chave da api|chave da anthropic|cvv|código de segurança)\b"
               r"(?:\s+[^\s:=]+){0,4}?\s*(?:[:=]|\s(?:é|eh|e|era|seria|fica)\s)\s*\S+", re.I),
    # "minha senha batata123" (valor com número logo depois da palavra)
    re.compile(r"\b(senha|password|passwd|pin|token|cvv)\b\s*(?=\S*\d)\S{4,}", re.I),
]


def tem_segredo(texto):
    return any(r.search(str(texto or "")) for r in _SEGREDOS)


def limpar_segredos(texto):
    t = str(texto or "")
    for r in _SEGREDOS:
        t = r.sub("[removido]", t)
    return t


def estimar_tokens(texto):
    """Estimativa simples (português: ~3,5 letras por token)."""
    return int(len(str(texto or "")) / 3.5) + 1


def _norm(t):
    t = unicodedata.normalize("NFKD", str(t or "").lower())
    return " ".join("".join((c if c.isalnum() else " ") for c in t if not unicodedata.combining(c)).split())


# ---------------------------------------------------------------- disco
def _ler_json(caminho, padrao):
    try:
        with open(caminho, encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else padrao
    except (OSError, ValueError):
        return padrao


def _gravar_json(caminho, dados):
    os.makedirs(PASTA, exist_ok=True)
    tmp = caminho + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(dados, f, ensure_ascii=False, indent=1)
    os.replace(tmp, caminho)


def _carregar():
    with _trava:
        if _estado["carregado"]:
            return
        hist = []
        try:
            with open(ARQ_HIST, encoding="utf-8") as f:
                for linha in f:
                    try:
                        m = json.loads(linha)
                    except ValueError:
                        continue
                    if isinstance(m, dict) and m.get("r") in ("user", "assistant") and isinstance(m.get("c"), str):
                        h = {"t": float(m.get("t") or 0), "o": str(m.get("o") or ""), "r": m["r"], "c": m["c"]}
                        if isinstance(m.get("f"), list):          # v10.1: ferramentas usadas naquela resposta
                            h["f"] = [str(x) for x in m["f"]][:12]
                        hist.append(h)
        except OSError:
            pass
        _estado["hist"] = hist[-MAX_MENSAGENS_DISCO:]
        r = _ler_json(ARQ_RESUMOS, {})
        _estado["resumos"] = {"dias": {k: str(v) for k, v in (r.get("dias") or {}).items() if isinstance(k, str)},
                              "resumido_ate": float(r.get("resumido_ate") or 0)}
        fa = _ler_json(ARQ_FATOS, {})
        fatos = [x for x in (fa.get("fatos") or []) if isinstance(x, dict) and isinstance(x.get("texto"), str) and isinstance(x.get("id"), int)]
        _estado["fatos"] = {"fatos": fatos[-MAX_FATOS:], "prox_id": max([int(fa.get("prox_id") or 1)] + [x["id"] + 1 for x in fatos])}
        _estado["carregado"] = True


def _regravar_hist():
    os.makedirs(PASTA, exist_ok=True)
    tmp = ARQ_HIST + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        for m in _estado["hist"]:
            f.write(json.dumps(m, ensure_ascii=False) + "\n")
    os.replace(tmp, ARQ_HIST)


def recarregar():
    """Só para testes: esquece o que está na memória do processo e lê o disco de novo."""
    with _trava:
        _estado["carregado"] = False
    _carregar()


# ---------------------------------------------------------------- conversa
def adicionar_troca(origem, pergunta, resposta, quando=None, ferramentas=None):
    """ferramentas: (v10.1) nomes das ferramentas usadas nesta resposta (vão no campo "f"; ajudam o modelo a saber
    que já conferiu algo, sem precisar repetir)."""
    _carregar()
    t = float(quando or time.time())
    novas = [{"t": t, "o": origem, "r": "user", "c": limpar_segredos(pergunta)[:2000]},
             {"t": t + 0.001, "o": origem, "r": "assistant", "c": limpar_segredos(resposta)[:4000] or "[sem resposta]"}]
    if ferramentas:
        novas[1]["f"] = sorted({str(x) for x in ferramentas})[:12]
    with _trava:
        _estado["hist"].extend(novas)
        if len(_estado["hist"]) > MAX_MENSAGENS_DISCO + 200:
            _estado["hist"] = _estado["hist"][-MAX_MENSAGENS_DISCO:]
            _regravar_hist()
        else:
            os.makedirs(PASTA, exist_ok=True)
            with open(ARQ_HIST, "a", encoding="utf-8") as f:
                for m in novas:
                    f.write(json.dumps(m, ensure_ascii=False) + "\n")


def descartar_ultima_troca():
    """A pessoa só fez uma pausa e continuou: a última pergunta (incompleta) sai, vai junto com a continuação."""
    _carregar()
    with _trava:
        h = _estado["hist"]
        if h and h[-1]["r"] == "assistant":
            h.pop()
        if h and h[-1]["r"] == "user":
            h.pop()
        _regravar_hist()


def ajustar_ultima_resposta(falado):
    """Depois de uma interrupção, fica guardado só o que a Íris chegou a falar."""
    _carregar()
    with _trava:
        h = _estado["hist"]
        if h and h[-1]["r"] == "assistant":
            h[-1]["c"] = (limpar_segredos(falado or "").strip() + " [interrompido pelo usuário]").strip()[:4000]
            _regravar_hist()


def _rotulo_tempo(t, agora):
    d = datetime.fromtimestamp(t)
    hoje = agora.date()
    if d.date() == hoje:
        dia = "hoje"
    elif d.date() == hoje - timedelta(days=1):
        dia = "ontem"
    else:
        dia = d.strftime("%d/%m")
    return "%s %s" % (dia, d.strftime("%H:%M"))


# ---------------------------------------------------------------- v10.1: anti-repetição (só no que vai para a IA; o disco não muda)
_PARADAS = set("""a o as os um uma uns umas de da do das dos em na no nas nos por para pra pro com sem que se e ou mas
ja já tambem também eu voce você ele ela isso esse essa este esta aqui ali la lá ser estar esta está estao estão foi era
sim nao não mais menos muito pouco como quando onde porque pois entao então agora tudo bem ok certo pronto vai vou
me te lhe seu sua meu minha nosso nossa ao aos à às pelo pela pelos pelas num numa luther brother""".split())
SEMELHANCA_REPETIDA = 0.75      # 75% das palavras da frase já foram ditas antes pela Íris = frase repetida
MIN_PALAVRAS_REPETIDA = 4


def _palavras(texto):
    """Palavras "de conteúdo" normalizadas (sem acento, sem palavras vazias, só o começo: 'consultado' = 'consu').
    Números contam como palavras (10 de dezembro ≠ 11 de dezembro)."""
    out = set()
    for w in _norm(texto).split():
        if w.isdigit():
            out.add(w)
        elif len(w) >= 3 and w not in _PARADAS:
            out.add(w[:5])
    return out


def _frases(texto):
    return [f for f in re.split(r"(?<=[.!?])\s+", str(texto or "").strip()) if f.strip()]


def _sem_eco(msgs):
    """Tira das respostas ANTIGAS da Íris as frases que só repetem o que ele já tinha dito antes na mesma janela
    (ex.: 'Também confirmei que a consulta no dentista é dia 10…' colado em toda resposta). Fica a 1ª vez.
    Uma frase só é mantida mesmo repetida se o usuário perguntou daquilo logo antes."""
    vistas = set()                     # palavras já ditas pela Íris nesta janela
    ultima_pergunta = set()
    saida = []
    for m in msgs:
        if m["r"] == "user":
            ultima_pergunta = _palavras(m["c"])
            saida.append(m)
            continue
        manter, novas = [], set()
        for f in _frases(m["c"]):
            p = _palavras(f)
            repetida = (len(p) >= MIN_PALAVRAS_REPETIDA and len(p & vistas) / len(p) >= SEMELHANCA_REPETIDA
                        and len(p & ultima_pergunta) < 2)       # o usuário perguntou daquilo: pode repetir
            if not repetida:
                manter.append(f)
            novas |= p
        vistas |= novas
        c = " ".join(manter).strip() or "[já respondido antes]"
        saida.append(dict(m, c=c))
    return saida


def _encurtar(texto, max_frases=2, max_letras=260):
    fr = _frases(texto)
    c = " ".join(fr[:max_frases])
    if len(c) > max_letras:
        c = c[:max_letras].rsplit(" ", 1)[0]
    return c + (" …" if c != str(texto).strip() else "")


def mensagens_recentes(orcamento_tokens=1500, agora=None, max_mensagens=None, anti_eco=True):
    """Últimas mensagens até o orçamento. Começa com 'user' e alterna user/assistant.
    Mensagens de outro dia ou de mais de 1 hora atrás ganham um rótulo de quando foram ditas.
    v10.1 (anti_eco): frases repetidas nas respostas antigas saem, e as respostas antes das 2 últimas ficam
    só com o começo (2 frases). Assim um "vício" (repetir sempre a mesma coisa) não se copia de resposta em resposta."""
    _carregar()
    agora_dt = datetime.fromtimestamp(agora) if agora else datetime.now()
    agora_t = agora_dt.timestamp()
    with _trava:
        hist = list(_estado["hist"][-60:])
    if anti_eco:
        hist = _sem_eco(hist)
        idx_assist = [i for i, m in enumerate(hist) if m["r"] == "assistant"]
        antigas = set(idx_assist[:-2])
        hist = [dict(m, c=_encurtar(m["c"])) if i in antigas else m for i, m in enumerate(hist)]
    escolhidas, total = [], 0
    for m in reversed(hist):
        c = m["c"]
        custo = estimar_tokens(c) + 4
        if escolhidas and (total + custo > orcamento_tokens or (max_mensagens and len(escolhidas) >= max_mensagens)):
            break
        if not escolhidas and custo > orcamento_tokens:
            c = c[:int(orcamento_tokens * 3.5)]
            custo = orcamento_tokens
        escolhidas.append(dict(m, c=c))
        total += custo
    escolhidas.reverse()
    while escolhidas and escolhidas[0]["r"] != "user":
        escolhidas.pop(0)
    saida = []
    for m in escolhidas:
        c = m["c"]
        if m["r"] == "user" and (agora_t - m["t"] > 3600 or datetime.fromtimestamp(m["t"]).date() != agora_dt.date()):
            c = "[%s] %s" % (_rotulo_tempo(m["t"], agora_dt), c)
        if saida and saida[-1]["role"] == m["r"]:
            saida[-1]["content"] += "\n" + c                     # nunca duas seguidas do mesmo lado
        else:
            saida.append({"role": m["r"], "content": c})
    if saida and saida[-1]["role"] == "user":
        saida.append({"role": "assistant", "content": "[sem resposta]"})
    return saida


def ferramentas_recentes(n_mensagens=12):
    """[(hora, [ferramentas])] das últimas respostas: o modelo fica sabendo que JÁ conferiu/fez, sem repetir."""
    _carregar()
    with _trava:
        hist = list(_estado["hist"][-n_mensagens:])
    return [(datetime.fromtimestamp(m["t"]).strftime("%H:%M"), m["f"]) for m in hist if m["r"] == "assistant" and m.get("f")]


# ---------------------------------------------------------------- v10.1: memória como BUSCA (relevância simples)
_PERGUNTA_DO_PASSADO = re.compile(
    r"\b(lembr\w*|conversamos|conversei|falamos|falei|eu disse|te disse|voc[eê] disse|ontem|anteontem|hoje cedo|de manh[ãa]"
    r"|semana passada|outro dia|aquele assunto|daquilo|o que (?:voc[eê]|a gente) (?:sabe|lembra|conversou|falou))\b", re.I)


def pergunta_do_passado(texto):
    return bool(_PERGUNTA_DO_PASSADO.search(str(texto or "")))


def _pontos(consulta, texto):
    return len(consulta & _palavras(texto))


def contexto_relevante(pergunta, agora=None, max_letras=1400):
    """O que da memória (fatos e resumos) ajuda NESTA pergunta. Barato: conta palavras em comum.
    - pergunta sobre o passado ("o que conversamos de manhã?"): resumos do dia citado (ou dos últimos 3 dias) + fatos;
    - pergunta comum: só fatos/trechos de resumo que tenham palavras em comum com a pergunta (no máx. 5 + 3)."""
    _carregar()
    agora_dt = datetime.fromtimestamp(agora) if agora else datetime.now()
    with _trava:
        fatos = list(_estado["fatos"]["fatos"])
        dias = dict(_estado["resumos"]["dias"])
    q = _palavras(pergunta)
    passado = pergunta_do_passado(pergunta)
    hoje = agora_dt.strftime("%Y-%m-%d")
    ontem = (agora_dt - timedelta(days=1)).strftime("%Y-%m-%d")
    nome = lambda d: "hoje" if d == hoje else "ontem" if d == ontem else datetime.strptime(d, "%Y-%m-%d").strftime("%d/%m")
    limite = (agora_dt - timedelta(days=DIAS_RESUMO_NO_PEDIDO)).strftime("%Y-%m-%d")
    partes = []
    if fatos:
        if passado or re.search(r"\b(sobre mim|de mim|meus? gostos?|prefer\w*)\b", _norm(pergunta)):
            escolhidos = fatos[-15:]
        else:
            escolhidos = sorted((f for f in fatos if _pontos(q, f["texto"]) >= 1), key=lambda f: -_pontos(q, f["texto"]))[:5]
        if escolhidos:
            partes.append("Fatos guardados (id entre colchetes):\n" + "\n".join("- [%d] %s" % (f["id"], f["texto"]) for f in escolhidos))
    recentes = sorted((d for d in dias if d >= limite), reverse=True)
    if recentes:
        if passado:
            n = _norm(pergunta)
            alvo = [d for d in recentes if (d == ontem and "ontem" in n) or (d == hoje and re.search(r"\bhoje|manha|tarde|noite|agora ha pouco\b", n))]
            alvo = alvo or recentes[:3]
            partes.append("Registro do que aconteceu:\n" + "\n".join("- %s: %s" % (nome(d), dias[d][:700]) for d in sorted(alvo)))
        else:
            itens = []
            for d in recentes:
                for it in re.split(r";|\n", dias[d]):
                    it = it.strip(" -•")
                    if it and _pontos(q, it) >= 2:
                        itens.append((-_pontos(q, it), d, it))
            if itens:
                partes.append("Trechos do registro de conversas:\n" + "\n".join("- %s: %s" % (nome(d), it[:200]) for _, d, it in sorted(itens)[:3]))
    texto = "\n".join(partes)
    return texto[:max_letras]


def buscar(consulta, n=8):
    """Ferramenta memoria_buscar: procura nos fatos, resumos e conversas guardadas (palavras em comum)."""
    _carregar()
    with _trava:
        fatos = list(_estado["fatos"]["fatos"])
        dias = dict(_estado["resumos"]["dias"])
        hist = list(_estado["hist"])
    q = _palavras(consulta)
    if not q:
        return []
    achados = []
    for f in fatos:
        p = _pontos(q, f["texto"])
        if p:
            achados.append((p + 1, "fato", f.get("criado", ""), f["texto"]))
    for d, r in dias.items():
        for it in re.split(r";|\n", r):
            p = _pontos(q, it)
            if p:
                achados.append((p, "resumo", datetime.strptime(d, "%Y-%m-%d").strftime("%d/%m/%Y"), it.strip()[:240]))
    for m in hist:
        p = _pontos(q, m["c"])
        if p:
            achados.append((p, "usuário disse" if m["r"] == "user" else "Íris disse",
                            datetime.fromtimestamp(m["t"]).strftime("%d/%m/%Y %H:%M"), m["c"][:240]))
    achados.sort(key=lambda x: (-x[0], x[2]), reverse=False)
    return [{"tipo": t, "quando": w, "texto": c} for _, t, w, c in achados[:max(1, min(int(n or 8), 15))]]


def historico_painel(n=40):
    _carregar()
    with _trava:
        return [{"role": m["r"], "content": m["c"], "origem": m["o"], "t": m["t"]} for m in _estado["hist"][-n:]]


# ---------------------------------------------------------------- resumos diários
def pendentes_resumo():
    """{dia: [mensagens]} ainda não resumidas, sem as mais recentes (essas vão inteiras)."""
    _carregar()
    with _trava:
        hist = _estado["hist"][:-FICAR_SEM_RESUMIR] if len(_estado["hist"]) > FICAR_SEM_RESUMIR else []
        ate = _estado["resumos"]["resumido_ate"]
    dias = {}
    for m in hist:
        if m["t"] > ate:
            dias.setdefault(datetime.fromtimestamp(m["t"]).strftime("%Y-%m-%d"), []).append(m)
    return dias


def precisa_resumir():
    p = pendentes_resumo()
    return sum(len(v) for v in p.values()) >= PENDENTES_PARA_RESUMIR or (p and min(p) != time.strftime("%Y-%m-%d"))


def resumir(chamar_modelo, registrar=None):
    """chamar_modelo(sistema, texto) -> resumo. Faz um resumo por dia (junta com o que já havia)."""
    with _trava:
        if _estado["resumindo"]:
            return 0
        _estado["resumindo"] = True
    feitos = 0
    try:
        for dia, msgs in sorted(pendentes_resumo().items()):
            anterior = _estado["resumos"]["dias"].get(dia, "")
            linhas = ["%s %s: %s" % (datetime.fromtimestamp(m["t"]).strftime("%H:%M"), "Usuário" if m["r"] == "user" else "Íris", m["c"][:600])
                      for m in msgs]
            texto = (("Resumo que já existia deste dia:\n%s\n\n" % anterior) if anterior else "") + "Conversa nova:\n" + "\n".join(linhas)
            sistema = ("Você escreve o DIÁRIO das conversas do assistente Íris com o usuário, dia %s. Em português, no máximo "
                       "120 palavras, em tópicos curtos separados por ponto e vírgula, no PASSADO e com o período (manhã/tarde/noite): "
                       "o que o usuário perguntou ou pediu e o que foi feito (ex.: 'tarde: pediu para marcar consulta no dentista em "
                       "10/12 às 15h; foi marcada na agenda'). Registre preferências que ele disse. Junte com o diário que já existia, "
                       "sem repetir itens. NÃO escreva lembretes, pendências, avisos ou instruções para o assistente (nada de "
                       "'lembrar o usuário de…' ou 'confirmar…'): a agenda já cuida dos avisos. Não registre pedidos de desculpa nem "
                       "repetições do próprio assistente. Não invente nada. Nunca inclua senhas, chaves, códigos ou números de cartão. "
                       "Responda só com o diário." % datetime.strptime(dia, "%Y-%m-%d").strftime("%d/%m/%Y"))
            resumo = limpar_segredos((chamar_modelo(sistema, texto) or "").strip())[:1500]
            if not resumo:
                continue
            with _trava:
                _estado["resumos"]["dias"][dia] = resumo
                _estado["resumos"]["resumido_ate"] = max(_estado["resumos"]["resumido_ate"], msgs[-1]["t"])
                _gravar_json(ARQ_RESUMOS, _estado["resumos"])
            feitos += 1
            if registrar:
                registrar("memoria_resumo", "dia %s: %d mensagens resumidas" % (dia, len(msgs)))
    finally:
        with _trava:
            _estado["resumindo"] = False
    return feitos


# ---------------------------------------------------------------- fatos ("lembra que…")
class MemoriaErro(ValueError):
    pass


def lembrar(texto):
    _carregar()
    t = " ".join(str(texto or "").split())
    if len(t) < 3 or len(t) > 300:
        raise MemoriaErro("o fato deve ter de 3 a 300 letras")
    if tem_segredo(t):
        raise MemoriaErro("parece senha, chave ou número de cartão: isso eu não guardo")
    with _trava:
        fatos = _estado["fatos"]["fatos"]
        for f in fatos:
            if _norm(f["texto"]) == _norm(t):
                return dict(f, ja_existia=True)
        if len(fatos) >= MAX_FATOS:
            raise MemoriaErro("memória cheia (%d fatos); apague alguns no painel" % MAX_FATOS)
        f = {"id": _estado["fatos"]["prox_id"], "texto": t, "criado": time.strftime("%Y-%m-%d %H:%M")}
        _estado["fatos"]["prox_id"] += 1
        fatos.append(f)
        _gravar_json(ARQ_FATOS, _estado["fatos"])
        return dict(f)


def esquecer(id_=None, texto=None):
    """Apaga pelo id, ou os fatos que contêm o texto. Devolve a lista apagada."""
    _carregar()
    with _trava:
        fatos = _estado["fatos"]["fatos"]
        if id_ is not None:
            sai = [f for f in fatos if f["id"] == id_]
        else:
            alvo = _norm(texto)
            sai = [f for f in fatos if alvo and alvo in _norm(f["texto"])] if len(alvo) >= 3 else []
        if sai:
            _estado["fatos"]["fatos"] = [f for f in fatos if f not in sai]
            _gravar_json(ARQ_FATOS, _estado["fatos"])
        return [dict(f) for f in sai]


def listar_fatos():
    _carregar()
    with _trava:
        return [dict(f) for f in _estado["fatos"]["fatos"]]


def apagar_tudo():
    with _trava:
        for a in (ARQ_HIST, ARQ_RESUMOS, ARQ_FATOS):
            try:
                os.remove(a)
            except OSError:
                pass
        _estado.update(hist=[], resumos={"dias": {}, "resumido_ate": 0.0}, fatos={"fatos": [], "prox_id": 1}, carregado=True)


# ---------------------------------------------------------------- para o pedido e para o painel
def bloco_sistema(agora=None):
    """Texto com fatos e resumos dos últimos dias, para o fim do prompt de sistema."""
    _carregar()
    agora_dt = datetime.fromtimestamp(agora) if agora else datetime.now()
    with _trava:
        fatos = list(_estado["fatos"]["fatos"])
        dias = dict(_estado["resumos"]["dias"])
    partes = []
    if fatos:
        linhas, tam = [], 0
        for f in reversed(fatos):                      # os mais novos primeiro (cabe até ~1000 tokens)
            l = "- [%d] %s" % (f["id"], f["texto"])
            tam += len(l)
            if tam > 3500:
                break
            linhas.append(l)
        partes.append("FATOS QUE O USUÁRIO PEDIU PARA VOCÊ LEMBRAR (id entre colchetes):\n" + "\n".join(reversed(linhas)))
    limite = (agora_dt - timedelta(days=DIAS_RESUMO_NO_PEDIDO)).strftime("%Y-%m-%d")
    recentes = sorted(d for d in dias if d >= limite)
    if recentes:
        hoje = agora_dt.strftime("%Y-%m-%d")
        ontem = (agora_dt - timedelta(days=1)).strftime("%Y-%m-%d")
        nome = lambda d: "Hoje" if d == hoje else "Ontem" if d == ontem else datetime.strptime(d, "%Y-%m-%d").strftime("%d/%m")
        partes.append("RESUMO DAS CONVERSAS ANTERIORES (as mensagens mais recentes vêm inteiras depois):\n" +
                      "\n".join("- %s: %s" % (nome(d), dias[d][:900]) for d in recentes))
    return "\n\n".join(partes)


def estado():
    _carregar()
    with _trava:
        hist = list(_estado["hist"])
        dias_res = dict(_estado["resumos"]["dias"])
        fatos = list(_estado["fatos"]["fatos"])
    dias = {datetime.fromtimestamp(m["t"]).strftime("%Y-%m-%d") for m in hist} | set(dias_res)
    return {"fatos": fatos, "n_fatos": len(fatos), "n_mensagens": len(hist), "n_dias": len(dias), "n_resumos": len(dias_res),
            "desde": min(dias) if dias else None, "tokens_memoria": estimar_tokens(bloco_sistema()),
            "pasta": "dados\\memoria"}
