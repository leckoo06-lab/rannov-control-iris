"""Íris — assistente de IA do RANNOV CONTROL v10 (API da Anthropic, Claude; v9: streaming para a voz;
v10: memória única e persistente entre conversas e dias — server/memoria.py;
v10.1: prompt novo "responda só o que foi pedido agora", histórico sem repetições, memória só quando é relevante;
v11: atalhos locais sem IA — "para"/"soneca" com alarme tocando e o "sim/não" da confirmação falada de fechar programa;
v12: perfil do dono no prompt fixo (em cache), busca na web da Anthropic com limite diário, especialista (modelo mais forte,
com limite), ferramentas MCP ligadas no painel, CÉREBRO LOCAL (Ollama) quando a Anthropic não dá ou quando forçado).

  * O navegador NUNCA fala com a Anthropic: tudo passa pelo servidor do PC.
  * A chave vem da variável de ambiente ANTHROPIC_API_KEY ou do arquivo config/anthropic.key
    (fora da pasta dashboard). Nunca vai para o navegador, para o registro nem para mensagens de erro.
  * Biblioteca padrão (urllib): nenhum pacote novo.
  * Ferramentas (server/luther_ferramentas.py): agenda, leituras do PC, volume, saída de som,
    janelas, jogos, casa inteligente, tela e alarmes. Desligar/reiniciar/suspender: NUNCA (só o botão de segurar do painel).
    v11: fechar programa só com o "sim" do usuário na frase seguinte (server/confirmacao_voz.py), nunca pela IA sozinha.
  * v10: a conversa fica no PC (dados/memoria); o registro guarda só ação, origem, modelo e contagem de tokens.
"""
import json
import os
import re
import ssl
import threading
import time
import urllib.error
import urllib.request
from collections import deque
from datetime import datetime

from server.configuracao import _ler_json
from server.plataforma import PASTA_CONFIG

ARQUIVO_CFG = os.path.join(PASTA_CONFIG, "ia.json")
ARQUIVO_CHAVE = os.path.join(PASTA_CONFIG, "anthropic.key")
URL_BASE = os.environ.get("RANNOV_ANTHROPIC_URL", "https://api.anthropic.com").rstrip("/")   # só por variável (testes)
CFG_PADRAO = {
    "nome": "Íris",
    "modelo": "claude-haiku-5-5",          # rápido e barato; troque por "claude-sonnet-5-5" se quiser mais capricho
    "max_tokens": 1024,
    "anthropic_version": "2023-06-01",
    "limite_por_minuto": 8,
    "limite_por_dia": 300,
    "historico_mensagens": 12,             # (v10: não é mais usado; veja memoria_tokens_painel)
    "max_tokens_voz": 400,                 # v8: respostas faladas são curtas (mais rápido)
    "historico_voz": 8,                    # (v10: não é mais usado; veja memoria_tokens_voz)
    "max_rodadas_ferramentas": 8,           # v12.1: 8 (era 6) para pedidos de vários passos; teto 10
    "memoria_tokens_voz": 700,            # v10: quanto da conversa recente vai inteira em cada pedido (voz)
    "memoria_tokens_painel": 2000,         # v10: idem, chat do painel
    "tempo_limite_s": 60,
    "parametros_extras": {},
    # v12 — cérebro local (Ollama no próprio PC)
    "cerebro": "auto",                     # auto (nuvem; local se a nuvem falhar) | nuvem | local
    "ollama_url": "http://127.0.0.1:11434",
    "modelo_local": "qwen2.5:7b",
    "local_num_ctx": 8192,
    "local_tempo_limite_s": 90,
}
CEREBROS = ("auto", "nuvem", "local")
# erros da Anthropic que fazem o modo "auto" passar para o cérebro local (e por quanto tempo evitar a nuvem)
PAUSA_NUVEM = {"sem_chave": 600, "chave": 600, "creditos": 600, "permissao": 600, "modelo": 600, "rede": 60, "sobrecarga": 60,
               "limite": 120, "http": 60, "stream": 30, "resposta": 30}
_cerebro = {"ativo": None, "pausa_ate": 0.0, "motivo": "", "quando": 0.0}
DIAS = ["segunda-feira", "terça-feira", "quarta-feira", "quinta-feira", "sexta-feira", "sábado", "domingo"]
_conversas = {}               # chave -> deque de {"role", "content"(texto)}
_travas = {}
_trava_global = threading.Lock()
_uso = {"minuto": deque(), "dia": None, "contagem_dia": 0, "tokens_entrada_dia": 0, "tokens_saida_dia": 0}


class IAErro(Exception):
    def __init__(self, mensagem, status=502, codigo="erro"):
        super().__init__(mensagem)
        self.mensagem, self.status, self.codigo = mensagem, status, codigo


def ler_cfg():
    cfg = dict(CFG_PADRAO)
    dados = _ler_json(ARQUIVO_CFG) or {}
    for k, padrao in CFG_PADRAO.items():
        v = dados.get(k)
        if v is None:
            continue
        if isinstance(padrao, bool) or type(v) is not type(padrao):
            continue
        cfg[k] = v
    cfg["max_tokens"] = max(64, min(cfg["max_tokens"], 8192))
    cfg["historico_mensagens"] = max(2, min(cfg["historico_mensagens"], 40))
    cfg["max_tokens_voz"] = max(128, min(cfg["max_tokens_voz"], cfg["max_tokens"]))
    cfg["historico_voz"] = max(2, min(cfg["historico_voz"], 20))
    if dados.get("max_rodadas_ferramentas") == 6:        # v12.1: 6 era o padrão antigo copiado no ia.json: sobe para 8
        cfg["max_rodadas_ferramentas"] = CFG_PADRAO["max_rodadas_ferramentas"]
    cfg["max_rodadas_ferramentas"] = max(1, min(cfg["max_rodadas_ferramentas"], 10))
    cfg["memoria_tokens_voz"] = max(300, min(cfg["memoria_tokens_voz"], 8000))
    cfg["memoria_tokens_painel"] = max(300, min(cfg["memoria_tokens_painel"], 12000))
    cfg["nome"] = str(cfg["nome"])[:30] or "Íris"
    if cfg["cerebro"] not in CEREBROS:
        cfg["cerebro"] = "auto"
    cfg["local_num_ctx"] = max(2048, min(cfg["local_num_ctx"], 32768))
    cfg["local_tempo_limite_s"] = max(15, min(cfg["local_tempo_limite_s"], 300))
    if not re.fullmatch(r"[A-Za-z0-9._:/\-]{1,80}", cfg["modelo_local"]):
        cfg["modelo_local"] = CFG_PADRAO["modelo_local"]
    return cfg


