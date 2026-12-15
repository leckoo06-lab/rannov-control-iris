"""RANNOV CONTROL v12 — rotas novas do painel (aba ROTINA e verificação de voz).

Todas passam pelo mesmo filtro do main.py: precisam do login (cookie) e, se não forem GET, do cabeçalho X-Rannov.
As que dão mais poder à Íris (pasta de arquivos, servidor MCP, apagar a voz cadastrada) exigem ainda a
confirmação de uso único (segurar o botão). Nada destrutivo roda por GET. Tudo que muda algo vai para logs/acoes.log.
"""
from fastapi import Request, Query
from starlette.concurrency import run_in_threadpool

from server import confirmacao, cuidador, despertador, notas, modos, integracoes, arquivos, pc_extras, locutor, ia, eventos
from server.registro import registrar
from server.plataforma import VERSAO


def instalar(app, ler_json, erro, ip_de, sessao):
    async def corpo(request):
        return await ler_json(request) or {}

    # ------------------------------------------------------------ visão geral
    @app.get("/api/v12")
    def v12_estado():
        from server import mcp_cliente, perfil
        return {"versao": VERSAO, "modo": modos.estado(), "cuidador": cuidador.estado(), "despertadores": despertador.listar(),
                "timers": despertador.timers(), "integracoes": integracoes.publico(), "mcp": mcp_cliente.estado(),
                "arquivos": arquivos.pastas(), "abrir": pc_extras.lista(), "rotinas": modos.rotinas(),
                "locutor": locutor.estado(), "perfil": perfil.estado(), "avisos": eventos.ler_avisos()[0]}

    # ------------------------------------------------------------ cérebro (nuvem / local)
    @app.get("/api/ia/cerebro")
    async def cerebro_estado():
        return (await run_in_threadpool(ia.estado))["cerebro"]

    @app.put("/api/ia/cerebro")
    async def cerebro_definir(request: Request):
        d = await corpo(request)
        try:
            est = await run_in_threadpool(ia.definir_cerebro, d.get("modo"))
        except ia.IAErro as e:
            return erro(e.mensagem, e.status)
        registrar("ia_cerebro", ip_de(request), "modo do cérebro: %s" % d.get("modo"))
        return est["cerebro"]

    # ------------------------------------------------------------ cuidador
    @app.get("/api/cuidador")
    def cuidador_estado():
        return cuidador.estado()

    @app.put("/api/cuidador")
    async def cuidador_salvar(request: Request):
        d = await corpo(request)
        try:
            cuidador.salvar_cfg(d)
        except ValueError as e:
            return erro(str(e), 400)
        registrar("cuidador_config", ip_de(request), ", ".join(sorted(d))[:200])
        return cuidador.estado()

    @app.post("/api/briefing")
    async def briefing_agora(request: Request):
        d = await corpo(request)
        br = await run_in_threadpool(cuidador.montar_briefing)
        if d.get("falar") is True:
            await run_in_threadpool(cuidador.entregar, "briefing", br["texto"], None, True, "briefing pedido no painel")
        else:
            registrar("cuidador_briefing", ip_de(request), "briefing montado no painel", "só no painel")
        return br

    # ------------------------------------------------------------ despertadores, lembretes e timers
    @app.get("/api/despertadores")
    def desp_listar():
        return {"itens": despertador.listar(), "timers": despertador.timers(), "proximos": despertador.proximos(24)}

    @app.post("/api/despertadores")
    async def desp_criar(request: Request):
        d = await corpo(request)
        try:
            item = despertador.criar(d.get("rotulo"), d.get("horas"), d.get("dias", "todos"), d.get("tipo", "alarme"), d.get("notas", ""))
        except (despertador.DespertadorErro, ValueError) as e:
            return erro(str(e), 400)
        registrar("despertador_criado", ip_de(request), "%s %s (%s) pelo painel" % (item["rotulo"], ",".join(item["horas"]), item["dias_texto"]))
        return item

    @app.put("/api/despertadores/{iid}")
    async def desp_editar(iid: str, request: Request):
        d = await corpo(request)
        try:
            item = despertador.editar(iid, **{k: d.get(k) for k in ("rotulo", "horas", "dias", "ligado", "tipo")})
        except KeyError:
            return erro("não encontrado", 404)
        except (despertador.DespertadorErro, ValueError) as e:
            return erro(str(e), 400)
        registrar("despertador_editado", ip_de(request), "%s: %s" % (item["rotulo"], ", ".join(k for k in d if k in ("rotulo", "horas", "dias", "ligado", "tipo"))))
        return item

    @app.delete("/api/despertadores/{iid}")
    def desp_apagar(iid: str, request: Request):
        try:
            item = despertador.apagar(iid)
        except KeyError:
            return erro("não encontrado", 404)
        registrar("despertador_apagado", ip_de(request), item["rotulo"] if item else iid)
        return {"ok": True}

    @app.post("/api/timers")
    async def timer_novo(request: Request):
        d = await corpo(request)
        s = d.get("segundos")
        if isinstance(s, bool) or not isinstance(s, int):
            return erro("segundos inválidos", 400)
        try:
            t = despertador.timer_criar(s, d.get("rotulo") or "Timer")
        except (despertador.DespertadorErro, ValueError) as e:
            return erro(str(e), 400)
        registrar("timer_criado", ip_de(request), "%s: %d s" % (t["rotulo"], s))
        return t

    @app.delete("/api/timers/{iid}")
    def timer_cancelar(iid: str, request: Request):
        try:
            t = despertador.timer_cancelar(iid=iid)
        except (KeyError, despertador.DespertadorErro, ValueError):
            return erro("timer não encontrado", 404)
        registrar("timer_cancelado", ip_de(request), str(t.get("rotulo") if isinstance(t, dict) else iid))
        return {"ok": True}

    # ------------------------------------------------------------ notas de voz
    @app.get("/api/notas")
    def notas_listar(busca: str = Query("", max_length=80)):
        return {"notas": notas.listar(busca or None, 50)}

    @app.post("/api/notas")
    async def notas_criar(request: Request):
        d = await corpo(request)
        try:
            n = notas.criar(d.get("texto"), "painel")
        except (notas.NotaErro, ValueError) as e:
            return erro(str(e), 400)
        registrar("nota_criada", ip_de(request), "nota %s pelo painel" % n["id"])
        return n

    @app.delete("/api/notas/{iid}")
    def notas_apagar(iid: str, request: Request):
        try:
            notas.apagar(iid=iid)
        except (KeyError, notas.NotaErro, ValueError):
            return erro("nota não encontrada", 404)
        registrar("nota_apagada", ip_de(request), "nota %s" % iid)
        return {"ok": True}

    # ------------------------------------------------------------ modos e rotinas
    @app.put("/api/modo")
    async def modo_definir(request: Request):
        d = await corpo(request)
        try:
            return modos.definir(d.get("modo"), "painel", ip_de(request))
        except ValueError as e:
            return erro(str(e), 400)

    @app.get("/api/rotinas")
    def rotinas_listar():
        return {"rotinas": modos.rotinas(), "permitidas": sorted(modos.ROTINA_PERMITIDAS)}

    @app.put("/api/rotinas")
    async def rotinas_salvar(request: Request):
        d = await corpo(request)
        try:
            r = modos.salvar_rotinas(d.get("rotinas"))
        except ValueError as e:
            return erro(str(e), 400)
        registrar("rotinas_salvas", ip_de(request), "%d rotinas" % len(r))
        return {"rotinas": r}

    @app.post("/api/rotinas/executar")
    async def rotina_executar(request: Request):
        d = await corpo(request)
        r = modos.achar(str(d.get("nome") or ""))
        if r is None:
            return erro("rotina não encontrada", 404)
        res = await run_in_threadpool(modos.executar, r, {"ip": ip_de(request), "origem": "painel", "pedidos_painel": []})
        return {"rotina": r["nome"], "resultados": res}

    # ------------------------------------------------------------ integrações (APIs, limites, MCP)
    @app.get("/api/integracoes")
    def integ_estado():
        from server import mcp_cliente
        return dict(integracoes.publico(), mcp_estado=mcp_cliente.estado())

    @app.put("/api/integracoes/api")
    async def integ_api(request: Request):
        d = await corpo(request)
        try:
            integracoes.alterar_api(d.get("api"), d.get("ligado"))
        except ValueError as e:
            return erro(str(e), 400)
        registrar("integracao", ip_de(request), "%s %s" % (d.get("api"), "ligada" if d.get("ligado") else "desligada"))
        return integracoes.publico()

    @app.put("/api/integracoes/limite")
    async def integ_limite(request: Request):
        d = await corpo(request)
        try:
            integracoes.alterar_limite(d.get("chave"), d.get("valor"))
        except ValueError as e:
            return erro(str(e), 400)
        registrar("integracao_limite", ip_de(request), "%s=%s" % (d.get("chave"), d.get("valor")))
        return integracoes.publico()

    @app.post("/api/integracoes/mcp/nonce")
    async def integ_mcp_nonce(request: Request):
        d = await corpo(request)
        return confirmacao.gerar("mcp:" + str(d.get("nome"))[:40], sessao(request))

    @app.put("/api/integracoes/mcp")
    async def integ_mcp(request: Request):
        """Liga exige segurar o botão (o servidor MCP é um programa que vai rodar no PC). Desligar é livre."""
        d = await corpo(request)
        nome, ligado = str(d.get("nome") or ""), d.get("ligado")
        if ligado is True:
            motivo = confirmacao.consumir(d.get("nonce"), "mcp:" + nome[:40], sessao(request))
            if motivo:
                return erro(motivo, 403)
        try:
            integracoes.alterar_mcp(nome, ligado)
        except KeyError:
            return erro("servidor MCP não encontrado (cadastre em config\\integracoes.json)", 404)
        from server import mcp_cliente
        falhas = await run_in_threadpool(mcp_cliente.sincronizar)
        registrar("mcp_servidor", ip_de(request), "%s %s" % (nome, "ligado" if ligado else "desligado"),
                  "falhou: " + str(falhas.get(nome))[:80] if falhas.get(nome) else "ok")
        return dict(integracoes.publico(), mcp_estado=mcp_cliente.estado(), falhas=falhas)

    # ------------------------------------------------------------ pastas que a Íris pode ler
    @app.get("/api/arquivos/pastas")
    def arq_pastas():
        return {"pastas": arquivos.pastas()}

    @app.post("/api/arquivos/nonce")
    async def arq_nonce(request: Request):
        return confirmacao.gerar("arquivos:pasta", sessao(request))

    @app.post("/api/arquivos/pastas")
    async def arq_add(request: Request):
        d = await corpo(request)
        motivo = confirmacao.consumir(d.get("nonce"), "arquivos:pasta", sessao(request))
        if motivo:
            return erro(motivo, 403)
        try:
            p = arquivos.adicionar(d.get("caminho"), d.get("escrita") is True)
        except arquivos.ArquivoErro as e:
            return erro(str(e), 400)
        registrar("arquivos_pasta", ip_de(request), "liberada: %s%s" % (str(d.get("caminho"))[:120], " (pode criar .txt/.md)" if d.get("escrita") is True else " (só leitura)"))
        return {"pastas": p}

    @app.post("/api/arquivos/remover")
    async def arq_remover(request: Request):
        d = await corpo(request)
        p = arquivos.remover(str(d.get("caminho") or ""))
        registrar("arquivos_pasta", ip_de(request), "removida: %s" % str(d.get("caminho"))[:120])
        return {"pastas": p}

    # ------------------------------------------------------------ sites/programas que a Íris pode abrir
    @app.get("/api/abrir")
    def abrir_lista():
        return pc_extras.lista()

    @app.post("/api/abrir/sites")
    async def abrir_site_add(request: Request):
        d = await corpo(request)
        try:
            l = pc_extras.adicionar_site(d.get("nome"), d.get("url"))
        except ValueError as e:
            return erro(str(e), 400)
        registrar("abrir_lista", ip_de(request), "site %s -> %s" % (str(d.get("nome"))[:30], str(d.get("url"))[:120]))
        return l

    @app.post("/api/abrir/remover")
    async def abrir_remover(request: Request):
        d = await corpo(request)
        try:
            l = pc_extras.remover(d.get("tipo"), str(d.get("nome") or ""))
        except KeyError:
            return erro("não encontrado", 404)
        except ValueError as e:
            return erro(str(e), 400)
        registrar("abrir_lista", ip_de(request), "removido %s %s" % (d.get("tipo"), str(d.get("nome"))[:30]))
        return l

    # ------------------------------------------------------------ v12.1: o que a Íris pode (lido agora, sem segredos)
    @app.get("/api/luther/poderes")
    def luther_poderes():
        from server import poderes
        d = poderes.meus_poderes()
        d["resumo"] = poderes.bloco_prompt(d["estado"])
        return d

    # ------------------------------------------------------------ verificação de voz (não é senha!)
    @app.get("/api/locutor")
    def loc_estado():
        return locutor.estado()

    @app.post("/api/locutor/gravar")
    async def loc_gravar(request: Request):
        try:
            g = locutor.iniciar_gravacao(locutor.SEG_CADASTRO)
        except locutor.LocutorErro as e:
            return erro(e.mensagem, 400)
        return {"gravacao": g}

    @app.post("/api/locutor/cancelar")
    async def loc_cancelar(request: Request):
        locutor.cancelar_gravacao()
        registrar("locutor_gravacao", ip_de(request), "cancelada")
        return locutor.estado()

    @app.put("/api/locutor")
    async def loc_ajustar(request: Request):
        d = await corpo(request)
        try:
            est = locutor.ajustar(d.get("ligado"), d.get("limiar"))
        except locutor.LocutorErro as e:
            return erro(e.mensagem, 400)
        registrar("locutor_config", ip_de(request), ", ".join("%s=%s" % (k, d[k]) for k in ("ligado", "limiar") if k in d))
        return est

    @app.post("/api/locutor/nonce")
    async def loc_nonce(request: Request):
        return confirmacao.gerar("locutor:apagar", sessao(request))

    @app.post("/api/locutor/apagar")
    async def loc_apagar(request: Request):
        d = await corpo(request)
        motivo = confirmacao.consumir(d.get("nonce"), "locutor:apagar", sessao(request))
        if motivo:
            return erro(motivo, 403)
        return locutor.apagar()
