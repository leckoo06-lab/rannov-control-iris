"""Ferramentas que a Íris (IA) pode usar — RANNOV CONTROL v7 (v10: + lembrar, esquecer, listar_memorias;
v11: + alarme_dispensar, alarme_adiar, programa_fechar_pedir).

Lista FECHADA: só o que está em DEFINICOES existe. Nada destrutivo direto: não há ferramenta para
desligar/reiniciar/suspender, apagar arquivos ou mudar a senha. v11: fechar um programa só com
CONFIRMAÇÃO do usuário — programa_fechar_pedir NÃO fecha nada, só guarda um pedido pendente de 20 s
(server/confirmacao_voz.py); quem fecha é o "sim" do usuário, lido no servidor sem IA.
Toda ação que muda algo é registrada no log com o prefixo "luther_".
Leituras do PC são sempre reais; o que não existe volta como "indisponível".
"""
import json
import re
import time
import unicodedata
from datetime import date, timedelta

from server import agenda, audio, atalhos, casa, em_execucao, eventos, programas, telemetria, tela, afterburner_fps, jogo_atual
from server import alarmes, confirmacao_voz
from server.plataforma import E_WINDOWS, SIMULAR
from server.registro import registrar


def _s(desc, **props):
    req = [k for k, v in props.items() if v.pop("_obrigatorio", False)]
    return {"type": "object", "properties": props, "required": req, "additionalProperties": False}


def _p(tipo, desc, obrigatorio=False, **extra):
    d = {"type": tipo, "description": desc}
    d.update(extra)
    if obrigatorio:
        d["_obrigatorio"] = True
    return d


