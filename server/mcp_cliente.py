"""Cliente MCP (Model Context Protocol) mínimo — RANNOV CONTROL v12.

Usa os servidores MCP LIGADOS em config/integracoes.json (todos começam desligados):
  * stdio: roda o programa do "comando" (lista, sem shell) e conversa por JSON-RPC linha a linha
  * http : "Streamable HTTP" (POST JSON-RPC; resposta JSON ou SSE; guarda o Mcp-Session-Id)
As ferramentas aparecem para a Íris (só no cérebro da nuvem) como "mcp_<servidor>_<ferramenta>".
Cada chamada vai para o log (servidor e ferramenta; nunca os argumentos).
Biblioteca padrão apenas.
"""
import json
import os
import queue
import re
import ssl
import subprocess
import threading
import time
import urllib.request

from server import integracoes
from server.plataforma import SEM_JANELA
from server.registro import registrar

VERSAO_PROTOCOLO = "2025-06-18"
T_INICIO, T_CHAMADA = 20, 40
MAX_FERRAMENTAS = 40
_sessoes = {}
_trava = threading.RLock()


class McpErro(Exception):
    def __init__(self, mensagem):
        super().__init__(mensagem)
        self.mensagem = mensagem


class _Stdio:
    def __init__(self, cfg):
        env = dict(os.environ)
        env.update(cfg.get("env") or {})
        for k in ("ANTHROPIC_API_KEY",):                 # a chave da Íris nunca vai para outro programa
            env.pop(k, None)
        try:
            self.p = subprocess.Popen(cfg["comando"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                      creationflags=SEM_JANELA, env=env, bufsize=0)
        except OSError as e:
            raise McpErro("não consegui iniciar o servidor MCP (%s)" % e.__class__.__name__)
        self.respostas = {}
        self.cond = threading.Condition()
        self.seq = 0
        threading.Thread(target=self._ler, daemon=True, name="rannov-mcp-ler").start()

    def _ler(self):
        for linha in iter(self.p.stdout.readline, b""):
            try:
                msg = json.loads(linha.decode("utf-8", "replace"))
            except ValueError:
                continue
            if isinstance(msg, dict) and "id" in msg and ("result" in msg or "error" in msg):
                with self.cond:
                    self.respostas[msg["id"]] = msg
                    self.cond.notify_all()

    def _enviar(self, msg):
        try:
            self.p.stdin.write((json.dumps(msg) + "\n").encode("utf-8"))
            self.p.stdin.flush()
        except OSError:
            raise McpErro("o servidor MCP fechou")

    def pedir(self, metodo, params, timeout):
        with self.cond:
            self.seq += 1
            i = self.seq
        self._enviar({"jsonrpc": "2.0", "id": i, "method": metodo, "params": params})
        fim = time.time() + timeout
        with self.cond:
            while i not in self.respostas:
                resta = fim - time.time()
                if resta <= 0 or self.p.poll() is not None:
                    raise McpErro("o servidor MCP não respondeu a tempo" if resta <= 0 else "o servidor MCP fechou")
                self.cond.wait(min(resta, 0.5))
            msg = self.respostas.pop(i)
        if "error" in msg:
            raise McpErro("erro do servidor MCP: %s" % str((msg.get("error") or {}).get("message"))[:200])
        return msg.get("result") or {}

    def avisar(self, metodo):
        self._enviar({"jsonrpc": "2.0", "method": metodo})

    def fechar(self):
        try:
            self.p.terminate()
            self.p.wait(3)
        except Exception:
            try:
                self.p.kill()
            except Exception:
                pass

    def vivo(self):
        return self.p.poll() is None


class _Http:
    def __init__(self, cfg):
        self.url = cfg["url"]
        self.sessao = None
        self.seq = 0

    def _post(self, msg, timeout):
        h = {"content-type": "application/json", "accept": "application/json, text/event-stream",
             "mcp-protocol-version": VERSAO_PROTOCOLO, "user-agent": "rannov-control/12"}
        if self.sessao:
            h["mcp-session-id"] = self.sessao
        req = urllib.request.Request(self.url, data=json.dumps(msg).encode(), headers=h, method="POST")
        ctx = ssl.create_default_context() if self.url.startswith("https") else None
        try:
            with urllib.request.urlopen(req, timeout=timeout, context=ctx) as r:
                self.sessao = r.headers.get("mcp-session-id") or self.sessao
                corpo = r.read(2_000_000).decode("utf-8", "replace")
                tipo = r.headers.get("content-type", "")
        except Exception as e:
            raise McpErro("sem resposta do servidor MCP (%s)" % e.__class__.__name__)
        if "id" not in msg:
            return None
        if "text/event-stream" in tipo:
            for linha in corpo.splitlines():
                if linha.startswith("data:"):
                    try:
                        m = json.loads(linha[5:].strip())
                    except ValueError:
                        continue
                    if isinstance(m, dict) and m.get("id") == msg["id"]:
                        return m
            raise McpErro("resposta MCP sem resultado")
        try:
            return json.loads(corpo)
        except ValueError:
            raise McpErro("resposta MCP inválida")

    def pedir(self, metodo, params, timeout):
        self.seq += 1
        m = self._post({"jsonrpc": "2.0", "id": self.seq, "method": metodo, "params": params}, timeout)
        if not isinstance(m, dict):
            raise McpErro("resposta MCP inválida")
        if "error" in m:
            raise McpErro("erro do servidor MCP: %s" % str((m.get("error") or {}).get("message"))[:200])
        return m.get("result") or {}

    def avisar(self, metodo):
        try:
            self._post({"jsonrpc": "2.0", "method": metodo}, 10)
        except McpErro:
            pass

    def fechar(self):
        pass

    def vivo(self):
        return True


def _abrir(cfg):
    s = _Stdio(cfg) if cfg["tipo"] == "stdio" else _Http(cfg)
    try:
        s.pedir("initialize", {"protocolVersion": VERSAO_PROTOCOLO, "capabilities": {},
                               "clientInfo": {"name": "rannov-control", "version": "12"}}, T_INICIO)
        s.avisar("notifications/initialized")
        r = s.pedir("tools/list", {}, T_INICIO)
    except McpErro:
        s.fechar()
        raise
    ferramentas = [f for f in (r.get("tools") or []) if isinstance(f, dict) and f.get("name")][:MAX_FERRAMENTAS]
    return {"sessao": s, "ferramentas": ferramentas, "cfg": cfg, "aberto": time.time()}


def _nome(srv, ferr):
    n = "mcp_%s_%s" % (srv, re.sub(r"[^a-zA-Z0-9_-]", "_", ferr))
    return n[:64]


def _schema(s):
    if not isinstance(s, dict) or s.get("type") != "object":
        return {"type": "object", "properties": {}}
    return {k: v for k, v in s.items() if k in ("type", "properties", "required", "additionalProperties", "description")}


def sincronizar():
    """Abre os servidores ligados e fecha os desligados. Devolve {nome: erro ou None}."""
    cfg = integracoes.ler()
    ligados = {m["nome"]: m for m in cfg["mcp"] if m["ligado"]}
    estado = {}
    with _trava:
        for nome in list(_sessoes):
            if nome not in ligados or not _sessoes[nome]["sessao"].vivo() or _sessoes[nome]["cfg"] != ligados.get(nome):
                _sessoes.pop(nome)["sessao"].fechar()
        for nome, m in ligados.items():
            if nome in _sessoes:
                estado[nome] = None
                continue
            try:
                _sessoes[nome] = _abrir(m)
                estado[nome] = None
                registrar("mcp_conectado", "", "%s (%d ferramentas)" % (nome, len(_sessoes[nome]["ferramentas"])))
            except McpErro as e:
                estado[nome] = e.mensagem
                registrar("mcp_conectado", "", nome, "falhou: " + e.mensagem[:80])
    return estado


def definicoes():
    """Ferramentas MCP para a Anthropic (só dos servidores ligados e conectados)."""
    if not any(m["ligado"] for m in integracoes.ler()["mcp"]):
        if _sessoes:
            sincronizar()
        return []
    sincronizar()
    saida = []
    with _trava:
        for nome, s in _sessoes.items():
            for f in s["ferramentas"]:
                saida.append({"name": _nome(nome, f["name"]),
                              "description": ("[MCP %s] " % nome + str(f.get("description") or f["name"]))[:900],
                              "input_schema": _schema(f.get("inputSchema"))})
    return saida


def e_ferramenta_mcp(nome):
    return isinstance(nome, str) and nome.startswith("mcp_")


def chamar(nome_ferramenta, entrada, ip=""):
    with _trava:
        alvo = None
        for srv, s in _sessoes.items():
            for f in s["ferramentas"]:
                if _nome(srv, f["name"]) == nome_ferramenta:
                    alvo = (srv, s, f["name"])
    if alvo is None:
        raise McpErro("ferramenta MCP não está ligada")
    srv, s, real = alvo
    try:
        r = s["sessao"].pedir("tools/call", {"name": real, "arguments": entrada if isinstance(entrada, dict) else {}}, T_CHAMADA)
    except McpErro as e:
        registrar("mcp_chamada", ip, "%s.%s" % (srv, real[:40]), "falhou: " + e.mensagem[:80])
        raise
    partes = []
    for c in r.get("content") or []:
        if isinstance(c, dict) and c.get("type") == "text":
            partes.append(str(c.get("text") or ""))
        elif isinstance(c, dict):
            partes.append("[%s omitido]" % c.get("type"))
    registrar("mcp_chamada", ip, "%s.%s" % (srv, real[:40]), "erro do servidor" if r.get("isError") else "ok")
    return {"resultado": "\n".join(partes)[:8000], "erro": bool(r.get("isError"))}


def estado():
    cfg = integracoes.ler()
    with _trava:
        return [{"nome": m["nome"], "ligado": m["ligado"], "conectado": m["nome"] in _sessoes,
                 "ferramentas": len(_sessoes[m["nome"]]["ferramentas"]) if m["nome"] in _sessoes else 0} for m in cfg["mcp"]]


def fechar_todos():
    with _trava:
        for nome in list(_sessoes):
            _sessoes.pop(nome)["sessao"].fechar()
