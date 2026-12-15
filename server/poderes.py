"""O que a Íris pode fazer AGORA — RANNOV CONTROL v12.1 ("consciência total" dos próprios poderes).

  * CATALOGO: o que cada grupo de ferramentas faz, de que trava depende e como o dono liga/desliga (caminho no painel
    ou arquivo no PC). É fixo (vai no prompt em cache).
  * estado_atual(): lido NA HORA da configuração real (integrações, limites e uso do dia, MCP, pastas, modo, cuidador,
    escuta, voz do dono, cérebro, energia, fechar programas, sites/apps). Nada é inventado: se não der para ler,
    o valor vem "desconhecido". Sem segredos: nunca vai chave, senha, comando/ambiente/endereço de MCP.
  * bloco_prompt(): resumo curto ("PODERES AGORA") que entra a cada turno no prompt (parte variável).
  * A ferramenta meus_poderes devolve o detalhe (catálogo + estado) para ele explicar e orientar.
"""
import time

from server.plataforma import VERSAO

DESCONHECIDO = "desconhecido"

# caminhos REAIS no painel v12 (CONFIGURAÇÕES = aba de engrenagem)
P_INTEG = "CONFIGURAÇÕES > ROTINA > INTEGRAÇÕES"
P_PASTAS = "CONFIGURAÇÕES > ROTINA > PASTAS QUE A ÍRIS PODE LER (botão NAVEGAR para escolher; segurar o botão para liberar)"
P_SITES = "CONFIGURAÇÕES > ROTINA > SITES E PROGRAMAS (programas só em config\\abrir.json no PC)"
P_CEREBRO = "CONFIGURAÇÕES > ROTINA > CÉREBRO DA ÍRIS"
P_CUIDADOR = "CONFIGURAÇÕES > ROTINA > CUIDADOR 24H"
P_MODO = "CONFIGURAÇÕES > ROTINA > MODO E ROTINAS (ou por voz: 'modo trabalho')"
P_DESP = "CONFIGURAÇÕES > ROTINA > DESPERTADORES E LEMBRETES"
P_ESCUTA = "CONFIGURAÇÕES > ÍRIS > \"EI, ÍRIS\" NO PC (segurar para ligar)"
P_ATIV = "CONFIGURAÇÕES > ÍRIS > ATIVAÇÃO E VOZ DO DONO"
P_MEM = "CONFIGURAÇÕES > ÍRIS > MEMÓRIA (apagar: segurar o botão)"
P_ENERGIA_LIB = "CONFIGURAÇÕES > PAINEL > ENERGIA (segurar para ativar)"
P_ENERGIA = "CONTROLE > ENERGIA (segurar o botão)"
P_FECHAR = "CONFIGURAÇÕES > PAINEL > FECHAR PROGRAMAS"