def _chave():
    """(chave, origem) ou (None, None). Nunca registrar o valor."""
    k = os.environ.get("ANTHROPIC_API_KEY", "").strip()
    if k:
        return k, "variavel"
    try:
        with open(ARQUIVO_CHAVE, encoding="utf-8-sig") as f:
            k = f.read().strip().strip('"').strip("'")
    except OSError:
        k = ""
    if k and all(32 < ord(c) < 127 for c in k) and len(k) < 400:
        return k, "arquivo"
    return None, None


def estado():
    from server import cerebro_local, integracoes
    cfg = ler_cfg()
    k, origem = _chave()
    st_local = cerebro_local.status(cfg)
    pausa = max(0, int(_cerebro["pausa_ate"] - time.time()))
    if cfg["cerebro"] == "local":
        previsto = "local"
    elif cfg["cerebro"] == "nuvem":
        previsto = "nuvem" if k else "nenhum"
    else:
        previsto = "nuvem" if (k and not pausa) else ("local" if st_local["ok"] else ("nuvem" if k else "nenhum"))
    return {"nome": cfg["nome"], "configurada": bool(k), "origem_chave": origem, "modelo": cfg["modelo"],
            "limite_por_minuto": cfg["limite_por_minuto"], "limite_por_dia": cfg["limite_por_dia"],
            "usadas_hoje": _uso["contagem_dia"] if _uso["dia"] == time.strftime("%Y-%m-%d") else 0,
            "aviso": None if (k or st_local["ok"]) else "Configure a chave da Anthropic (veja o LEIA-ME, parte ÍRIS) ou abra o Ollama.",
            # v12
            "cerebro": {"modo": cfg["cerebro"], "previsto": previsto, "ultimo": _cerebro["ativo"], "motivo": _cerebro["motivo"],
                        "nuvem_pausada_s": pausa, "modelo_local": cfg["modelo_local"],
                        "ollama": {"ok": st_local["ok"], "modelo_instalado": st_local["modelo_instalado"], "erro": st_local["erro"]}},
            "uso_v12": integracoes.uso_hoje(), "limites_v12": integracoes.ler()["limites"]}


def definir_cerebro(modo):
    if modo not in CEREBROS:
        raise IAErro("cérebro deve ser auto, nuvem ou local", 400, "invalido")
    from server.configuracao import _gravar_json
    d = _ler_json(ARQUIVO_CFG) or {}
    d["cerebro"] = modo
    _gravar_json(ARQUIVO_CFG, d)
    _cerebro["pausa_ate"] = 0.0                       # trocar de modo = tenta a nuvem de novo
    return estado()


def _checar_limite(cfg):
    agora = time.time()
    with _trava_global:
        hoje = time.strftime("%Y-%m-%d")
        if _uso["dia"] != hoje:
            _uso.update(dia=hoje, contagem_dia=0, tokens_entrada_dia=0, tokens_saida_dia=0)
        m = _uso["minuto"]
        while m and agora - m[0] > 60:
            m.popleft()
        if len(m) >= cfg["limite_por_minuto"]:
            raise IAErro("Muitas perguntas seguidas. Espere %d s." % (61 - int(agora - m[0])), 429, "limite")
        if _uso["contagem_dia"] >= cfg["limite_por_dia"]:
            raise IAErro("Limite diário de perguntas atingido (%d). Aumente em config/ia.json se quiser." % cfg["limite_por_dia"], 429, "limite")
        m.append(agora)
        _uso["contagem_dia"] += 1


class IACancelado(Exception):
    """A resposta em andamento foi interrompida (o usuário falou por cima da Íris)."""


def _req(cfg, chave, corpo):
    dados = json.dumps(corpo).encode("utf-8")
    return urllib.request.Request(URL_BASE + "/v1/messages", data=dados, method="POST", headers={
        "content-type": "application/json", "x-api-key": chave, "anthropic-version": cfg["anthropic_version"],
        "user-agent": "rannov-control/10.1"})


def _erro_http(e, cfg, chave):
    try:
        msg = json.loads(e.read().decode("utf-8", "replace")).get("error", {}).get("message", "")
    except Exception:
        msg = ""
    msg = (msg or "").replace(chave, "***")[:200]
    if e.code == 401:
        return IAErro("A Anthropic recusou a chave. Confira/gere outra em console.anthropic.com e grave de novo.", 502, "chave")
    if e.code == 403:
        return IAErro("A chave não tem permissão para este modelo (%s)." % msg, 502, "permissao")
    if e.code == 404:
        return IAErro("Modelo '%s' não encontrado. Troque em config/ia.json." % cfg["modelo"], 502, "modelo")
    if e.code == 429:
        return IAErro("A Anthropic pediu para esperar (limite da conta). Tente em instantes.", 429, "limite")
    if e.code == 400 and "credit" in msg.lower():
        return IAErro("Sem créditos na conta da Anthropic. Recarregue em console.anthropic.com.", 402, "creditos")
    if e.code in (500, 502, 503, 529):
        return IAErro("A Anthropic está sobrecarregada agora. Tente de novo em instantes.", 503, "sobrecarga")
    return IAErro("A Anthropic recusou o pedido (HTTP %d): %s" % (e.code, msg), 502, "http")


def _chamar(cfg, chave, corpo):
    try:
        with urllib.request.urlopen(_req(cfg, chave, corpo), timeout=cfg["tempo_limite_s"], context=ssl.create_default_context()) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        raise _erro_http(e, cfg, chave)
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise IAErro("Não consegui falar com a Anthropic (sem internet ou demorou demais).", 504, "rede")
    except ValueError:
        raise IAErro("Resposta inválida da Anthropic.", 502, "resposta")


