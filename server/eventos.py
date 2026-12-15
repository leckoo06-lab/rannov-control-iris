"""Estado compartilhado com todos os painéis abertos (celular e PC) — RANNOV CONTROL v8.

Os navegadores perguntam GET /api/eventos a cada ~1,5 s e recebem um retrato:
  * alarmes tocando (da agenda + alarme de teste)
  * estado do assistente Íris (inativo | ouvindo | pensando | falando), com a
    transcrição ao vivo e a resposta, para a tela "Jarvis" aparecer em todos os aparelhos
  * se a escuta no PC está ligada
Nada aqui é gravado em disco.
"""
import threading
import time

ESTADOS = ("inativo", "ouvindo", "pensando", "falando", "erro")
_trava = threading.Lock()
_assistente = {"estado": "inativo", "origem": "", "transcricao": "", "resposta": "", "seq": 0, "desde": time.time(), "erro": "",
               "continuacao": False, "sucesso": 0}
_alarmes_teste = {}           # chave -> alarme
MAX_TEXTO = 1200


def assistente(estado, origem=None, transcricao=None, resposta=None, erro=None, continuacao=None):
    """continuacao=True: ouvindo a continuação da conversa (sem precisar da frase de ativação)."""
    if estado not in ESTADOS:
        raise ValueError(estado)
    with _trava:
        if estado == "ouvindo" and _assistente["estado"] in ("inativo", "erro", "falando"):
            _assistente.update({"transcricao": "", "erro": ""})
            if not continuacao:
                _assistente["resposta"] = ""
        if continuacao is not None:
            _assistente["continuacao"] = bool(continuacao)
        elif estado != "ouvindo":
            _assistente["continuacao"] = False
        _assistente["estado"] = estado
        if origem is not None:
            _assistente["origem"] = str(origem)[:20]
        if transcricao is not None:
            _assistente["transcricao"] = str(transcricao)[:MAX_TEXTO]
        if resposta is not None:
            _assistente["resposta"] = str(resposta)[:MAX_TEXTO]
        if erro is not None:
            _assistente["erro"] = str(erro)[:300]
        _assistente["seq"] += 1
        _assistente["desde"] = time.time()
        return dict(_assistente)


def sucesso():
    """v11: avisa os painéis que uma ação deu certo (o núcleo 3D faz a "onda de confirmação").
    Só incrementa um contador; não muda o estado do assistente."""
    with _trava:
        _assistente["sucesso"] += 1
        return _assistente["sucesso"]


def ler_assistente():
    with _trava:
        a = dict(_assistente)
    # nunca fica "preso": sem novidade (30 s ouvindo, 90 s nos outros) volta a inativo
    limite = 30 if a["estado"] == "ouvindo" else 90
    if a["estado"] in ("ouvindo", "pensando", "falando") and time.time() - a["desde"] > limite:
        return assistente("inativo")
    return a


def alarme_teste():
    chave = "teste@%d" % int(time.time() * 1000)
    hhmm = time.strftime("%H:%M")
    with _trava:
        _alarmes_teste.clear()
        _alarmes_teste[chave] = {"chave": chave, "id": "teste", "titulo": "Teste de alarme", "tipo": "evento", "dia": time.strftime("%Y-%m-%d"),
                                 "hora": hhmm, "notas": "Se você está vendo e ouvindo isto, os alarmes funcionam neste aparelho.",
                                 "lembrete_min": 0, "desde": time.time()}
        return dict(_alarmes_teste[chave])


def alarmes_teste():
    with _trava:
        for k in [k for k, a in _alarmes_teste.items() if time.time() - a["desde"] > 120]:
            _alarmes_teste.pop(k)
        return [dict(a) for a in _alarmes_teste.values()]


def responder_teste(chave):
    with _trava:
        return _alarmes_teste.pop(chave, None) is not None


# ---------------------------------------------------------------- pedidos da Íris ao painel
# Ex.: "mostrar a tela" pedido por voz no PC -> o celular abre o visualizador.
_pedidos = []
_seq_pedidos = [0]
TIPOS_PEDIDO = ("abrir_tela", "abrir_agenda", "abrir_telas", "abrir_casa")


def pedir_painel(tipo, **dados):
    if tipo not in TIPOS_PEDIDO:
        raise ValueError(tipo)
    with _trava:
        _seq_pedidos[0] += 1
        _pedidos.append(dict(dados, tipo=tipo, seq=_seq_pedidos[0], quando=time.time()))
        del _pedidos[:-10]
        return _seq_pedidos[0]


def ler_pedidos():
    with _trava:
        return [dict(p) for p in _pedidos if time.time() - p["quando"] < 30], _seq_pedidos[0]


# ---------------------------------------------------------------- v12: avisos da Íris (cuidador, briefing, alertas)
# Os painéis mostram um aviso pequeno (toast) quando chega um novo. Só texto curto, nada sensível.
_avisos = []
_seq_avisos = [0]
TIPOS_AVISO = ("checkin", "briefing", "chuva", "compromisso", "pc_quente", "lembrete", "rotina", "info")


def aviso(tipo, texto):
    if tipo not in TIPOS_AVISO:
        raise ValueError(tipo)
    with _trava:
        _seq_avisos[0] += 1
        _avisos.append({"tipo": tipo, "texto": str(texto)[:400], "seq": _seq_avisos[0], "quando": time.time()})
        del _avisos[:-12]
        return _seq_avisos[0]


def ler_avisos():
    with _trava:
        return [dict(a) for a in _avisos if time.time() - a["quando"] < 600], _seq_avisos[0]