CATALOGO = [
    {"grupo": "Agenda, tarefas e lembretes", "ferramentas": ["agenda_listar", "agenda_criar", "agenda_editar", "agenda_apagar", "tarefa_concluir"],
     "trava": None, "obs": "apagar compromisso só o que ele pedir"},
    {"grupo": "Despertadores, timers e lembretes fixos", "ferramentas": ["despertador_criar", "despertadores_listar", "despertador_ligar",
     "despertador_apagar", "timer_criar", "timer_cancelar", "alarme_dispensar", "alarme_adiar"], "trava": None, "como": P_DESP},
    {"grupo": "Notas", "ferramentas": ["nota_criar", "notas_listar", "nota_apagar"], "trava": None},
    {"grupo": "Números do PC (CPU, GPU, memória, disco, temperatura só se houver leitura real)", "ferramentas": ["pc_status"], "trava": None},
    {"grupo": "Som e mídia", "ferramentas": ["volume_definir", "volume_ajustar", "volume_mudo", "midia", "audio_saidas", "audio_trocar_saida"], "trava": None},
    {"grupo": "Música (toca direto: 1º vídeo do YouTube ou Spotify, se instalado)", "ferramentas": ["tocar_musica"], "trava": "spotify",
     "obs": "confere pelo som se começou; pausar/próxima pela tecla de mídia"},
    {"grupo": "Janelas, jogos e programas", "ferramentas": ["janelas_listar", "janela_mostrar", "jogos_listar", "jogo_abrir"], "trava": None},
    {"grupo": "Fechar programa", "ferramentas": ["programa_fechar_pedir"], "trava": "fechar_programas",
     "como": P_FECHAR, "obs": "só fecha depois do 'sim' dele; processos do Windows e o próprio Rannov nunca"},
    {"grupo": "Abrir site/app da lista (e busca no YouTube/Google)", "ferramentas": ["abrir_site", "abrir_app"], "trava": "lista", "como": P_SITES},
    {"grupo": "Tela do PC", "ferramentas": ["tela_mostrar", "tela_descrever", "abrir_no_painel"], "trava": None,
     "obs": "descrever a tela só na nuvem e só quando ele pedir"},
    {"grupo": "Casa inteligente", "ferramentas": ["casa_dispositivos", "casa_comando"], "trava": "casa", "como": "CONFIGURAÇÕES > CASA (procurar na rede, adicionar, testar)"},
    {"grupo": "Memória", "ferramentas": ["lembrar", "esquecer", "listar_memorias", "memoria_buscar"], "trava": None, "como": P_MEM},
    {"grupo": "Clima", "ferramentas": ["clima_agora"], "trava": "api:clima", "como": P_INTEG},
    {"grupo": "Cotação de moedas", "ferramentas": ["cotacao"], "trava": "api:cotacao", "como": P_INTEG},
    {"grupo": "Internet: busca na web e leitura de páginas (só cérebro nuvem; diga a fonte)", "ferramentas": ["web_search", "web_fetch"], "trava": "api:busca_web", "como": P_INTEG},
    {"grupo": "Especialista (modelo mais forte, limite por dia)", "ferramentas": ["consultar_especialista"], "trava": "api:especialista", "como": P_INTEG},
    {"grupo": "Área de transferência (só quando ele pedir)", "ferramentas": ["area_transferencia_ler"], "trava": None},
    {"grupo": "Arquivos (só nas pastas liberadas)", "ferramentas": ["arquivos_listar", "arquivo_ler", "arquivo_procurar", "arquivo_salvar"],
     "trava": "pastas", "como": P_PASTAS},
    {"grupo": "Contas e chapas de ACM", "ferramentas": ["calcular", "calcular_chapas_acm"], "trava": None},
    {"grupo": "Modos e rotinas", "ferramentas": ["modo_definir", "rotina_executar", "briefing_matinal"], "trava": None, "como": P_MODO},
    {"grupo": "Servidores MCP (ferramentas extras)", "ferramentas": [], "trava": "mcp",
     "como": "cadastrar em config\\integracoes.json no PC; ligar em " + P_INTEG + " segurando o botão"},
    {"grupo": "Encerrar a conversa e explicar os próprios poderes", "ferramentas": ["conversa_encerrar", "meus_poderes"], "trava": None},
]

SO_NO_PAINEL = [
    "Desligar, reiniciar ou suspender o PC: NÃO por voz/chat; só em " + P_ENERGIA + ", e só se estiver ativado em " + P_ENERGIA_LIB + ".",
    "Apagar toda a memória: só em " + P_MEM + ".",
    "Apagar arquivos: nunca (nem com pasta liberada; no máximo criar .txt/.md se a pasta permitir escrita).",
    "Liberar pastas e ligar servidores MCP: só no painel, segurando o botão.",
    "Fechar programa: só depois do 'sim' dele (programa_fechar_pedir).",
    "Ligar/desligar o microfone do PC (\"Ei, Íris\"): " + P_ESCUTA + ".",
]


def _tente(f, padrao=DESCONHECIDO):
    try:
        return f()
    except Exception:
        return padrao


def _integracoes():
    from server import integracoes
    cfg = integracoes.ler()
    uso = integracoes.uso_hoje()
    saida = {}
    for api in integracoes.APIS:
        item = {"ligada": bool(cfg["apis"].get(api))}
        if api in ("busca_web", "especialista"):
            lim = int(cfg["limites"].get(api + "_por_dia", 0))
            item.update(limite_dia=lim, usado_hoje=int(uso.get(api, 0)), resta_hoje=max(0, lim - int(uso.get(api, 0))))
        saida[api] = item
    mcp = [{"nome": m["nome"], "ligado": bool(m.get("ligado")), "tipo": m.get("tipo")} for m in cfg.get("mcp") or []]
    return saida, mcp