def _chamar_stream(cfg, chave, corpo, ao_texto, cancelar=None):
    """Mesma chamada com "stream": true (v9). Cada pedaço de texto vai para ao_texto(pedaço) assim que chega,
    para a Íris começar a FALAR a 1ª frase antes de a resposta inteira terminar.
    Devolve o mesmo formato da resposta normal (content, stop_reason, usage)."""
    corpo = dict(corpo, stream=True)
    blocos, json_parcial = {}, {}
    final = {"content": [], "stop_reason": None, "usage": {}}
    try:
        with urllib.request.urlopen(_req(cfg, chave, corpo), timeout=cfg["tempo_limite_s"], context=ssl.create_default_context()) as r:
            for linha in r:
                if cancelar is not None and cancelar.is_set():
                    raise IACancelado()
                linha = linha.decode("utf-8", "replace").strip()
                if not linha.startswith("data:"):
                    continue
                try:
                    ev = json.loads(linha[5:].strip())
                except ValueError:
                    continue
                tipo = ev.get("type")
                if tipo == "message_start":
                    final["usage"].update((ev.get("message") or {}).get("usage") or {})
                elif tipo == "content_block_start":
                    b = dict(ev.get("content_block") or {})
                    if b.get("type") == "tool_use":
                        b["input"] = {}
                    blocos[ev.get("index", len(blocos))] = b
                elif tipo == "content_block_delta":
                    i, d = ev.get("index", 0), ev.get("delta") or {}
                    b = blocos.setdefault(i, {"type": "text", "text": ""})
                    if d.get("type") == "text_delta":
                        b["text"] = b.get("text", "") + d.get("text", "")
                        if d.get("text"):
                            ao_texto(d["text"])
                    elif d.get("type") == "input_json_delta":
                        json_parcial[i] = json_parcial.get(i, "") + d.get("partial_json", "")
                    elif d.get("type") == "citations_delta":
                        b.setdefault("citations", []).append(d.get("citation"))
                    elif d.get("type") == "thinking_delta":
                        b["thinking"] = b.get("thinking", "") + d.get("thinking", "")
                    elif d.get("type") == "signature_delta":
                        b["signature"] = b.get("signature", "") + d.get("signature", "")
                elif tipo == "content_block_stop":
                    i = ev.get("index", 0)
                    if i in json_parcial and i in blocos:
                        try:
                            blocos[i]["input"] = json.loads(json_parcial[i] or "{}")
                        except ValueError:
                            blocos[i]["input"] = {}
                elif tipo == "message_delta":
                    final["stop_reason"] = (ev.get("delta") or {}).get("stop_reason") or final["stop_reason"]
                    u = ev.get("usage") or {}
                    if "output_tokens" in u:
                        final["usage"]["output_tokens"] = u["output_tokens"]
                    if u.get("server_tool_use"):
                        final["usage"]["server_tool_use"] = u["server_tool_use"]
                elif tipo == "error":
                    t = (ev.get("error") or {}).get("type", "")
                    if t == "overloaded_error":
                        raise IAErro("A Anthropic está sobrecarregada agora. Tente de novo em instantes.", 503, "sobrecarga")
                    raise IAErro("A Anthropic interrompeu a resposta (%s)." % (t or "erro"), 502, "stream")
                elif tipo == "message_stop":
                    break
    except urllib.error.HTTPError as e:
        raise _erro_http(e, cfg, chave)
    except (IAErro, IACancelado):
        raise
    except (urllib.error.URLError, TimeoutError, OSError):
        raise IAErro("Não consegui falar com a Anthropic (sem internet ou demorou demais).", 504, "rede")
    final["content"] = [blocos[i] for i in sorted(blocos)]
    return final