DEFINICOES = [
    {"name": "agenda_listar", "description": "Lista eventos e tarefas da agenda entre duas datas (máx. 62 dias). Sem datas = hoje até 7 dias.",
     "input_schema": _s("", de=_p("string", "Data inicial AAAA-MM-DD"), ate=_p("string", "Data final AAAA-MM-DD"),
                        busca=_p("string", "Filtra pelo título (opcional)"))},
    {"name": "agenda_criar", "description": "Cria um evento (compromisso) ou tarefa na agenda do painel. Use lembrete_min para avisar antes (o painel e o PC apitam).",
     "input_schema": _s("", tipo=_p("string", "evento ou tarefa", enum=["evento", "tarefa"]),
                        titulo=_p("string", "Título curto", True), data=_p("string", "AAAA-MM-DD", True),
                        hora=_p("string", "HH:MM (24h); omita se não tiver hora"), notas=_p("string", "Observações"),
                        lembrete_min=_p("integer", "Minutos antes para tocar o alarme (0 = na hora). Exige hora.", minimum=0, maximum=10080),
                        repetir=_p("string", "nao, diario ou semanal", enum=["nao", "diario", "semanal"]))},
    {"name": "agenda_editar", "description": "Altera um item da agenda pelo id (obtenha o id com agenda_listar). Envie só os campos que mudam.",
     "input_schema": _s("", id=_p("string", "id do item", True), titulo=_p("string", ""), data=_p("string", "AAAA-MM-DD"),
                        hora=_p("string", "HH:MM"), notas=_p("string", ""), lembrete_min=_p("integer", "", minimum=0, maximum=10080),
                        repetir=_p("string", "", enum=["nao", "diario", "semanal"]))},
    {"name": "agenda_apagar", "description": "Apaga um evento ou tarefa da agenda pelo id. Só quando o usuário pedir para apagar/cancelar aquele item.",
     "input_schema": _s("", id=_p("string", "id do item", True))},
    {"name": "tarefa_concluir", "description": "Marca uma tarefa como feita (ou desfaz).",
     "input_schema": _s("", id=_p("string", "id da tarefa", True), feito=_p("boolean", "true = feita", True), dia=_p("string", "Dia AAAA-MM-DD (tarefas repetidas)"))},
    {"name": "pc_status", "description": "Leituras REAIS do PC agora: uso de CPU/GPU/RAM/VRAM, temperaturas, discos, FPS e jogo em primeiro plano. Campos indisponíveis vêm como null.",
     "input_schema": _s("")},
    {"name": "volume_definir", "description": "Muda o volume geral do PC (0 a 100).", "input_schema": _s("", volume=_p("integer", "0-100", True, minimum=0, maximum=100))},
    {"name": "volume_mudo", "description": "Silencia (true) ou reativa (false) o som do PC.", "input_schema": _s("", mudo=_p("boolean", "", True))},
    {"name": "midia", "description": "Tecla de mídia no PC: tocar/pausar, próxima, anterior, parar.",
     "input_schema": _s("", acao=_p("string", "", True, enum=["play_pause", "proxima", "anterior", "parar"]))},
    # v12.2: atalhos estilo Alexa
    {"name": "volume_ajustar", "description": "Aumenta ou abaixa o volume geral a partir do atual ('aumenta o volume' = +10, 'abaixa um pouco' = -10).",
     "input_schema": _s("", passo=_p("integer", "-50 a +50", True, minimum=-50, maximum=50))},
    {"name": "tocar_musica", "description": "Toca música no PC JÁ TOCANDO (não abre página de busca): YouTube abre direto o 1º vídeo; com o Spotify instalado (auto) usa o Spotify. "
                                            "pedido = música/artista/estilo; vazio ou aleatoria=true = algo aleatório. onde: auto (Spotify se instalado, senão YouTube), youtube ou spotify. "
                                            "link_spotify: só um link open.spotify.com que veio da busca na web (para tocar direto no Spotify). Pausar/próxima: use midia. "
                                            "O resultado diz se o som confirmou que está tocando: repasse isso com honestidade.",
     "input_schema": _s("", pedido=_p("string", "Ex.: Evidências Chitãozinho e Xororó; rock dos anos 80"), onde=_p("string", "", enum=["auto", "youtube", "spotify"]),
                        aleatoria=_p("boolean", "true = música aleatória"), link_spotify=_p("string", "https://open.spotify.com/track/..."))},
    {"name": "audio_saidas", "description": "Lista as saídas de som do PC (caixas, fone, home theater, monitor) e qual está em uso.", "input_schema": _s("")},
    {"name": "audio_trocar_saida", "description": "Troca a saída de som padrão do PC pelo nome (ou parte do nome/apelido).",
     "input_schema": _s("", nome=_p("string", "Ex.: home theater, fone, monitor", True))},
    {"name": "janelas_listar", "description": "Lista os programas com janela aberta no PC e qual está na frente.", "input_schema": _s("")},
    {"name": "janela_mostrar", "description": "Traz para a frente do monitor o programa aberto com esse nome (como o botão TELAS).",
     "input_schema": _s("", nome=_p("string", "Nome do programa ou jogo", True))},
    {"name": "jogos_listar", "description": "Lista jogos e atalhos que o painel sabe abrir.", "input_schema": _s("", busca=_p("string", "Filtro opcional"))},
    {"name": "jogo_abrir", "description": "Abre um jogo ou atalho pelo nome. Se já estiver aberto, só traz para a frente (nunca abre duas vezes).",
     "input_schema": _s("", nome=_p("string", "Nome do jogo/atalho", True))},
    {"name": "casa_dispositivos", "description": "Lista os aparelhos da casa inteligente (luzes, ar-condicionado, tomadas) com o estado lido agora. Se não estiver configurado, diz isso.",
     "input_schema": _s("")},
    {"name": "casa_comando", "description": "Comanda um aparelho da casa: ligar, desligar, brilho (1-100), cor (nome ou #RRGGBB), temperatura (°C), modo, velocidade.",
     "input_schema": _s("", aparelho=_p("string", "Nome do aparelho", True),
                        acao=_p("string", "", True, enum=list(casa.ACOES)), valor=_p(["string", "number"], "Valor (para brilho, cor, temperatura, modo, velocidade)"))},
    {"name": "tela_mostrar", "description": "Abre a visualização da tela do PC no celular (não descreve nada).",
     "input_schema": _s("", monitor=_p("string", "todos, 1 ou 2"))},
    {"name": "tela_descrever", "description": "Captura a tela do PC e envia a imagem para você descrever. SOMENTE quando o usuário pedir explicitamente para olhar/descrever/ler o que está na tela.",
     "input_schema": _s("", monitor=_p("string", "todos, 1 ou 2"))},
    {"name": "abrir_no_painel", "description": "Abre uma parte do painel no celular: agenda, telas (trocar janela) ou casa.",
     "input_schema": _s("", parte=_p("string", "", True, enum=["agenda", "telas", "casa"]))},
    # v10: memória de longo prazo (fatos). Fica só no PC, em dados/memoria/fatos.json.
    {"name": "lembrar", "description": "Guarda um fato para lembrar em todas as conversas futuras (quando o usuário pedir: 'lembra que…', 'guarda isso'). "
                                       "Escreva o fato curto e em 3ª pessoa (ex.: 'O usuário prefere a luz da sala azul à noite'). Nunca senhas, chaves ou cartões.",
     "input_schema": _s("", texto=_p("string", "O fato, curto (até 300 letras)", True))},
    {"name": "esquecer", "description": "Apaga um fato guardado, pelo id (veja listar_memorias) ou por um trecho do texto.",
     "input_schema": _s("", id=_p("integer", "id do fato"), trecho=_p("string", "parte do texto do fato"))},
    {"name": "listar_memorias", "description": "Lista os fatos guardados (com id) e quantos dias de conversa estão na memória.", "input_schema": _s("")},
    {"name": "memoria_buscar", "description": "Procura nas conversas antigas, no diário e nos fatos guardados (ex.: 'dentista', 'o que falamos de jogos'). Use só quando o usuário perguntar do passado.",
     "input_schema": _s("", consulta=_p("string", "Palavras do assunto", True))},
    {"name": "alarme_dispensar", "description": "Desliga o alarme/lembrete que está TOCANDO agora (como o botão DISPENSAR).", "input_schema": _s("")},
    {"name": "alarme_adiar", "description": "Soneca: adia o alarme que está tocando agora por N minutos (1-60; padrão 5).",
     "input_schema": _s("", minutos=_p("integer", "1-60", minimum=1, maximum=60))},
    {"name": "programa_fechar_pedir", "description": "Pede para fechar um programa aberto. NÃO fecha: o sistema guarda o pedido e você deve perguntar 'Tem certeza que quer fechar X?'. Só fecha se o usuário responder sim em até 20 s.",
     "input_schema": _s("", nome=_p("string", "Nome do programa ou jogo", True), forcar=_p("boolean", "true = forçar (encerrar na hora)"))},
    # ---------------- v12
    {"name": "clima_agora", "description": "Clima REAL agora e previsão de hoje/amanhã (Open-Meteo, cidade configurada). Se a integração estiver desligada ou sem internet, volta indisponível: diga isso, não chute.",
     "input_schema": _s("")},
    {"name": "cotacao", "description": "Cotação REAL de moedas em reais (dólar, euro, libra, bitcoin...).",
     "input_schema": _s("", moedas=_p("array", "Ex.: ['USD','EUR'] ou ['dolar']", items={"type": "string"}, maxItems=5))},
    {"name": "abrir_site", "description": "Abre no navegador do PC um site da LISTA PERMITIDA, pelo nome (ex.: youtube, gmail). Não aceita endereço livre. "
                                          "Opcional 'busca': abre a página de RESULTADOS da busca dentro do site (só youtube e google, ou os que o dono configurou), "
                                          "ex.: nome='youtube', busca='receita de bolo de cenoura'. Não escolhe um vídeo específico.",
     "input_schema": _s("", nome=_p("string", "Nome do site na lista", True),
                        busca=_p("string", "Texto para buscar dentro do site (opcional; só o texto, nunca endereço)", maxLength=150))},
    {"name": "abrir_app", "description": "Abre no PC um aplicativo da LISTA PERMITIDA, pelo nome (ex.: calculadora, bloco de notas).",
     "input_schema": _s("", nome=_p("string", "Nome do app na lista", True))},
    {"name": "area_transferencia_ler", "description": "Lê o TEXTO copiado no PC (Ctrl+C). SOMENTE quando o usuário pedir explicitamente (ex.: 'lê o que eu copiei').",
     "input_schema": _s("")},
    {"name": "arquivos_listar", "description": "Sem caminho: lista as pastas que o dono liberou. Com caminho: lista o conteúdo (só dentro das pastas liberadas).",
     "input_schema": _s("", caminho=_p("string", "Ex.: 'Íris' ou 'Íris\\orcamentos'"))},
    {"name": "arquivo_ler", "description": "Lê um arquivo de texto ou .docx de uma pasta liberada (só leitura).",
     "input_schema": _s("", caminho=_p("string", "Caminho dentro da pasta liberada", True))},
    {"name": "arquivo_procurar", "description": "Procura arquivos pelo nome nas pastas liberadas.",
     "input_schema": _s("", nome=_p("string", "Parte do nome do arquivo", True))},
    {"name": "arquivo_salvar", "description": "Cria um arquivo .txt/.md NOVO numa pasta liberada para escrita (nunca sobrescreve). Só se o usuário pedir.",
     "input_schema": _s("", pasta=_p("string", "Nome da pasta liberada", True), nome=_p("string", "Nome do arquivo", True), texto=_p("string", "Conteúdo", True))},
    {"name": "nota_criar", "description": "Guarda uma nota de voz ('anota aí: ...'). Texto curto e fiel ao que ele disse. Nunca senhas.",
     "input_schema": _s("", texto=_p("string", "A nota", True))},
    {"name": "notas_listar", "description": "Lista as notas (mais recentes primeiro), com busca opcional.",
     "input_schema": _s("", busca=_p("string", "Palavra para filtrar"))},
    {"name": "nota_apagar", "description": "Apaga uma nota pelo id ou por um trecho (só quando ele pedir).",
     "input_schema": _s("", id=_p("string", "id da nota"), trecho=_p("string", "trecho do texto"))},
    {"name": "calcular", "description": "Faz uma conta EXATA (use sempre em vez de calcular de cabeça): + - * / ^ ( ) %, raiz, '15% de 200'.",
     "input_schema": _s("", expressao=_p("string", "Ex.: (3,5*2)+10%", True))},
    {"name": "calcular_chapas_acm", "description": "Quantas chapas de ACM uma fachada retangular precisa, com a conta passo a passo.",
     "input_schema": _s("", largura_m=_p("number", "metros", True), altura_m=_p("number", "metros", True),
                        chapa=_p("string", "mm, padrão 1220x5000"), dobra_cm=_p("number", "aba por borda"), perda_pct=_p("number", "padrão 10"),
                        quantidade=_p("integer", "fachadas iguais"), preco_chapa=_p("number", "R$ (opcional)"))},
    {"name": "timer_criar", "description": "Cria um timer regressivo (toca no PC e no painel).",
     "input_schema": _s("", minutos=_p("number", ""), segundos=_p("integer", "somados aos minutos"), rotulo=_p("string", "ex.: arroz"))},
    {"name": "timer_cancelar", "description": "Cancela um timer pelo id ou nome (se só houver um, cancela ele).",
     "input_schema": _s("", id=_p("string", "id"), rotulo=_p("string", "nome do timer"))},
    {"name": "despertador_criar", "description": "Cria um despertador/lembrete que se repete (ex.: acordar 6:30 de seg a sex; remédio todo dia 8h e 20h).",
     "input_schema": _s("", rotulo=_p("string", "Nome", True), horas=_p("array", "Horários HH:MM", True, items={"type": "string"}, maxItems=6),
                        dias=_p("string", "todos, uteis, fim de semana ou lista 'seg,qua,sex'"), tipo=_p("string", "alarme (toca sempre) ou lembrete (não toca no modo dormir)", enum=["alarme", "lembrete"]))},
    {"name": "despertadores_listar", "description": "Lista despertadores, lembretes fixos (lixo, louça, água) e timers ativos.", "input_schema": _s("")},
    {"name": "despertador_ligar", "description": "Liga ou desliga um despertador/lembrete fixo pelo id ou nome.",
     "input_schema": _s("", id=_p("string", "id ou nome", True), ligado=_p("boolean", "", True))},
    {"name": "despertador_apagar", "description": "Apaga um despertador pelo id ou nome (só quando ele pedir).",
     "input_schema": _s("", id=_p("string", "id ou nome", True))},
    {"name": "briefing_matinal", "description": "Monta o resumo do dia (data, clima, agenda, lembretes) com dados reais. Fale o 'texto' devolvido.", "input_schema": _s("")},
    {"name": "modo_definir", "description": "Muda o modo da Íris: normal, trabalho (foco) ou dormir (sem check-ins; lembretes não tocam; despertadores tocam).",
     "input_schema": _s("", modo=_p("string", "", True, enum=["normal", "trabalho", "dormir"]))},
    {"name": "rotina_executar", "description": "Executa uma rotina do usuário pelo nome (ex.: 'Boa noite').",
     "input_schema": _s("", nome=_p("string", "Nome da rotina", True))},
    {"name": "conversa_encerrar", "description": "Encerra a conversa por voz (para de ouvir sem 'Ei, Íris'). Use quando ele se despedir, disser que acabou, OU depois de cumprir um pedido rápido (abrir, tocar/pausar, volume, luz, timer) e confirmar em no máximo 6 palavras, sem fazer pergunta.",
     "input_schema": _s("")},
    {"name": "meus_poderes", "description": "Explica o que você (Íris) pode fazer AGORA, o que está ligado/desligado/travado e como o dono liga ou "
                                            "desliga cada coisa no painel. Use quando perguntarem o que você sabe fazer, se algo está ligado, ou como travar/destravar.",
     "input_schema": _s("", tema=_p("string", "Assunto opcional (ex.: 'clima', 'pastas', 'energia', 'busca na web')"))},
    # v12.4: utilidades estilo Alexa (server/utilidades.py)
    {"name": "timers_status", "description": "Quanto falta nos timers rodando (todos ou o de um nome, ex.: arroz).",
     "input_schema": _s("", rotulo=_p("string", "Nome do timer (opcional)"))},
    {"name": "lembrete_em", "description": "Lembra de algo daqui a X minutos (ex.: 'me lembra em 30 minutos de tirar o bolo').",
     "input_schema": _s("", minutos=_p("integer", "Daqui a quantos minutos", True, minimum=1, maximum=1440), texto=_p("string", "Do que lembrar", True))},
    {"name": "audio_app", "description": "Volume ou mudo de UM programa (chrome, brave, spotify, discord...), sem mexer no volume geral.",
     "input_schema": _s("", app=_p("string", "Nome do programa", True), volume=_p("integer", "0-100", minimum=0, maximum=100),
                        mudo=_p("boolean", "true silencia, false tira o mudo"))},
    {"name": "janela_tela", "description": "Move um programa aberto para a tela (monitor) 1 ou 2.",
     "input_schema": _s("", app=_p("string", "Nome do programa", True), tela=_p("integer", "1 ou 2", True, minimum=1, maximum=4))},
    {"name": "janela_estado", "description": "Maximiza, minimiza ou restaura a janela de um programa.",
     "input_schema": _s("", app=_p("string", "Nome do programa", True), acao=_p("string", "", True, enum=["maximizar", "minimizar", "restaurar"]))},
    {"name": "telas_modo", "description": "Modo das telas igual ao Windows+P: só a principal, estender, duplicar ou só a segunda.",
     "input_schema": _s("", modo=_p("string", "", True, enum=["so_principal", "estender", "duplicar", "so_segunda"]))},
    # v12.4: professora de inglês
    {"name": "ingles_anotar_palavra", "description": "Modo inglês: guarda uma palavra/expressão em inglês que ele não sabia ou errou, para revisar depois.",
     "input_schema": _s("", palavra=_p("string", "A palavra ou expressão em inglês", True), significado=_p("string", "Tradução curta em português"),
                        exemplo=_p("string", "Uma frase de exemplo em inglês"))},
    {"name": "ingles_modo", "description": "Liga ou desliga o modo professora de inglês (quando ele pedir para treinar inglês ou voltar ao português).",
     "input_schema": _s("", ligar=_p("boolean", "true liga, false desliga", True),
                        nivel=_p("string", "Nível do aluno", enum=["iniciante", "basico", "intermediario"]))},
    {"name": "consultar_especialista", "description": "Pergunta difícil (conta complexa, engenharia, código, decisão importante)? Consulta um modelo mais forte e devolve a resposta para você resumir. Tem limite diário: use só quando valer a pena.",
     "input_schema": _s("", pergunta=_p("string", "A pergunta completa, com o contexto necessário", True))},
]
NOMES = {d["name"] for d in DEFINICOES}
PEDIU_CLIP = re.compile(r"(transfer[eê]ncia|clipboard|copiei|copiad[oa]|copiou|ctrl ?\+? ?c|o que (eu )?colei|colei)", re.I)
PEDIU_TELA = re.compile(r"\b(tela|telas|monitor|monitores|screen|print|olh\w*|v[eê]\b|ver\b|vendo|descrev\w*|l[eê]\b|ler\b|mostr\w*|aparec\w*)", re.I)