def _cerebro():
    from server import ia, cerebro_local
    cfg = ia.ler_cfg()
    st = dict(cerebro_local._status)                      # só o que já foi lido (cache), sem chamar a rede agora
    if st.get("quando"):
        local = "pronto" if st.get("ok") and cerebro_local._tem_modelo(st.get("modelos") or [], cfg["modelo_local"]) else \
                ("Ollama aberto, sem o modelo" if st.get("ok") else "Ollama fechado")
    else:
        local = "não verificado ainda"
    tem_chave = bool(ia._chave()[0])
    return {"modo": cfg["cerebro"], "em_uso_ultimo": ia._cerebro.get("ativo") or DESCONHECIDO, "motivo": ia._cerebro.get("motivo") or "",
            "chave_nuvem_configurada": tem_chave, "local": local, "modelo_local": cfg["modelo_local"]}


def _cuidador():
    from server import cuidador
    from datetime import datetime
    c = cuidador.ler_cfg()
    return {"ligado": bool(c.get("ligado")), "falar_no_pc": bool(c.get("falar_no_pc")),
            "silencio": "%s–%s" % (c.get("silencio_inicio"), c.get("silencio_fim")),
            "em_silencio_agora": bool(cuidador.em_silencio(c, datetime.now())), "frequencia": c.get("frequencia")}


def _voz():
    from server import voz
    c = voz.ler_cfg()
    return {"escuta_pc_ligada": bool(c["escuta_pc"]), "sensibilidade": c["sensibilidade_ativacao"], "modo_conversa": bool(c["modo_conversa"]),
            "interromper_falando": bool(c["interromper_falando"]), "falar_respostas_pc": bool(c["falar_respostas_pc"]),
            "trava_de_midia": bool(c.get("checar_midia_ativacao", True)),
            "encerrar_apos_comando": bool(c.get("encerrar_apos_comando", True))}


def _voz_dono():
    from server import locutor
    return {"cadastrada": locutor.inscrito(), "so_a_voz_do_dono": locutor.ligado(), "rigor": locutor.limiar()}


def _painel():
    from server.configuracao import ler_painel
    p = ler_painel()
    return {"energia_ativada": bool(p.get("energia_habilitada")), "fechar_programas": bool(p.get("fechar_programas_habilitado", True))}


def _abrir():
    from server import pc_extras
    l = pc_extras.lista()
    return {"sites": sorted(l["sites"]), "apps": sorted(l["apps"]), "busca_em": sorted(l.get("buscas") or {})}


def _pastas():
    from server import arquivos
    return [{"pasta": p["caminho"], "escrita": p["escrita"]} for p in arquivos.pastas()]


def _spotify():
    from server import musica
    return bool(musica.spotify_instalado()["instalado"])


def _casa():
    from server import casa
    return bool(casa.ler_cfg().get("habilitada"))


def estado_atual():
    integ, mcp = _tente(_integracoes, (DESCONHECIDO, DESCONHECIDO))
    from server import modos
    return {
        "versao": VERSAO, "lido_em": time.strftime("%Y-%m-%d %H:%M:%S"),
        "integracoes": integ, "mcp": mcp,
        "pastas": _tente(_pastas), "abrir": _tente(_abrir),
        "modo": _tente(modos.atual), "rotinas": _tente(lambda: [r["nome"] for r in modos.rotinas()]),
        "cuidador": _tente(_cuidador), "voz": _tente(_voz), "voz_do_dono": _tente(_voz_dono),
        "cerebro": _tente(_cerebro), "painel": _tente(_painel), "casa_configurada": _tente(_casa),
        "spotify": _tente(_spotify),
    }


def _lig(v, fem=False):
    if v is True:
        return "ligada" if fem else "ligado"
    if v is False:
        return "desligada" if fem else "desligado"
    return DESCONHECIDO