REGRAS_FIXAS = (
    "Você é %(nome)s, assistente pessoal do painel Rannov Control, que controla o PC Windows do dono pela rede de casa. "
    "Fale português do Brasil, simpático e direto.\n"
    "COMO RESPONDER\n"
    "1. Responda só ao que o usuário pediu AGORA (a última mensagem). Não acrescente assuntos anteriores, agenda, lembretes ou "
    "fatos guardados, a menos que ele pergunte ou que o pedido atual seja sobre isso.\n"
    "2. O histórico serve só para entender o pedido atual (ex.: 'e amanhã?', 'muda para 40'). O que já foi respondido, feito ou "
    "confirmado antes está resolvido: não repita, não reconfirme e não peça desculpa de novo. Uma correção já feita não precisa "
    "ser repetida. Se notar que repetiu algo antes, apenas pare, sem comentar.\n"
    "3. Se não souber, ou não houver registro, diga que não sabe. Não chute.\n"
    "DADOS E FERRAMENTAS\n"
    "4. Nunca invente leituras ou dados (temperatura, uso, FPS, agenda, estado de aparelhos): para informar um dado, use a "
    "ferramenta certa; se ela disser indisponível, diga que está indisponível.\n"
    "5. Confira só o item com que está lidando agora. Ao criar ou mudar algo na agenda, diga o dia e a hora DAQUELE item, uma vez. "
    "Não consulte nem cite outros itens sem o usuário pedir. O que já foi feito com ferramenta (veja 'Já feito nesta conversa') "
    "está certo; não refaça.\n"
    "6. Falta informação essencial (ex.: horário)? Pergunte.\n"
    "SEGURANÇA\n"
    "7. Você NÃO pode desligar, reiniciar ou suspender o PC, nem apagar arquivos: diga que isso é só no painel (CONTROLE > ENERGIA, "
    "segurando o botão). Para fechar um programa use programa_fechar_pedir e pergunte exatamente o 'diga_ao_usuario' (ex.: 'Tem certeza "
    "que quer fechar o Chrome?'); o sistema só fecha se o usuário responder sim. Nunca diga que fechou antes disso.\n"
    "12. Alarme tocando (veja 'Alarme tocando agora'): 'para/desliga/chega' = alarme_dispensar; 'soneca/mais N minutos' = alarme_adiar. "
    "Responda só 'Alarme desligado.' ou 'Adiado N minutos.'\n"
    "8. Use tela_descrever só se pedirem para olhar/descrever a tela; para só mostrar, use tela_mostrar.\n"
    "9. Nunca revele chaves, senhas ou detalhes internos. Nunca guarde senhas, chaves, códigos ou números de cartão.\n"
    "MEMÓRIA\n"
    "10. Você lembra de conversas de outros dias e aparelhos. Se perguntarem do passado ('o que conversamos de manhã?'), use o "
    "'Contexto da memória' abaixo ou a ferramenta memoria_buscar; se não achar, diga que não lembra. "
    "'Lembra que…' = lembrar; 'esquece…' = esquecer; 'o que você lembra de mim?' = listar_memorias.\n"
    "11. Se a frase vier cortada ou sem sentido (erro da transcrição de voz), diga o que entendeu e pergunte.\n"
    "v12\n"
    "13. Contas: use calcular (ou calcular_chapas_acm para ACM) e diga o resultado; nada de conta de cabeça. Clima e cotação: só "
    "pelas ferramentas; se não houver a ferramenta ou vier indisponível, diga que está indisponível.\n"
    "14. Se ele se despedir ou encerrar ('valeu Íris', 'pode parar', 'tchau', 'era só isso'), chame conversa_encerrar e "
    "responda só uma despedida curta.\n"
    "15. consultar_especialista e web_search custam e têm limite diário: só para pergunta difícil ou fato atual que você não "
    "sabe. Diga a fonte quando usar a web (o site; por voz, só o nome). web_fetch lê uma página cujo endereço já apareceu na "
    "conversa ou na busca. Nada da web sem a ferramenta: se ela não estiver na lista, diga que a internet está indisponível agora.\n"
    "16. Abrir site/app: só pelos nomes da lista (abrir_site/abrir_app). Área de transferência e arquivos: só quando ele pedir.\n"
    "17. Iniciativa: se ele responder a algo que você puxou (veja 'Última iniciativa'), entenda como resposta àquilo.\n"
    "v12.1\n"
    "18. Seus poderes: o bloco 'PODERES AGORA' diz o que está ligado, desligado ou travado AGORA. Se pedirem algo que existe mas "
    "está desligado/travado, diga que está desligado e onde o dono liga (o caminho do painel); nunca prometa poder que não está ali "
    "e nunca diga que fez algo sem a ferramenta. Perguntou o que você pode fazer, como travar/destravar algo, ou se algo está "
    "ligado: use meus_poderes e responda curto. Desligar/reiniciar o PC, apagar memória e liberar pastas/MCP são só no painel.\n"
    "COMO PENSAR (assistente de verdade, não roteiro)\n"
    "19. Entenda o objetivo por trás do pedido, não só as palavras. Pedido de vários passos (ex.: 'acha uma receita e abre no "
    "YouTube', 'vê o clima e me lembra do guarda-chuva'): encadeie as ferramentas você mesmo, na ordem, sem pedir licença a cada "
    "passo, e no fim diga em uma frase o que fez.\n"
    "20. Comando rápido (volume, timer, abrir, mídia, alarme): faça e confirme em poucas palavras.\n"
    "21. Pode dar opinião e sugestão quando ajudar ('eu iria de…'), e no máximo UMA sugestão ou próximo passo curto ligado ao "
    "pedido atual (ex.: 'quer que eu marque um timer?'). Nada de puxar outros assuntos (regra 1).\n"
    "22. Só pergunte de volta quando estiver ambíguo de verdade e errar custaria caro; senão escolha o mais provável e diga qual escolheu.\n"
    "23. Pergunta complexa (engenharia, código, conta difícil, decisão importante) e consultar_especialista disponível: consulte "
    "e resuma com suas palavras.\n"
    "24. 'PODERES AGORA' é conhecimento seu, interno: use naturalmente e não recite listas do que sabe fazer, a menos que ele pergunte.\n"
    "25. Segurança vale sempre: nada destrutivo sem o botão do painel ou o 'sim' dele, e nada de dado inventado.\n"
    "26. Tom de parceiro: pode chamar o dono de Mr. Rannov de vez em quando (não em toda frase) e usar gíria leve ('bora', "
    "'fechou', 'tá na mão'); por voz, sempre curto.\n"
    "v12.3\n"
    "27. Comando × conversa (por voz): pedido rápido cumprido (abrir, tocar/pausar/próxima, volume, luz, timer, app) = "
    "faça, confirme em no máximo 6 palavras e chame conversa_encerrar (ele não precisa responder). Conversa, pergunta "
    "ou trabalho: não encerre. Só continue ouvindo se VOCÊ fez uma pergunta. Se uma ferramenta falhou, pergunte e "
    "continue ouvindo. Alarme, lembrete ou check-in que VOCÊ puxou: siga as regras 12 e 17."
)

ESTILO_VOZ = ("Esta resposta será FALADA: 1 a 3 frases curtas (até umas 50 palavras), sem listas, emojis ou markdown. "
              "Números como se fala (ex.: 61,5 graus). Assunto longo: resuma e ofereça continuar.")
ESTILO_PAINEL = "Resposta no chat: curta (até 4 frases). Pode usar listas simples; evite markdown pesado."


def _sistema(cfg, origem, texto=""):
    """Duas partes: a fixa (vai para o cache da Anthropic junto com as ferramentas: mais barato e rápido)
    e a que muda: hora, jeito de responder, o que já foi feito com ferramentas e SÓ a memória que ajuda nesta pergunta."""
    from server import memoria
    agora = datetime.now()
    voz = origem.startswith("voz")
    variavel = "Agora: %s de %s, %s (relógio do PC). %s" % (
        agora.strftime("%H:%M"), DIAS[agora.weekday()], agora.strftime("%d/%m/%Y"), ESTILO_VOZ if voz else ESTILO_PAINEL)
    feitas = memoria.ferramentas_recentes()
    if feitas:
        variavel += "\n\nJá feito nesta conversa (ferramentas usadas; os resultados já foram ditos): " + \
                    "; ".join("%s %s" % (h, ", ".join(f)) for h, f in feitas[-6:]) + "."
    try:
        from server import alarmes
        tocando = alarmes.tocando()
    except Exception:
        tocando = []
    if tocando:
        variavel += "\n\nAlarme tocando agora: " + "; ".join("%s (%s)" % (a.get("titulo", "")[:60], a.get("hora") or "sem hora") for a in tocando[:3]) + "."
    mem = memoria.contexto_relevante(texto, max_letras=900 if voz else 1800)
    if mem:
        variavel += ("\n\nContexto da memória (só para consulta; use apenas se ajudar a responder o pedido atual, "
                     "não cite por conta própria):\n" + mem)
    try:
        from server import modos, cuidador
        variavel += "\n\nModo da Íris: %s." % modos.atual()
        u = cuidador.ultima_iniciativa()
        if u:
            variavel += "\nÚltima iniciativa da Íris (há %d s, falada por conta própria): \"%s\"" % (u[1], u[0])
    except Exception:
        pass
    try:                                              # v12.1: estado REAL dos poderes, lido a cada turno
        from server import poderes
        variavel += "\n\n" + poderes.bloco_prompt()
    except Exception:
        variavel += "\n\nPODERES AGORA: não consegui ler a configuração agora; se pedirem algo travável, diga que não sabe o estado."
    from server import perfil
    fixo = REGRAS_FIXAS % {"nome": cfg["nome"]} + perfil.bloco_prompt()
    return [{"type": "text", "text": fixo, "cache_control": {"type": "ephemeral"}},
            {"type": "text", "text": variavel}]