def _norm(t):
    return "".join(c for c in unicodedata.normalize("NFD", str(t or "").lower()) if unicodedata.category(c) != "Mn").strip()


def _melhor(itens, nome, chave=lambda x: x["nome"]):
    alvo = _norm(nome)
    if not alvo:
        return None, []
    exatos = [i for i in itens if _norm(chave(i)) == alvo]
    if exatos:
        return exatos[0], []
    parc = [i for i in itens if alvo in _norm(chave(i)) or _norm(chave(i)) in alvo]
    if len(parc) == 1:
        return parc[0], []
    palavras = alvo.split()
    parc2 = [i for i in itens if all(p in _norm(chave(i)) for p in palavras)]
    if len(parc2) == 1:
        return parc2[0], []
    return None, (parc or parc2)[:6]


def _log(ctx, acao, detalhe, resultado="ok"):
    registrar("luther_" + acao, ctx.get("ip", ""), ("[%s] " % ctx.get("origem", "")) + detalhe, resultado)


# ---------------------------------------------------------------- executores
def _agenda_listar(a, ctx):
    hoje = date.today()
    de = a.get("de") or hoje.isoformat()
    ate = a.get("ate") or (date.fromisoformat(de) + timedelta(days=7)).isoformat()
    oc = agenda.ocorrencias(de, ate)
    if a.get("busca"):
        b = _norm(a["busca"])
        oc = [o for o in oc if b in _norm(o["titulo"])]
    return {"de": de, "ate": ate, "itens": [{k: o[k] for k in ("id", "tipo", "titulo", "dia", "hora", "lembrete_min", "repetir", "feito", "notas")} for o in oc[:60]]}