def bloco_prompt(e=None):
    """Resumo curto do estado REAL (vai a cada turno). Só usa o que estado_atual() leu."""
    e = e or estado_atual()
    linhas = ["PODERES AGORA (conhecimento interno, lido agora da configuração real: use naturalmente, NÃO recite esta lista; "
              "não prometa nada fora disto)"]
    integ = e["integracoes"]
    nomes = {"clima": "clima", "cotacao": "cotação", "busca_web": "internet (busca e leitura de páginas)", "especialista": "especialista"}
    if isinstance(integ, dict):
        lig, des = [], []
        for k, v in integ.items():
            t = nomes.get(k, k)
            if v["ligada"]:
                if "resta_hoje" in v:
                    t += " (restam %d de %d hoje)" % (v["resta_hoje"], v["limite_dia"])
                lig.append(t)
            else:
                des.append(t)
        linhas.append("- Integrações ligadas: %s. Desligadas: %s (o dono liga em %s)." % (", ".join(lig) or "nenhuma", ", ".join(des) or "nenhuma", P_INTEG))
    else:
        linhas.append("- Integrações: " + DESCONHECIDO + ".")
    mcp = e["mcp"]
    if isinstance(mcp, list):
        on = [m["nome"] for m in mcp if m["ligado"]]
        linhas.append("- MCP: %s." % (("ligados: " + ", ".join(on)) if on else ("nenhum ligado" + (" (%d cadastrado(s))" % len(mcp) if mcp else ""))))
    p = e["pastas"]
    if isinstance(p, list):
        linhas.append("- Pastas liberadas: %s." % ("; ".join("%s (%s)" % (x["pasta"], "lê e cria .txt/.md" if x["escrita"] else "só leitura") for x in p[:6])
                                                  if p else "nenhuma: não acessa arquivos (liberar em %s)" % P_PASTAS))
    a = e["abrir"]
    if isinstance(a, dict):
        linhas.append("- Abre só: sites %s; apps %s; busca dentro de: %s." % (", ".join(a["sites"][:15]) or "nenhum", ", ".join(a["apps"][:10]) or "nenhum",
                                                                              ", ".join(a["busca_em"]) or "nenhum"))
    c = e["cerebro"]
    if isinstance(c, dict):
        linhas.append("- Cérebro: %s (último usado: %s; local: %s; chave da nuvem: %s). Trocar em %s." % (
            str(c["modo"]).upper(), c["em_uso_ultimo"], c["local"], "sim" if c["chave_nuvem_configurada"] else "não", P_CEREBRO))
    cu = e["cuidador"]
    linhas.append("- Modo: %s. Cuidador: %s." % (e["modo"], ("%s, silêncio %s (agora %s), fala no PC: %s" % (
        _lig(cu["ligado"]), cu["silencio"], "em silêncio" if cu["em_silencio_agora"] else "fora do silêncio", "sim" if cu["falar_no_pc"] else "não"))
        if isinstance(cu, dict) else DESCONHECIDO))
    v, vd = e["voz"], e["voz_do_dono"]
    if isinstance(v, dict):
        linhas.append("- Escuta do PC: %s; sensibilidade %s; modo conversa %s; encerrar após comando %s; trava de mídia %s; só a voz do dono: %s." % (
            _lig(v["escuta_pc_ligada"], True), {"media": "média"}.get(v["sensibilidade"], v["sensibilidade"]), _lig(v["modo_conversa"]),
            _lig(v.get("encerrar_apos_comando", True)), _lig(v["trava_de_midia"], True),
            ("sim" if vd["so_a_voz_do_dono"] else ("não (voz cadastrada)" if vd["cadastrada"] else "não (sem cadastro)")) if isinstance(vd, dict) else DESCONHECIDO))
    pa = e["painel"]
    if isinstance(pa, dict):
        linhas.append("- Energia pelo painel: %s; fechar programas: %s; casa inteligente: %s." % (
            "ativada" if pa["energia_ativada"] else "desativada", _lig(pa["fechar_programas"]),
            "configurada" if e["casa_configurada"] is True else ("não configurada" if e["casa_configurada"] is False else DESCONHECIDO)))
    sp = e.get("spotify")
    linhas.append("- Música: toca direto (1º vídeo do YouTube%s)." % (" ou Spotify, que está instalado" if sp is True else "; Spotify não instalado" if sp is False else ""))
    linhas.append("- Só no painel (você NÃO faz): desligar/reiniciar/suspender o PC, apagar memória, liberar pastas/MCP. Apagar arquivos: nunca. "
                  "Fechar programa: só com o 'sim' dele. Para detalhes e como ligar/desligar cada coisa: meus_poderes.")
    return "\n".join(linhas)