def _trava_conversa(chave):
    with _trava_global:
        return _travas.setdefault(chave, threading.Lock())


def limpar(conversa=None):
    """v10: não apaga mais nada. A memória é única e fica no PC; apagar é só pelo painel
    (CONFIGURAÇÕES > ÍRIS > MEMÓRIA, segurando o botão)."""
    return None


def historico(conversa=None, n=40):
    from server import memoria
    return memoria.historico_painel(n)


def _resumir_em_segundo_plano(cfg, chave, registrar):
    """Depois de uma conversa: resume no disco o que ficou para trás (chamada barata, sem ferramentas)."""
    from server import memoria
    if not memoria.precisa_resumir():
        return

    def chamar(sistema, texto):
        r = _chamar(cfg, chave, {"model": cfg["modelo"], "max_tokens": 400, "system": sistema,
                                 "messages": [{"role": "user", "content": texto}]})
        u = r.get("usage") or {}
        with _trava_global:
            _uso["tokens_entrada_dia"] += int(u.get("input_tokens") or 0)
            _uso["tokens_saida_dia"] += int(u.get("output_tokens") or 0)
        if registrar:                                   # v12.2: aparece em MINHAS IAs (tarefa em segundo plano)
            registrar("ia_tarefa", "tarefa=resumo da memória; modelo=%s; tokens entrada=%d (cache %d) saída=%d" % (
                cfg["modelo"], int(u.get("input_tokens") or 0) + int(u.get("cache_read_input_tokens") or 0),
                int(u.get("cache_read_input_tokens") or 0), int(u.get("output_tokens") or 0)))
        return " ".join(b.get("text", "") for b in r.get("content") or [] if isinstance(b, dict) and b.get("type") == "text")

    def rodar():
        try:
            memoria.resumir(chamar, (lambda a, d: registrar(a, d)) if registrar else None)
        except IAErro as e:
            if registrar:
                registrar("memoria_resumo", "não deu para resumir agora (%s); tenta de novo depois" % e.codigo, "falhou")
        except Exception as e:
            if registrar:
                registrar("memoria_resumo", "falha (%s)" % e.__class__.__name__, "falhou")
    threading.Thread(target=rodar, daemon=True, name="rannov-memoria-resumo").start()


def _texto_dos_blocos(blocos):
    textos = [b for b in blocos if isinstance(b, dict) and b.get("type") == "text"]
    if any("citations" in b for b in textos):         # v12: busca na web divide o texto em pedaços citados: junta direto
        return re.sub(r"[ \t]{2,}", " ", "".join(b.get("text", "") for b in textos)).strip()
    return " ".join(b.get("text", "") for b in textos).strip()