def _agenda_criar(a, ctx):
    item = agenda.criar(a)
    _log(ctx, "agenda_criar", "%s %s %s" % (item["tipo"], item["data"], item["hora"] or "sem hora"))
    eventos.pedir_painel("abrir_agenda", dia=item["data"], silencioso=True)
    return {"ok": True, "item": agenda.publico(item)}


def _agenda_editar(a, ctx):
    iid = a.pop("id", None)
    item = agenda.editar(iid, a)
    _log(ctx, "agenda_editar", "id=%s" % iid)
    return {"ok": True, "item": agenda.publico(item)}


def _agenda_apagar(a, ctx):
    agenda.apagar(a.get("id"))
    _log(ctx, "agenda_apagar", "id=%s" % a.get("id"))
    return {"ok": True}


def _tarefa(a, ctx):
    item = agenda.marcar_feito(a.get("id"), a.get("feito"), a.get("dia"))
    _log(ctx, "tarefa", "id=%s feito=%s" % (a.get("id"), a.get("feito")))
    return {"ok": True, "item": agenda.publico(item)}


def _pc_status(a, ctx):
    import psutil
    from server.afterburner import ler_temperatura_cpu
    gpu = telemetria.ler_gpu()
    cpu = telemetria.ler_cpu()
    mem = psutil.virtual_memory()
    try:
        tc = ler_temperatura_cpu()
    except Exception:
        tc = None
    fps = afterburner_fps.ler_fps()
    jogo = None
    try:
        if jogo_atual.suportado():
            j = (jogo_atual.detectar() or {}).get("jogo")      # v12: corrigido (o nome fica em "jogo")
            jogo = j.get("nome") if isinstance(j, dict) else None
    except Exception:
        jogo = None
    discos = []
    for p in psutil.disk_partitions(all=False):
        try:
            u = psutil.disk_usage(p.mountpoint)
            discos.append({"unidade": p.mountpoint, "livre_gb": round(u.free / 1024 ** 3, 1), "usado_pct": u.percent})
        except OSError:
            continue
    disp = isinstance(gpu, dict) and gpu.get("disponivel")
    return {
        "cpu_uso_pct": cpu.get("cpu"), "cpu_temperatura_c": tc, "ram_uso_pct": mem.percent,
        "ram_usada_gb": round(mem.used / 1024 ** 3, 1), "ram_total_gb": round(mem.total / 1024 ** 3, 1),
        "gpu_nome": gpu.get("nome") if disp else None, "gpu_uso_pct": gpu.get("utilizacao") if disp else None,
        "gpu_temperatura_c": gpu.get("temperatura") if disp else None,
        "vram_usada_mb": gpu.get("memoria_usada") if disp else None, "vram_total_mb": gpu.get("memoria_total") if disp else None,
        "fps": fps.get("fps") if isinstance(fps, dict) else None, "jogo_em_primeiro_plano": jogo, "discos": discos[:6],
        "observacao": "null = indisponível (sensor não lido); nunca estime.",
    }


def _volume(a, ctx):
    v = a.get("volume")
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not 0 <= v <= 100:
        raise ValueError("volume de 0 a 100")
    audio.definir_volume(int(v))
    _log(ctx, "volume", "%d%%" % int(v))
    return {"ok": True, "volume": int(v)}


def _mudo(a, ctx):
    if not isinstance(a.get("mudo"), bool):
        raise ValueError("mudo deve ser true/false")
    audio.definir_mudo(a["mudo"])
    _log(ctx, "mudo", str(a["mudo"]))
    return {"ok": True, "mudo": a["mudo"]}


def _midia(a, ctx):
    if a.get("acao") not in audio.TECLAS_MIDIA:
        raise ValueError("ação de mídia inválida")
    audio.tecla_midia(a["acao"])
    _log(ctx, "midia", a["acao"])
    return {"ok": True}


def _saidas(a, ctx):
    s = audio.saidas()
    if not s.get("disponivel"):
        return {"disponivel": False, "motivo": s.get("motivo")}
    return {"disponivel": True, "saidas": [{"nome": x.get("apelido") or x["nome"], "nome_windows": x["nome"], "estado": x.get("estado"),
                                            "em_uso": x.get("padrao")} for x in s["saidas"]]}


def _trocar_saida(a, ctx):
    s = audio.saidas(forcar=True)
    if not s.get("disponivel"):
        raise ValueError(s.get("motivo") or "Áudio indisponível")
    ativas = [x for x in s["saidas"] if x.get("estado") == "ativo"]
    alvo, quase = _melhor(ativas, a.get("nome"), lambda x: (x.get("apelido") or "") + " " + x["nome"])
    if alvo is None:
        alvo, quase = _melhor(ativas, a.get("nome"), lambda x: x["nome"])
    if alvo is None:
        raise ValueError("Não achei essa saída ativa. Opções: %s" % "; ".join((x.get("apelido") or x["nome"]) for x in (quase or ativas)))
    nome, via = audio.definir_saida(alvo["id"])
    _log(ctx, "saida_audio", "%s (via %s)" % (nome, via))
    return {"ok": True, "saida": alvo.get("apelido") or nome}


def _janelas(a, ctx):
    if not programas.suportado():
        return {"disponivel": False, "motivo": "Só no Windows"}
    return {"disponivel": True, "janelas": [{"nome": i["nome"], "na_frente": i["frente"], "titulo": (i.get("titulos") or [""])[0]} for i in programas.abertos()]}