def bloco_curto_local(e=None):
    """Versão menor para o cérebro local (Ollama)."""
    e = e or estado_atual()
    partes = ["PODERES AGORA (cérebro LOCAL): sem internet, sem busca na web, sem ver a tela, sem arquivos, sem fechar programa, sem especialista."]
    integ = e["integracoes"]
    if isinstance(integ, dict):
        partes.append("Na nuvem estão ligados: %s." % (", ".join(k for k, v in integ.items() if v["ligada"]) or "nenhuma integração"))
    partes.append("Desligar/reiniciar o PC e apagar memória: só no painel. Use isto naturalmente, sem recitar; para explicar seus poderes: meus_poderes.")
    return " ".join(partes)


def _status_grupo(g, e, ativos):
    t = g.get("trava")
    if t is None:
        return "disponível"
    if t.startswith("api:"):
        integ = e["integracoes"]
        if not isinstance(integ, dict):
            return DESCONHECIDO
        return "ligado" if integ.get(t[4:], {}).get("ligada") else "desligado"
    if t == "pastas":
        return ("liberado (%d pasta(s))" % len(e["pastas"])) if isinstance(e["pastas"], list) and e["pastas"] else \
               ("travado: nenhuma pasta liberada" if isinstance(e["pastas"], list) else DESCONHECIDO)
    if t == "mcp":
        m = e["mcp"]
        return DESCONHECIDO if not isinstance(m, list) else (("ligados: " + ", ".join(x["nome"] for x in m if x["ligado"])) if any(x["ligado"] for x in m) else "nenhum ligado")
    if t == "fechar_programas":
        pa = e["painel"]
        return DESCONHECIDO if not isinstance(pa, dict) else ("ligado (pede o 'sim')" if pa["fechar_programas"] else "desligado no painel")
    if t == "casa":
        return {True: "configurada", False: "não configurada"}.get(e["casa_configurada"], DESCONHECIDO)
    if t == "lista":
        return "só os nomes da lista"
    if t == "spotify":
        sp = e.get("spotify")
        return "disponível (YouTube direto; Spotify instalado)" if sp is True else ("disponível (YouTube direto; Spotify não instalado)" if sp is False else "disponível (YouTube direto)")
    return DESCONHECIDO


def meus_poderes(tema=None, cerebro="nuvem"):
    """Detalhe para a ferramenta meus_poderes: grupos com status real e como travar/destravar."""
    e = estado_atual()
    try:
        from server import luther_ferramentas as ferr
        ativos = {d["name"] for d in ferr.definicoes_ativas(cerebro)}
    except Exception:
        ativos = set()
    grupos = []
    for g in CATALOGO:
        item = {"grupo": g["grupo"], "status": _status_grupo(g, e, ativos)}
        if cerebro == "local" and g["ferramentas"] and not any(f in ativos for f in g["ferramentas"]):
            item["status"] = "indisponível no cérebro local"
        if g.get("como"):
            item["como_ligar_ou_mudar"] = g["como"]
        if g.get("obs"):
            item["obs"] = g["obs"]
        grupos.append(item)
    if tema:
        from server.pc_extras import _norm
        t = _norm(tema)
        filtrados = [g for g in grupos if t and any(p in _norm(g["grupo"] + " " + g.get("como_ligar_ou_mudar", "")) for p in t.split() if len(p) >= 3)]
        grupos = filtrados or grupos
    return {"grupos": grupos, "so_no_painel": SO_NO_PAINEL, "estado": e, "cerebro_desta_resposta": cerebro,
            "observacao": "Tudo aqui foi lido agora da configuração do PC. Explique em poucas frases; se ele quiser ligar algo, diga o caminho."}