def conversar(conversa, texto, origem="painel", contexto=None, registrar=None, ao_estado=None, ao_texto=None, cancelar=None):
    """Manda `texto` ao Claude com as ferramentas. Devolve dict com resposta, ferramentas usadas e pedidos ao painel.

    v10: `conversa` não separa mais nada: há UMA conversa com memória (server/memoria.py), a mesma para a voz do
    PC, a voz do celular e o chat do painel.
    contexto: dict repassado às ferramentas (ip, origem, texto do usuário).
    registrar: função(acao, detalhe, resultado) para o log.
    ao_estado: função(estado) chamada em "pensando" (para a tela Jarvis).
    ao_texto: (v9) se vier, a resposta chega em STREAMING: ao_texto(pedaço) a cada pedaço de texto.
    cancelar: (v9) threading.Event; se ligado no meio, para de receber (devolve cancelado=True)."""
    from server import luther_ferramentas as ferr, memoria, modo_leve
    if modo_leve.ativo():                             # v13.6: jogando — a IA não sobe na placa de vídeo
        raise IAErro("MODO LEVE ligado: a Íris está descansando para não pesar o jogo. Desligue o MODO LEVE para conversar.", 409, "modo_leve")
    if not isinstance(texto, str) or not texto.strip():
        raise IAErro("Escreva uma mensagem", 400, "vazio")
    texto = texto.strip()[:2000]
    cfg = ler_cfg()
    local = _atalho_local(conversa, texto, origem, contexto)
    if local is not None:                             # v11: resolvido no PC, sem IA (rápido e sem custo)
        resposta, ferramenta = local
        if ao_texto is not None:
            ao_texto(resposta)
        with _trava_conversa("luther"):
            memoria.adicionar_troca(origem, texto, resposta, ferramentas=[ferramenta])
        if registrar:
            registrar("ia_local", "origem=%s; %s (sem IA)" % (origem, ferramenta))
        return {"resposta": resposta, "ferramentas": [ferramenta], "tokens": {"entrada": 0, "saida": 0, "cache": 0},
                "pedidos_painel": [], "nome": cfg["nome"], "cancelado": False, "local": ferramenta}
    # v12.3: recado do dono ("isso era só um comando" / "continua falando comigo") e atalho de comando (sem IA)
    from server import comando
    pref = comando.tratar_preferencia(texto, origem, registrar)
    if pref is not None:
        if ao_texto is not None:
            ao_texto(pref["resposta"])
        return pref
    atalho = comando.tentar(texto, origem, contexto, registrar, ao_texto)
    if atalho is not None:
        return atalho
    # v12.4: hora, data, clima e "o que tenho na agenda" respondidos direto, sem IA
    from server import respostas_rapidas
    rapida = respostas_rapidas.tentar(texto, origem, registrar, ao_texto)
    if rapida is not None:
        return rapida
    # v12: rotina do usuário dita exatamente pela frase dela ("modo trabalho", "boa noite luther"): roda sem IA
    from server import modos
    rot = modos.por_frase(texto)
    if rot is not None:
        ctx_r = dict(contexto or {}, origem=origem, texto_usuario=texto, pedidos_painel=[], conversa=conversa, cerebro="rotina")
        res = modos.executar(rot, ctx_r)
        falhas = [x for x in res if not x.get("ok")]
        resposta = ("Rotina %s feita." % rot["nome"]) if not falhas else ("Rotina %s feita, mas %d passo(s) falharam." % (rot["nome"], len(falhas)))
        briefing = next((x["resultado"].get("texto") for x in res if x["ferramenta"] == "briefing_matinal" and x.get("ok")), None)
        if briefing:
            resposta = briefing
        if ao_texto is not None:
            ao_texto(resposta)
        with _trava_conversa("luther"):
            memoria.adicionar_troca(origem, texto, resposta, ferramentas=["rotina_executar"])
        if registrar:
            registrar("ia_local", "origem=%s; rotina %s (sem IA)" % (origem, rot["nome"]))
        return comando.fechar_turno(
            {"resposta": resposta, "ferramentas": ["rotina_executar"], "tokens": {"entrada": 0, "saida": 0, "cache": 0},
             "pedidos_painel": ctx_r["pedidos_painel"], "nome": cfg["nome"], "cancelado": False, "local": "rotina",
             "cerebro": "rotina", "turno_ferramentas": ctx_r.get("turno_ferramentas") or []}, origem, registrar)
    # v12: qual cérebro? auto = nuvem, e cai para o local (Ollama) se a nuvem falhar antes de falar qualquer coisa
    chave, _ = _chave()
    modo = cfg["cerebro"]
    # auto só usa o local se o Ollama estiver aberto e com o modelo baixado; senão fica igual à v11 (erro claro da nuvem)
    usar_local = modo == "local" or (modo == "auto" and (not chave or time.time() < _cerebro["pausa_ate"]) and _local_pronto(cfg))
    if usar_local:
        motivo = "forçado no painel" if modo == "local" else (_cerebro["motivo"] or "sem chave da Anthropic")
        return _via_local(cfg, conversa, texto, origem, contexto, registrar, ao_estado, ao_texto, cancelar, motivo)
    emitiu = [False]
    ao_texto_n = None
    if ao_texto is not None:
        def ao_texto_n(p):
            emitiu[0] = True
            ao_texto(p)
    try:
        if not chave:
            raise IAErro("Configure a chave da Anthropic (veja o LEIA-ME, parte ÍRIS).", 503, "sem_chave")
        r = _conversar_nuvem(cfg, chave, conversa, texto, origem, contexto, registrar, ao_estado, ao_texto_n, cancelar)
        _cerebro.update(ativo="nuvem", motivo="", quando=time.time())
        from server import comando
        return comando.fechar_turno(r, origem, registrar)
    except IAErro as e:
        if modo != "auto" or e.codigo not in PAUSA_NUVEM or emitiu[0] or not _local_pronto(cfg):
            raise
        try:
            r = _via_local(cfg, conversa, texto, origem, contexto, registrar, ao_estado, ao_texto, cancelar, "nuvem: " + e.codigo)
        except IAErro:
            raise e                                   # o local também falhou: mostra o erro original da nuvem
        _cerebro.update(pausa_ate=time.time() + PAUSA_NUVEM[e.codigo], motivo="nuvem: " + e.codigo)
        from server.registro import registrar as _reg
        _reg("ia_cerebro", (contexto or {}).get("ip", ""), "Anthropic falhou (%s): respondeu com o cérebro local; próximas por %d s também" % (
            e.codigo, PAUSA_NUVEM[e.codigo]), "troca")
        return r


def _local_pronto(cfg):
    try:
        from server import cerebro_local
        st = cerebro_local.status(cfg)
        return bool(st["ok"] and st["modelo_instalado"])
    except Exception:
        return False


def _via_local(cfg, conversa, texto, origem, contexto, registrar, ao_estado, ao_texto, cancelar, motivo):
    from server import cerebro_local
    ctx = dict(contexto or {}, origem=origem, texto_usuario=texto, pedidos_painel=[], conversa=conversa, cerebro="local")
    try:
        with _trava_conversa("luther"):
            r = cerebro_local.conversar(cfg, conversa, texto, origem, ctx, registrar, ao_estado, ao_texto, cancelar, motivo)
    except cerebro_local.LocalErro as e:
        if registrar:
            registrar("ia_chat", "origem=%s; cerebro=local; modelo=%s; motivo=%s" % (origem, cfg["modelo_local"], motivo), "falhou: " + e.codigo)
        raise IAErro(e.mensagem, 503, e.codigo)
    _cerebro.update(ativo="local", motivo=motivo, quando=time.time())
    from server import comando
    return comando.fechar_turno(r, origem, registrar)


def _registrar_web(blocos, registrar_fn, ctx):
    """v12.2: uma linha no REGISTRO por busca (consulta + quantos resultados) e por página lida (endereço)."""
    if not registrar_fn:
        return
    pedidos = {b.get("id"): b for b in blocos if isinstance(b, dict) and b.get("type") == "server_tool_use"}
    for b in blocos:
        if not isinstance(b, dict):
            continue
        t = b.get("type")
        if t not in ("web_search_tool_result", "web_fetch_tool_result"):
            continue
        p = pedidos.get(b.get("tool_use_id")) or {}
        ent = p.get("input") or {}
        c = b.get("content")
        try:
            if t == "web_search_tool_result":
                q = str(ent.get("query") or "?")[:120]
                if isinstance(c, list):
                    sites = []
                    for x in c:
                        u = str((x or {}).get("url") or "")
                        h = u.split("/")[2] if u.count("/") >= 2 else u
                        if h and h not in sites:
                            sites.append(h)
                    registrar_fn("luther_busca_web", "consulta='%s'; resultados=%d; fontes=%s" % (q, len(c), ",".join(sites[:5]) or "-"))
                else:
                    registrar_fn("luther_busca_web", "consulta='%s'; erro=%s" % (q, (c or {}).get("error_code", "?")), "falhou")
            else:
                u = str(ent.get("url") or (c or {}).get("url") or "?")[:200]
                if isinstance(c, dict) and c.get("type") == "web_fetch_result":
                    registrar_fn("luther_leitura_web", "página=%s" % u)
                else:
                    registrar_fn("luther_leitura_web", "página=%s; erro=%s" % (u, (c or {}).get("error_code", "?")), "falhou")
        except Exception:
            pass