def _mostrar(a, ctx):
    if not programas.suportado():
        raise ValueError("Trocar de janela só funciona no Windows")
    itens = programas.abertos()
    alvo, quase = _melhor(itens, a.get("nome"), lambda i: i["nome"] + " " + " ".join(i.get("titulos") or []))
    if alvo is None:
        raise ValueError("Não achei esse programa aberto. Abertos: %s" % ", ".join(i["nome"] for i in (quase or itens)[:10]))
    r = programas.focar(alvo["pid"], alvo["criado"], alvo.get("hwnd"))
    _log(ctx, "mostrar_janela", alvo["nome"], "ok" if r.get("ok") else "bloqueado")
    if not r.get("ok"):
        return {"ok": False, "motivo": "O Windows não deixou trocar agora (jogo em tela cheia ou admin)."}
    return {"ok": True, "nome": r.get("nome") or alvo["nome"]}


def _catalogo():
    p = atalhos.publico()
    itens = [{"id": j["id"], "nome": j["nome"], "tipo": "jogo"} for j in p["steam"]["jogos"]]
    itens += [{"id": j["id"], "nome": j["nome"], "tipo": "jogo"} for j in p["jogos"]["detectados"]]
    itens += [{"id": j["id"], "nome": j["nome"], "tipo": "jogo"} for j in p["jogos"]["manuais"]]
    itens += [{"id": j["id"], "nome": re.sub(r"<[^>]*>", "", j["nome"]), "tipo": "atalho"} for j in p["atalhos"]]
    itens += [{"id": j["id"], "nome": j["nome"], "tipo": "atalho"} for j in p["steam"]["especiais"]]
    return itens


def _jogos(a, ctx):
    itens = _catalogo()
    if a.get("busca"):
        b = _norm(a["busca"])
        itens = [i for i in itens if b in _norm(i["nome"])]
    rodando = set(em_execucao.mapa_rodando().keys()) if (E_WINDOWS or SIMULAR) else set()
    return {"itens": [dict(i, aberto=i["id"] in rodando) for i in itens[:80]]}


def _abrir(a, ctx):
    if not (E_WINDOWS or SIMULAR):
        raise ValueError("Abrir programas só funciona no Windows")
    alvo, quase = _melhor(_catalogo(), a.get("nome"))
    if alvo is None:
        raise ValueError("Não achei esse jogo/atalho. Parecidos: %s" % (", ".join(i["nome"] for i in quase) or "nenhum"))
    aid = alvo["id"]
    ja = em_execucao.verificar(aid)
    if ja and "pids" in ja:
        try:
            r = programas.focar_pids(ja["pids"])
        except Exception:
            r = {"ok": False}
        _log(ctx, "abrir", "%s já aberto; trazer para frente" % aid, "ok" if r.get("ok") else "bloqueado")
        return {"ok": True, "ja_aberto": True, "trazido_para_frente": bool(r.get("ok")), "nome": alvo["nome"]}
    if ja and "abrindo" in ja:
        return {"ok": True, "ja_aberto": True, "abrindo_ha_segundos": ja["abrindo"], "nome": alvo["nome"]}
    nome = atalhos.abrir(aid)
    em_execucao.marcar_aberto(aid)
    _log(ctx, "abrir", "%s (%s)" % (aid, nome))
    return {"ok": True, "aberto": nome}


def _casa_lista(a, ctx):
    e = casa.estado(forcar=True)
    if not e["configurada"]:
        return {"configurada": False, "motivo": e["motivo"]}
    return {"configurada": True, "aparelhos": [{"nome": d["nome"], "tipo": d["tipo"], "online": d["online"], "estado": d["estado"],
                                                 "aceita": d["recursos"], "modos": d.get("modos"), "motivo": d.get("motivo")} for d in e["dispositivos"]]}


def _casa_cmd(a, ctx):
    try:
        r = casa.comando(a.get("aparelho"), a.get("acao"), _numero_ou_texto(a.get("valor")))
    except casa.CasaErro as e:
        _log(ctx, "casa", "%s %s" % (str(a.get("aparelho"))[:40], a.get("acao")), "falhou: " + e.mensagem[:80])
        raise ValueError(e.mensagem)
    _log(ctx, "casa", "%s %s" % (r["nome"], a.get("acao")))
    return r


def _numero_ou_texto(v):
    if isinstance(v, str):
        try:
            return float(v) if "." in v else int(v)
        except ValueError:
            return v
    return v


def _monitor(v):
    v = str(v or "todos").strip().lower()
    return "todos" if v in ("", "todos", "all", "0") else v


def _tela_mostrar(a, ctx):
    m = _monitor(a.get("monitor"))
    ctx["pedidos_painel"].append({"tipo": "abrir_tela", "monitor": m})
    if ctx.get("origem", "").startswith("voz-pc"):
        eventos.pedir_painel("abrir_tela", monitor=m)
    _log(ctx, "tela_mostrar", "monitor=%s" % m)
    return {"ok": True, "mensagem": "Visualização da tela aberta no celular."}


def _tela_descrever(a, ctx):
    if not PEDIU_TELA.search(ctx.get("texto_usuario", "")):
        raise ValueError("O usuário não pediu para olhar a tela; não capture.")
    m = _monitor(a.get("monitor"))
    dados, mime, info = tela.capturar(m, 1568, "jpeg")
    import base64
    _log(ctx, "tela_descrever", "monitor=%s; imagem %dx%d enviada à Anthropic" % (m, info["largura"], info["altura"]))
    return [{"type": "image", "source": {"type": "base64", "media_type": mime, "data": base64.b64encode(dados).decode()}},
            {"type": "text", "text": "Captura do monitor %s (%dx%d)%s." % (m, info["largura"], info["altura"], " — imagem simulada de teste" if info["simulado"] else "")}]


def _abrir_painel(a, ctx):
    parte = a.get("parte")
    tipo = {"agenda": "abrir_agenda", "telas": "abrir_telas", "casa": "abrir_casa"}.get(parte)
    if not tipo:
        raise ValueError("parte inválida")
    ctx["pedidos_painel"].append({"tipo": tipo})
    if ctx.get("origem", "").startswith("voz-pc"):
        eventos.pedir_painel(tipo)
    return {"ok": True}


def _lembrar(e, ctx):
    from server import memoria
    f = memoria.lembrar(e.get("texto"))
    if not f.get("ja_existia"):
        registrar("luther_lembrar", ctx.get("ip", ""), "fato %d guardado (origem %s)" % (f["id"], ctx.get("origem", "")))
    return {"ok": True, "id": f["id"], "texto": f["texto"], "ja_existia": bool(f.get("ja_existia"))}


def _esquecer(e, ctx):
    from server import memoria
    if e.get("id") is None and not e.get("trecho"):
        raise ValueError("diga o id ou um trecho do fato")
    if e.get("id") is not None:
        try:
            e = dict(e, id=int(e.get("id")))
        except (TypeError, ValueError):
            raise ValueError("id inválido")
    sai = memoria.esquecer(id_=e.get("id"), texto=e.get("trecho")) if e.get("id") is not None else memoria.esquecer(texto=e.get("trecho"))
    if not sai:
        return {"ok": False, "apagados": 0, "aviso": "nenhum fato encontrado"}
    registrar("luther_esquecer", ctx.get("ip", ""), "fatos apagados: %s" % ",".join(str(f["id"]) for f in sai))
    return {"ok": True, "apagados": len(sai), "fatos": [f["texto"] for f in sai]}


