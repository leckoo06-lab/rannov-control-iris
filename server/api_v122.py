"""RANNOV CONTROL v12.2 — rotas novas: navegar pastas, conectores da casa (Tuya na rede de casa) e MINHAS IAs.

Mesmo filtro do main.py: login (cookie) em tudo e cabeçalho X-Rannov no que não é GET. GET só lê.
Chaves locais dos aparelhos nunca saem do PC (não voltam em nenhuma resposta nem vão para o registro).
"""
from fastapi import Request, Query
from starlette.concurrency import run_in_threadpool

from server import arquivos, casa, confirmacao, ias
from server.registro import registrar


def instalar(app, ler_json, erro, ip_de, sessao):
    async def corpo(request):
        return await ler_json(request) or {}

    # ------------------------------------------------------------ pastas: navegar (só lista nomes de pastas)
    @app.get("/api/arquivos/navegar")
    async def arq_navegar(caminho: str = Query("", max_length=260)):
        try:
            return await run_in_threadpool(arquivos.navegar, caminho or None)
        except arquivos.ArquivoErro as e:
            return erro(str(e), 400)

    # ------------------------------------------------------------ casa: conectores
    @app.get("/api/casa/conectores")
    def casa_conectores():
        return casa.conectores_estado()

    @app.put("/api/casa/conectores")
    async def casa_habilitar(request: Request):
        d = await corpo(request)
        try:
            r = casa.definir_habilitada(d.get("habilitada"))
        except casa.CasaErro as e:
            return erro(e.mensagem, e.status)
        registrar("casa_conector", ip_de(request), "casa inteligente %s" % ("ligada" if d.get("habilitada") else "desligada"))
        return r

    @app.post("/api/casa/varrer")
    async def casa_varrer(request: Request):
        try:
            achados, mudou = await run_in_threadpool(casa.varrer, 12)
        except casa.CasaErro as e:
            registrar("casa_varredura", ip_de(request), "", "falhou: " + e.mensagem[:80])
            return erro(e.mensagem, e.status)
        except Exception as e:
            registrar("casa_varredura", ip_de(request), "", "falhou: " + e.__class__.__name__)
            return erro("A procura na rede falhou (%s). Veja se o firewall do Windows liberou o Python." % e.__class__.__name__, 500)
        registrar("casa_varredura", ip_de(request), "%d aparelho(s) Tuya achado(s) na rede%s" % (
            len(achados), "; IP atualizado: " + ", ".join("%s %s->%s" % m for m in mudou) if mudou else ""))
        return {"encontrados": achados, "ip_atualizado": [{"nome": a, "de": b, "para": c} for a, b, c in mudou]}

    @app.post("/api/casa/aparelhos")
    async def casa_salvar(request: Request):
        d = await corpo(request)
        try:
            novo, ap = casa.salvar_aparelho(d)
        except casa.CasaErro as e:
            return erro(e.mensagem, e.status)
        registrar("casa_aparelho", ip_de(request), "%s: %s (%s, %s, v%s)%s" % ("adicionado" if novo else "editado", ap["nome"], ap["tipo"],
                                                                         ap["ip"], ap["versao"], "; chave trocada" if d.get("chave") and not novo else ""))
        return {"aparelho": ap, "conectores": casa.conectores_estado()}

    @app.post("/api/casa/aparelhos/nonce")
    async def casa_nonce(request: Request):
        return confirmacao.gerar("casa:remover", sessao(request))

    @app.post("/api/casa/aparelhos/remover")
    async def casa_remover(request: Request):
        d = await corpo(request)
        motivo = confirmacao.consumir(d.get("nonce"), "casa:remover", sessao(request))
        if motivo:
            return erro(motivo, 403)
        try:
            nome = casa.remover_aparelho(str(d.get("id") or ""))
        except casa.CasaErro as e:
            return erro(e.mensagem, e.status)
        registrar("casa_aparelho", ip_de(request), "removido: %s" % nome)
        return casa.conectores_estado()

    @app.post("/api/casa/testar")
    async def casa_testar(request: Request):
        d = await corpo(request)
        try:
            r = await run_in_threadpool(casa.testar, str(d.get("id") or ""))
        except casa.CasaErro as e:
            return erro(e.mensagem, e.status)
        registrar("casa_teste", ip_de(request), "%s: %s" % (r["nome"], "respondeu" if r["online"] else "sem resposta"),
                  "ok" if r["online"] else "falhou: " + r["motivo"][:60])
        return r

    # ------------------------------------------------------------ MINHAS IAs
    @app.get("/api/ias")
    async def ias_relatorio():
        return await run_in_threadpool(ias.relatorio)

    @app.put("/api/ias/orcamento")
    async def ias_orcamento(request: Request):
        d = await corpo(request)
        v = d.get("valor")
        try:
            r = ias.definir_orcamento(v if v not in ("", None) else None)
        except ValueError as e:
            return erro(str(e), 400)
        registrar("ias_orcamento", ip_de(request), "orçamento mensal: %s" % ("US$ %.2f" % r["orcamento_mensal_usd"] if r["orcamento_mensal_usd"] else "sem"))
        return r