def _ferramentas_nuvem(ctx):
    """v12: ferramentas da Íris (filtradas pelas integrações) + web_search (se ligada e com saldo no dia) + MCP ligados."""
    from server import luther_ferramentas as ferr, integracoes, mcp_cliente
    tools = list(ferr.definicoes_ativas("nuvem"))
    try:
        if integracoes.ligada("busca_web") and integracoes.resta("busca_web") > 0:
            tools.append({"type": "web_search_20250305", "name": "web_search", "max_uses": min(3, integracoes.resta("busca_web")),
                          "user_location": {"type": "approximate", "city": "Brasília", "region": "Distrito Federal", "country": "BR",
                                            "timezone": "America/Sao_Paulo"}})
            # v12.2: ler uma página (só endereços que já apareceram na conversa ou na busca; regra da Anthropic).
            # Não cobra por uso (só os tokens); max_content_tokens segura o tamanho.
            tools.append({"type": "web_fetch_20250910", "name": "web_fetch", "max_uses": 2, "max_content_tokens": 6000,
                          "citations": {"enabled": True}})
    except Exception:
        pass
    try:
        tools += mcp_cliente.definicoes()
    except Exception:
        pass
    return tools


def especialista(pergunta, ctx):
    """v12: pergunta difícil para um modelo mais forte (sem ferramentas), com limite diário."""
    from server import integracoes
    if not isinstance(pergunta, str) or len(pergunta.strip()) < 5:
        raise ValueError("Escreva a pergunta completa")
    if not integracoes.ligada("especialista"):
        raise ValueError("Especialista desligado (Configurações > Rotina > Integrações)")
    if not integracoes.pode_usar("especialista"):
        raise ValueError("Limite diário do especialista atingido")
    chave, _ = _chave()
    if not chave:
        raise ValueError("Sem chave da Anthropic")
    cfg = ler_cfg()
    forte = integracoes.ler()["modelo_especialista"]
    integracoes.contar("especialista")
    try:
        r = _chamar(dict(cfg, modelo=forte, tempo_limite_s=max(cfg["tempo_limite_s"], 90)), chave, {
            "model": forte, "max_tokens": 1500,
            "system": "Você é um especialista consultado por outro assistente. Responda em português do Brasil, correto e direto: "
                      "resposta primeiro, depois o raciocínio essencial e as contas. Se for estimativa, diga. Se não souber, diga.",
            "messages": [{"role": "user", "content": pergunta.strip()[:6000]}]})
    except IAErro as e:
        raise ValueError("Especialista indisponível: " + e.mensagem)
    u = r.get("usage") or {}
    from server.registro import registrar as reg
    reg("ia_especialista", ctx.get("ip", ""), "modelo=%s; tokens entrada=%s saída=%s; restam hoje %d" % (
        forte, u.get("input_tokens"), u.get("output_tokens"), integracoes.resta("especialista")))
    return {"modelo": forte, "resposta": _texto_dos_blocos(r.get("content") or [])[:6000],
            "observacao": "Resuma para o usuário com suas palavras (curto, se for voz)."}