def _memoria_buscar(e, ctx):
    from server import memoria
    achados = memoria.buscar(str(e.get("consulta") or "")[:200])
    return {"achados": achados} if achados else {"achados": [], "aviso": "nada encontrado na memória"}


def _listar_memorias(e, ctx):
    from server import memoria
    st = memoria.estado()
    return {"fatos": [{"id": f["id"], "texto": f["texto"], "desde": f["criado"]} for f in st["fatos"]],
            "dias_de_conversa": st["n_dias"], "mensagens_guardadas": st["n_mensagens"]}


def _alarme_dispensar(a, ctx):
    if not alarmes.tocando():
        raise ValueError("Nenhum alarme está tocando agora")
    n = alarmes.responder_todos("dispensar", 5, ctx.get("ip", ""), "Íris " + ctx.get("origem", ""))
    return {"ok": n > 0, "dispensados": n}


def _alarme_adiar(a, ctx):
    minutos = a.get("minutos") or 5
    if isinstance(minutos, bool) or not isinstance(minutos, int) or not 1 <= minutos <= 60:
        raise ValueError("Soneca de 1 a 60 minutos")
    if not alarmes.tocando():
        raise ValueError("Nenhum alarme está tocando agora")
    n = alarmes.responder_todos("soneca", minutos, ctx.get("ip", ""), "Íris " + ctx.get("origem", ""))
    return {"ok": n > 0, "adiados": n, "minutos": minutos}


def _programa_fechar_pedir(a, ctx):
    from server.configuracao import ler_painel
    if not programas.suportado():
        raise ValueError("Fechar programas só funciona no Windows")
    if not ler_painel()["fechar_programas_habilitado"]:
        raise ValueError("Fechar programas está desativado em Configurações > Painel")
    itens = programas.abertos()
    alvo, quase = _melhor(itens, a.get("nome"), lambda i: i["nome"] + " " + " ".join(i.get("titulos") or []))
    if alvo is None:
        raise ValueError("Não achei esse programa aberto. Abertos: %s" % ", ".join(i["nome"] for i in (quase or itens)[:10]))
    if alvo.get("protegido"):
        raise ValueError("Esse é protegido e não pode ser fechado: %s" % alvo["protegido"])
    programas.alvo(alvo["pid"], alvo["criado"])          # confere de novo (PID reaproveitado, protegido)
    acao = "forcar" if a.get("forcar") is True else "fechar"
    confirmacao_voz.pedir(ctx.get("conversa") or "?", acao, alvo["pid"], alvo["criado"], alvo["nome"],
                          ctx.get("origem", ""), ctx.get("ip", ""))
    return {"precisa_confirmar": True, "programa": alvo["nome"], "acao": acao, "validade_s": confirmacao_voz.VALIDADE_S,
            "diga_ao_usuario": "Tem certeza que quer %s o %s?" % ("forçar o fechamento do" if acao == "forcar" else "fechar", alvo["nome"])}


# ---------------------------------------------------------------- v12
def _clima(a, ctx):
    from server import clima
    try:
        return clima.previsao()
    except clima.Indisponivel as e:
        return {"disponivel": False, "motivo": e.motivo, "observacao": "Diga que o clima está indisponível. Não estime."}


def _cotacao(a, ctx):
    from server import clima
    moedas = a.get("moedas") or ["USD", "EUR"]
    if not isinstance(moedas, list):
        moedas = [str(moedas)]
    try:
        return clima.cotacao(moedas)
    except clima.Indisponivel as e:
        return {"disponivel": False, "motivo": e.motivo, "observacao": "Diga que a cotação está indisponível. Não estime."}


def _volume_ajustar(a, ctx):
    p = a.get("passo")
    if isinstance(p, bool) or not isinstance(p, (int, float)) or not -50 <= p <= 50 or not p:
        raise ValueError("passo de -50 a +50")
    e = audio.estado()
    if not e.get("disponivel") or e.get("volume") is None:
        raise ValueError(e.get("motivo") or "volume indisponível")
    atual = int(round(float(e["volume"])))
    novo = max(0, min(100, atual + int(p)))
    audio.definir_volume(novo)
    _log(ctx, "volume", "%d -> %d" % (atual, novo))
    return {"ok": True, "antes": atual, "agora": novo}


def _tocar_musica(a, ctx):
    from server import musica
    r = musica.tocar(a.get("pedido") or "", a.get("onde") or "auto", a.get("link_spotify"), a.get("aleatoria") is True)
    _log(ctx, "musica", "%s (%s): '%s'; tocando=%s" % (r["onde"], r["como"], r["pedido"][:60], {True: "sim", False: "não", None: "não confirmado"}[r["tocando"]]))
    return r


def _abrir_site(a, ctx):
    from server import pc_extras
    return pc_extras.abrir_site(a.get("nome"), ctx.get("ip", ""), ctx.get("origem", ""), busca=a.get("busca"))


def _abrir_app(a, ctx):
    from server import pc_extras
    return pc_extras.abrir_app(a.get("nome"), ctx.get("ip", ""), ctx.get("origem", ""))


def _clip(a, ctx):
    from server import pc_extras
    if not PEDIU_CLIP.search(ctx.get("texto_usuario", "")):
        raise ValueError("O usuário não pediu para ler a área de transferência; não leia.")
    r = pc_extras.ler_area_transferencia()
    registrar("luther_area_transferencia", ctx.get("ip", ""), "[%s] %d letras lidas%s" % (
        ctx.get("origem", ""), r.get("letras", 0), " (enviadas à Anthropic)" if ctx.get("cerebro") != "local" else " (cérebro local)"))
    return r


def _arq_listar(a, ctx):
    from server import arquivos
    return arquivos.listar(a.get("caminho"))


def _arq_ler(a, ctx):
    from server import arquivos
    r = arquivos.ler(a.get("caminho"))
    registrar("luther_arquivo_lido", ctx.get("ip", ""), "[%s] %s (%d letras)" % (ctx.get("origem", ""), r["arquivo"][-120:], r["letras"]))
    return r


def _arq_procurar(a, ctx):
    from server import arquivos
    return arquivos.procurar(a.get("nome"))


def _arq_salvar(a, ctx):
    from server import arquivos
    r = arquivos.salvar_texto(a.get("pasta"), a.get("nome"), a.get("texto"))
    registrar("luther_arquivo_criado", ctx.get("ip", ""), "[%s] %s (%d letras)" % (ctx.get("origem", ""), r["arquivo"][-120:], r["letras"]))
    return r


def _nota_criar(a, ctx):
    from server import notas
    n = notas.criar(a.get("texto"), ctx.get("origem", ""))
    _log(ctx, "nota_criada", "nota %s (%d letras)" % (n["id"], len(n["texto"])))
    return {"ok": True, "id": n["id"], "texto": n["texto"]}


def _notas_listar(a, ctx):
    from server import notas
    import time as _t
    return {"notas": [{"id": n["id"], "texto": n["texto"], "quando": _t.strftime("%d/%m %H:%M", _t.localtime(n["quando"]))}
                      for n in notas.listar(a.get("busca"), 15)]}


def _nota_apagar(a, ctx):
    from server import notas
    n = notas.apagar(a.get("id"), a.get("trecho"))
    _log(ctx, "nota_apagada", "nota %s" % n["id"])
    return {"ok": True, "apagada": n["texto"][:120]}


def _calcular(a, ctx):
    from server import calculadora
    return calculadora.calcular(a.get("expressao"))


def _acm(a, ctx):
    from server import calculadora
    return calculadora.chapas_acm(a.get("largura_m"), a.get("altura_m"), a.get("chapa") or "1220x5000", a.get("dobra_cm") or 0,
                                  10 if a.get("perda_pct") is None else a.get("perda_pct"), a.get("quantidade") or 1, a.get("preco_chapa"))


def _timer_criar(a, ctx):
    from server import despertador
    seg = 0.0
    for k, mult in (("minutos", 60), ("segundos", 1)):
        v = a.get(k)
        if v is not None:
            if isinstance(v, bool) or not isinstance(v, (int, float)):
                raise ValueError("%s inválido" % k)
            seg += float(v) * mult
    t = despertador.timer_criar(int(round(seg)), a.get("rotulo") or "Timer")
    _log(ctx, "timer_criado", "%s: %d s" % (t["rotulo"], t["resta_s"]))
    return {"ok": True, "id": t["id"], "rotulo": t["rotulo"], "toca_em_s": t["resta_s"]}


def _timer_cancelar(a, ctx):
    from server import despertador
    t = despertador.timer_cancelar(a.get("id"), a.get("rotulo"))
    _log(ctx, "timer_cancelado", t["rotulo"])
    return {"ok": True, "cancelado": t["rotulo"]}


def _desp_alvo(a):
    from server import despertador
    alvo = despertador.achar(a.get("id") or "")
    if alvo is None:
        raise ValueError("Não achei esse despertador. Existentes: %s" % ", ".join("%s (%s)" % (i["rotulo"], i["id"]) for i in despertador.listar()[:12]))
    return alvo


def _desp_criar(a, ctx):
    from server import despertador
    d = despertador.criar(a.get("rotulo"), a.get("horas"), a.get("dias") or "todos", a.get("tipo") or "alarme")
    _log(ctx, "despertador_criado", "%s %s (%s)" % (d["rotulo"], ",".join(d["horas"]), d["dias_texto"]))
    return {"ok": True, "despertador": d}


def _desp_listar(a, ctx):
    from server import despertador
    return {"despertadores": despertador.listar(), "timers": despertador.timers()}


def _desp_ligar(a, ctx):
    from server import despertador
    if not isinstance(a.get("ligado"), bool):
        raise ValueError("ligado: true/false")
    alvo = _desp_alvo(a)
    d = despertador.editar(alvo["id"], ligado=a["ligado"])
    _log(ctx, "despertador_" + ("ligado" if a["ligado"] else "desligado"), d["rotulo"])
    return {"ok": True, "despertador": d}


def _desp_apagar(a, ctx):
    from server import despertador
    alvo = _desp_alvo(a)
    despertador.apagar(alvo["id"])
    _log(ctx, "despertador_apagado", alvo["rotulo"])
    return {"ok": True, "apagado": alvo["rotulo"]}


def _briefing(a, ctx):
    from server import cuidador
    b = cuidador.montar_briefing()
    _log(ctx, "briefing", "pedido pelo usuário")
    return {"texto": b["texto"], "observacao": "Fale o texto como está (pode encurtar), sem inventar nada."}


def _modo(a, ctx):
    from server import modos
    return modos.definir(a.get("modo"), "Íris " + ctx.get("origem", ""), ctx.get("ip", ""))


def _rotina(a, ctx):
    from server import modos
    r = modos.achar(a.get("nome"))
    if r is None:
        raise ValueError("Rotina não encontrada. Existentes: %s" % ", ".join(x["nome"] for x in modos.rotinas()))
    res = modos.executar(r, ctx)
    return {"rotina": r["nome"], "passos": res}


def _encerrar(a, ctx):
    ctx["encerrar"] = True
    return {"ok": True, "observacao": "A escuta vai parar depois desta resposta. Despeça-se em poucas palavras."}


def _util(funcao):
    def run(a, ctx):
        from server import utilidades
        r = getattr(utilidades, funcao)(**a)
        _log(ctx, funcao, str(a)[:80])
        return r
    return run


def _lembrete_em(a, ctx):
    from server import utilidades
    return utilidades.lembrete_em(int(a.get("minutos") or 0) * 60, a.get("texto") or "")


def _timers_status(a, ctx):
    from server import utilidades
    return utilidades.timers_status(a.get("rotulo"))


def _ingles_anotar(a, ctx):
    from server import ingles
    r = ingles.anotar_palavra(a.get("palavra"), a.get("significado") or "", a.get("exemplo") or "")
    _log(ctx, "ingles_palavra", str(a.get("palavra"))[:40])
    return r


def _ingles_modo(a, ctx):
    from server import ingles
    if a.get("nivel"):
        ingles.definir_nivel(a["nivel"])
    e = ingles.definir(bool(a.get("ligar")))
    _log(ctx, "ingles_modo", "ligado" if e["ligado"] else "desligado")
    return {"ok": True, "ligado": e["ligado"], "nivel": e["nivel"]}


def _meus_poderes(a, ctx):
    from server import poderes
    return poderes.meus_poderes(a.get("tema"), "local" if ctx.get("cerebro") == "local" else "nuvem")


def _especialista(a, ctx):
    from server import ia
    return ia.especialista(a.get("pergunta"), ctx)


# v11: ferramentas que MUDAM algo; quando dão certo o núcleo 3D faz a onda de confirmação
ACOES = {"agenda_criar", "agenda_editar", "agenda_apagar", "tarefa_concluir", "volume_definir", "volume_mudo", "midia",
         "audio_trocar_saida", "janela_mostrar", "jogo_abrir", "casa_comando", "lembrar", "esquecer", "abrir_no_painel",
         # v12
         "abrir_site", "abrir_app", "arquivo_salvar", "nota_criar", "nota_apagar", "timer_criar", "timer_cancelar",
         "despertador_criar", "despertador_ligar", "despertador_apagar", "modo_definir", "rotina_executar"}