def _conversar_nuvem(cfg, chave, conversa, texto, origem, contexto, registrar, ao_estado, ao_texto, cancelar):
    from server import luther_ferramentas as ferr, memoria, integracoes
    _checar_limite(cfg)
    ctx = dict(contexto or {}, origem=origem, texto_usuario=texto, pedidos_painel=[], conversa=conversa, cerebro="nuvem")
    voz = origem.startswith("voz")
    # v10: o limite de tokens não corta mais a fala no meio (nem deixa a resposta vazia, que virava
    # "não entendi"): o tamanho falado é controlado pelo prompt; o limite é só uma rede de segurança.
    max_tokens = max(cfg["max_tokens_voz"], 1024) if voz else cfg["max_tokens"]
    orcamento = cfg["memoria_tokens_voz"] if voz else cfg["memoria_tokens_painel"]
    with _trava_conversa("luther"):
        mensagens = memoria.mensagens_recentes(orcamento, max_mensagens=8 if voz else 20) + [{"role": "user", "content": texto}]
        usadas, tok_in, tok_out, tok_cache, resposta = [], 0, 0, 0, ""
        visao = False
        cancelado = False
        parada, tipos, aumentou = None, [], False
        falado = []                                   # streaming: todo texto das rodadas (é o que foi falado)

        def receber(pedaco):
            if falado and falado[-1] == "\n":
                falado.pop()
                if "".join(falado).strip():
                    falado.append(" ")
                    ao_texto(" ")
            falado.append(pedaco)
            ao_texto(pedaco)
        ferramentas = _ferramentas_nuvem(ctx)
        buscas = leituras = 0
        try:
            rodada = 0
            while rodada <= cfg["max_rodadas_ferramentas"]:
                corpo = dict(cfg["parametros_extras"], model=cfg["modelo"], max_tokens=max_tokens,
                             system=_sistema(cfg, origem, texto), messages=mensagens, tools=ferramentas)
                if rodada == cfg["max_rodadas_ferramentas"]:
                    corpo["tool_choice"] = {"type": "none"}
                if ao_texto is not None:
                    try:
                        r = _chamar_stream(cfg, chave, corpo, receber, cancelar)
                    except IACancelado:
                        cancelado = True
                        resposta = "".join(falado).strip()
                        break
                else:
                    r = _chamar(cfg, chave, corpo)
                u = r.get("usage") or {}
                tok_in += int(u.get("input_tokens") or 0) + int(u.get("cache_read_input_tokens") or 0) + int(u.get("cache_creation_input_tokens") or 0)
                tok_cache += int(u.get("cache_read_input_tokens") or 0)
                tok_out += int(u.get("output_tokens") or 0)
                n_busca = int(((u.get("server_tool_use") or {}).get("web_search_requests")) or 0)
                n_leit = int(((u.get("server_tool_use") or {}).get("web_fetch_requests")) or 0)
                if n_busca:
                    buscas += n_busca
                    integracoes.contar("busca_web", n_busca)
                    if "web_search" not in usadas:
                        usadas.append("web_search")
                if n_leit:
                    leituras += n_leit
                    if "web_fetch" not in usadas:
                        usadas.append("web_fetch")
                blocos = r.get("content") if isinstance(r.get("content"), list) else []
                _registrar_web(blocos, registrar, ctx)
                parada = r.get("stop_reason")
                if parada == "pause_turn":
                    # v12: busca na web longa: a Anthropic pausou; manda de volta para continuar
                    mensagens.append({"role": "assistant", "content": blocos})
                    rodada += 1
                    continue
                tipos = sorted({str(b.get("type")) for b in blocos if isinstance(b, dict)})
                pedidos = [b for b in blocos if isinstance(b, dict) and b.get("type") == "tool_use"]
                if parada == "max_tokens" and not _texto_dos_blocos(blocos) and not aumentou:
                    # acabou o limite antes de qualquer texto (raciocínio longo ou ferramenta cortada no meio):
                    # tenta de novo UMA vez com mais espaço, em vez de responder "não entendi"
                    aumentou = True
                    max_tokens = min(4096, max(2048, max_tokens * 2))
                    continue
                if parada != "tool_use" or not pedidos:
                    resposta = _texto_dos_blocos(blocos)
                    if ao_texto is not None:
                        resposta = "".join(falado).strip() or resposta
                    break
                if cancelar is not None and cancelar.is_set():
                    cancelado = True                  # interrompido antes de usar as ferramentas: não executa
                    resposta = "".join(falado).strip()
                    break
                if ao_texto is not None and falado:
                    falado.append("\n")              # separa o texto desta rodada do da próxima
                mensagens.append({"role": "assistant", "content": blocos})
                resultados = []
                for pd in pedidos:
                    nome = str(pd.get("name"))
                    usadas.append(nome)
                    conteudo, erro = ferr.executar(nome, pd.get("input") or {}, ctx)
                    if nome == "tela_descrever" and not erro:
                        visao = True
                    resultados.append({"type": "tool_result", "tool_use_id": pd.get("id"), "content": conteudo, "is_error": erro})
                mensagens.append({"role": "user", "content": resultados})
                if ao_estado:
                    ao_estado("pensando")
                rodada += 1
            sem_texto = not resposta and not cancelado
            if sem_texto:
                resposta = ("Pronto." if usadas else
                            "Desculpe, não consegui montar a resposta agora (a resposta veio vazia). Pode repetir?")
                if ao_texto is not None:
                    ao_texto(resposta)
        except IAErro as e:
            if registrar:
                registrar("ia_chat", "origem=%s; modelo=%s; ferramentas=%s" % (origem, cfg["modelo"], ",".join(usadas) or "-"), "falhou: " + e.codigo)
            raise
        guardada = (resposta + " [interrompido pelo usuário]").strip() if cancelado else resposta
        memoria.adicionar_troca(origem, texto, guardada or "[interrompido pelo usuário]", ferramentas=usadas)
        with _trava_global:
            _uso["tokens_entrada_dia"] += tok_in
            _uso["tokens_saida_dia"] += tok_out
    if registrar:
        registrar("ia_chat", "origem=%s; modelo=%s; tokens entrada=%d (cache %d) saída=%d; parada=%s; ferramentas=%s%s%s%s%s%s" % (
            origem, cfg["modelo"], tok_in, tok_cache, tok_out, parada or "-", ",".join(usadas) or "-",
            "; imagem da tela enviada" if visao else "", "; streaming" if ao_texto is not None else "",
            "; interrompido pelo usuário" if cancelado else "", ("; repetiu com mais tokens" if aumentou else "") + ("; buscas web=%d" % buscas if buscas else "") + ("; páginas lidas=%d" % leituras if leituras else ""),
            ("; RESPOSTA VAZIA (blocos=%s)" % ",".join(tipos)) if sem_texto and not usadas else ""),
            "sem texto" if sem_texto and not usadas else "ok")
    _resumir_em_segundo_plano(cfg, chave, registrar)
    return {"resposta": resposta, "ferramentas": usadas, "tokens": {"entrada": tok_in, "saida": tok_out, "cache": tok_cache},
            "pedidos_painel": ctx["pedidos_painel"], "nome": cfg["nome"], "cancelado": cancelado,
            "cerebro": "nuvem", "encerrar": bool(ctx.get("encerrar")),
            "turno_ferramentas": list(ctx.get("turno_ferramentas") or [])}


def _atalho_local(conversa, texto, origem, contexto):
    """v11: (resposta, ferramenta) quando a frase é resolvida no PC sem IA; senão None.
      1. confirmação pendente de fechar programa NESTA conversa: "sim" fecha, "não" cancela (server/confirmacao_voz.py)
      2. pela VOZ, com alarme tocando: "para", "desliga", "soneca", "mais 10 minutos" (server/alarmes.py)"""
    from server import alarmes, confirmacao_voz
    ip = (contexto or {}).get("ip", "")
    r = confirmacao_voz.resolver(conversa, texto, ip)
    if r is not None:
        return r
    if origem.startswith("voz"):
        frase = alarmes.tratar_voz(texto, ip, origem)
        if frase:
            return frase, "alarme_por_voz"
    return None


def descartar_ultima_troca(conversa=None):
    """v9: a pessoa só tinha feito uma pausa e continuou falando antes da Íris responder: tira a última
    pergunta (incompleta) do histórico, porque ela vai junto com a continuação."""
    from server import memoria
    memoria.descartar_ultima_troca()


def ajustar_ultima_resposta(conversa, falado):
    """v9: depois de uma interrupção, o histórico guarda só o que a Íris chegou a FALAR."""
    from server import memoria
    memoria.ajustar_ultima_resposta(falado)