EXECUTORES = {
    "agenda_listar": _agenda_listar, "agenda_criar": _agenda_criar, "agenda_editar": _agenda_editar, "agenda_apagar": _agenda_apagar,
    "tarefa_concluir": _tarefa, "pc_status": _pc_status, "volume_definir": _volume, "volume_mudo": _mudo, "midia": _midia,
    "volume_ajustar": _volume_ajustar, "tocar_musica": _tocar_musica,
    "audio_saidas": _saidas, "audio_trocar_saida": _trocar_saida, "janelas_listar": _janelas, "janela_mostrar": _mostrar,
    "jogos_listar": _jogos, "jogo_abrir": _abrir, "casa_dispositivos": _casa_lista, "casa_comando": _casa_cmd,
    "tela_mostrar": _tela_mostrar, "tela_descrever": _tela_descrever, "abrir_no_painel": _abrir_painel,
    "lembrar": _lembrar, "esquecer": _esquecer, "listar_memorias": _listar_memorias, "memoria_buscar": _memoria_buscar,
    "alarme_dispensar": _alarme_dispensar, "alarme_adiar": _alarme_adiar, "programa_fechar_pedir": _programa_fechar_pedir,
    # v12
    "clima_agora": _clima, "cotacao": _cotacao, "abrir_site": _abrir_site, "abrir_app": _abrir_app,
    "area_transferencia_ler": _clip, "arquivos_listar": _arq_listar, "arquivo_ler": _arq_ler, "arquivo_procurar": _arq_procurar,
    "arquivo_salvar": _arq_salvar, "nota_criar": _nota_criar, "notas_listar": _notas_listar, "nota_apagar": _nota_apagar,
    "calcular": _calcular, "calcular_chapas_acm": _acm, "timer_criar": _timer_criar,
    "timer_cancelar": _timer_cancelar, "despertador_criar": _desp_criar, "despertadores_listar": _desp_listar,
    "despertador_ligar": _desp_ligar, "despertador_apagar": _desp_apagar, "briefing_matinal": _briefing, "modo_definir": _modo,
    "rotina_executar": _rotina, "conversa_encerrar": _encerrar, "consultar_especialista": _especialista,
    "meus_poderes": _meus_poderes,
    "timers_status": _timers_status, "lembrete_em": _lembrete_em, "audio_app": _util("app_volume"),
    "janela_tela": _util("janela_tela"), "janela_estado": _util("janela_estado"), "telas_modo": _util("telas_modo"),
    "ingles_anotar_palavra": _ingles_anotar, "ingles_modo": _ingles_modo,
}
assert set(EXECUTORES) == NOMES

# v12: ferramentas que o cérebro LOCAL (Ollama) pode usar — só coisas locais e seguras (sem tela,
# sem arquivos, sem fechar programa, sem especialista). Lista menor = o modelo de 7B erra menos.
# v12.4: clima e cotação entram (APIs grátis e só leitura; continuam dependendo da integração ligada).
LOCAL_SEGURAS = ["pc_status", "volume_definir", "volume_mudo", "midia", "volume_ajustar", "tocar_musica", "audio_trocar_saida", "janela_mostrar", "jogo_abrir",
                 "agenda_listar", "agenda_criar", "agenda_editar", "clima_agora", "cotacao", "alarme_dispensar", "alarme_adiar", "timer_criar", "timer_cancelar",
                 "despertador_criar", "despertadores_listar", "nota_criar", "notas_listar", "calcular", "calcular_chapas_acm",
                 "abrir_site", "abrir_app", "modo_definir", "rotina_executar", "briefing_matinal", "conversa_encerrar", "lembrar",
                 "casa_comando", "meus_poderes", "ingles_anotar_palavra", "ingles_modo",
                 "timers_status", "lembrete_em", "audio_app", "janela_tela", "janela_estado", "telas_modo"]
assert set(LOCAL_SEGURAS) <= NOMES
# precisam de integração/permissão ligada para aparecer para a IA
_DEPENDE = {"clima_agora": "clima", "cotacao": "cotacao", "consultar_especialista": "especialista"}
_ARQUIVOS = {"arquivos_listar", "arquivo_ler", "arquivo_procurar", "arquivo_salvar"}


def definicoes_ativas(cerebro="nuvem"):
    """Ferramentas visíveis agora: sem as de integrações desligadas e sem as de arquivo se nenhuma pasta foi liberada.
    cerebro="local": só LOCAL_SEGURAS."""
    from server import integracoes, arquivos
    try:
        apis = integracoes.ler()["apis"]
    except Exception:
        apis = {}
    try:
        pastas = arquivos.pastas()
    except Exception:
        pastas = []
    escrita = any(p["escrita"] for p in pastas)
    saida = []
    for d in DEFINICOES:
        n = d["name"]
        if cerebro == "local" and n not in LOCAL_SEGURAS:
            continue
        if n in _DEPENDE and not apis.get(_DEPENDE[n]):
            continue
        if n in _ARQUIVOS and (not pastas or (n == "arquivo_salvar" and not escrita)):
            continue
        saida.append(d)
    return saida


def _anotar(ctx, nome, erro):
    """v12.3: guarda o resultado de cada ferramenta do turno (a rede de segurança usa isto)."""
    if isinstance(ctx, dict):
        ctx.setdefault("turno_ferramentas", []).append({"nome": nome, "erro": bool(erro)})


def executar(nome, entrada, ctx):
    """Devolve (conteúdo para tool_result, é_erro). Conteúdo = texto JSON ou lista de blocos (imagem)."""
    from server import mcp_cliente, clima, despertador

    def _sai(conteudo, erro):
        _anotar(ctx, nome, erro)
        return conteudo, erro
    if mcp_cliente.e_ferramenta_mcp(nome) and ctx.get("cerebro") != "local":
        try:
            r = mcp_cliente.chamar(nome, entrada if isinstance(entrada, dict) else {}, ctx.get("ip", ""))
            return _sai(json.dumps(r, ensure_ascii=False)[:12000], bool(r.get("erro")))
        except mcp_cliente.McpErro as e:
            return _sai(json.dumps({"erro": e.mensagem[:300]}, ensure_ascii=False), True)
    if ctx.get("cerebro") == "local" and nome not in LOCAL_SEGURAS:
        return _sai(json.dumps({"erro": "ferramenta indisponível no cérebro local"}), True)
    if nome not in EXECUTORES:
        return _sai(json.dumps({"erro": "ferramenta inexistente"}), True)
    if not isinstance(entrada, dict):
        return _sai(json.dumps({"erro": "entrada inválida"}), True)
    try:
        r = EXECUTORES[nome](dict(entrada), ctx)
        if nome in ACOES or nome.startswith("alarme_"):
            eventos.sucesso()
        if isinstance(r, list):
            return _sai(r, False)
        return _sai(json.dumps(r, ensure_ascii=False, default=str)[:12000], False)
    except KeyError:
        return _sai(json.dumps({"erro": "item não encontrado"}, ensure_ascii=False), True)
    except (agenda.AgendaErro, ValueError) as e:
        return _sai(json.dumps({"erro": str(e)[:300]}, ensure_ascii=False), True)
    except clima.Indisponivel as e:
        return _sai(json.dumps({"erro": "indisponível: " + e.motivo[:200]}, ensure_ascii=False), True)
    except (audio.AudioIndisponivel, programas.ErroProg, atalhos.AtalhoInvalido, tela.TelaErro, casa.CasaErro) as e:
        return _sai(json.dumps({"erro": getattr(e, "mensagem", str(e))[:300]}, ensure_ascii=False), True)
    except Exception as e:
        return _sai(json.dumps({"erro": "falha interna (%s)" % e.__class__.__name__}), True)
