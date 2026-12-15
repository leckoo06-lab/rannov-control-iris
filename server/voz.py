"""Escuta "Ei, Íris" no microfone do PC — RANNOV CONTROL v9 (opcional, DESLIGADA por padrão).

Como funciona (tudo no PC, sem internet até virar texto):
  1. vosk (reconhecimento de fala offline, modelo pequeno em português) escuta o microfone
     só procurando a frase de ativação (gramática restrita = poucos falsos alarmes);
  2. ao ouvir a frase, apita e transcreve o pedido (também offline);
  3. SÓ O TEXTO vai para a Anthropic (server/ia.py); o áudio nunca sai do PC nem é gravado;
  4. a resposta é falada pelo Piper (voz neural offline) ou, se ele faltar, pela voz do Windows (SAPI).
v8 — mais rápido e com conversa:
  * a frase de ativação é reconhecida já no resultado PARCIAL (não espera o fim da frase);
  * o fim do pedido é detectado quando o texto para de mudar por ~0,7 s (silencio_ms),
    em vez de esperar o "fim de frase" do vosk (que com barulho de fundo pode levar vários segundos);
  * MODO CONVERSA: depois que a Íris termina de falar, ele escuta ~8 s (conversa_s) uma
    continuação SEM precisar dizer "Ei, Íris". A conversa por voz guarda poucas trocas
    e recomeça do zero após 5 min parada. Enquanto o PC fala, o microfone é ignorado.
v9 — ESCUTA FLUIDA (server/voz_fluida.py): Silero VAD + Smart Turn + faster-whisper + resposta em
  streaming + interromper a Íris falando. Se ela não puder iniciar (falta pacote/modelo, erro), a
  escuta v8 acima entra no lugar sozinha e o painel diz o motivo.
Pacotes opcionais: vosk + sounddevice (pip) e o modelo vosk-model-small-pt (pasta modelos\\vosk-pt).
Sem eles o resto do painel funciona normalmente e a tela explica o que falta.
"""
import json
import os
import queue
import re
import threading
import time
import unicodedata

from server import assistente, eventos, ia, notificacao_pc
from server.configuracao import _ler_json, _gravar_json
from server.plataforma import PASTA_CONFIG, PASTA_PROJETO, SIMULAR, E_WINDOWS
from server.registro import registrar

ARQUIVO = os.path.join(PASTA_CONFIG, "voz.json")
PADRAO = {
    "escuta_pc": False,
    "escuta_ao_iniciar": True,     # v13: ao ligar o PC/servidor a escuta liga sozinha (desligar no painel vale só até reiniciar)
    "frases_ativacao": ["iris", "ei iris"],      # v12.4: Íris (só o nome já chama)
    "falar_respostas_pc": True,
    "falar_alarmes_pc": True,
    "modelo_vosk": os.path.join("modelos", "vosk-pt"),
    "microfone": None,
    "max_comando_s": 10,
    "aceitar_so_nome": True,
    # v8
    "motor_voz": "piper",          # piper | windows
    "voz_piper": None,             # nome do .onnx em piper\vozes (None = a 1ª, preferindo faber)
    "velocidade": 0.85,            # length_scale do piper: menor = mais rápido (0,6 a 1,3)
    "modo_conversa": True,
    "conversa_s": 8,
    "silencio_ms": 700,
    # v9 — escuta fluida
    "motor_escuta": "fluida",      # fluida (v9) | classica (v8)
    "interromper_falando": True,   # falar por cima da Íris faz ele parar e escutar
    "cancelar_eco": True,          # v13.4: cancelador de eco do WebRTC (server/eco.py) tira a voz dela do microfone
    "confirmar_interrupcao": True, # v13.4: antes de parar a fala, abaixa a voz e confere se foi você mesmo
    "silencio_fim_ms": 1200,       # silêncio mínimo antes de responder
    "silencio_max_ms": 3000,       # quando a frase parece incompleta, espera até isso
    "modelo_whisper": os.path.join("modelos", "whisper-small"),
    "modelo_vad": os.path.join("modelos", "silero_vad.onnx"),
    "modelo_turno": os.path.join("modelos", "smart-turn-v3.2-cpu.onnx"),
    "dispositivo_stt": "auto",     # auto (GPU se der) | cpu | cuda
    # v12 — trava contra ativação falsa e verificação de voz
    "sensibilidade_ativacao": "media",   # baixa (mais exigente) | media | alta (aceita quase tudo, como antes)
    "modelo_locutor": os.path.join("modelos", "voz-locutor", "wespeaker_en_voxceleb_resnet34.onnx"),
    # v12.1 — trava de mídia: no "Ei, Íris" olha se o PC está tocando som (fica mais exigente). Desligável no painel.
    "checar_midia_ativacao": True,
    # v12.3 — depois de um comando rápido cumprido, para de ouvir (como a Alexa). Desligável no painel.
    "encerrar_apos_comando": True,
}
MOTORES_ESCUTA = ("fluida", "classica")
DISPOSITIVOS_STT = ("auto", "cpu", "cuda")
SESSAO_VOZ_S = 300                 # (v10: não apaga mais a conversa; mantido só por compatibilidade)
FRASES_FIM = {"obrigado", "obrigada", "valeu", "tchau", "so isso", "e so isso", "nada", "pode parar", "para", "chega",
              "nao obrigado", "nao obrigada", "ok obrigado", "beleza obrigado", "tudo certo", "era so isso",
              # v11: mais jeitos de encerrar (o nome "Íris" e palavras de enfeite no fim são ignorados)
              "brigado", "brigada", "muito obrigado", "muito obrigada", "obrigado mesmo", "valeu mesmo", "falou", "valeu falou",
              "tchau tchau", "ate mais", "ate logo", "ate depois", "e isso", "e isso ai", "era isso", "pode ir", "pode desligar",
              "nao preciso de mais nada", "mais nada", "nada nao", "nada mais", "por hoje e so", "por enquanto e so",
              "so isso mesmo", "beleza valeu", "ok valeu", "valeu obrigado", "show valeu", "pode parar de ouvir", "para de ouvir",
              "encerrar", "encerra", "fim", "fim da conversa", "dispensado", "tudo bem obrigado", "ta bom obrigado", "ta bom valeu"}
_ENFEITES_FIM = {"por", "enquanto", "entao", "ai", "cara", "mano", "parceiro", "amigo", "viu", "ta"}
# como o reconhecedor em português costuma "ouvir" nomes estrangeiros
VARIANTES_NOME = {"luther": ["luther", "lutero", "luter", "lute", "lutter"],
                  "iris": ["iris", "ires", "eris"]}      # v13: grafias que o vosk-pt conhece e solta para "Íris"
VARIANTES_SAUDACAO = {"hey": ["ei", "hei", "rei", "e"], "ei": ["ei", "hei", "rei", "e"], "oi": ["oi"], "ok": ["ok", "oque"], "ola": ["ola"]}
_estado = {"estado": "desligada", "motivo": "", "microfone": None, "desde": time.time(), "ativacoes": 0, "ultima_interacao": 0.0,
           "motor_em_uso": None}
_motor_atual = [None]
_trava = threading.Lock()
_thread = None
_parar = threading.Event()
_fila_sim = queue.Queue()


def _norm(t):
    t = "".join(c for c in unicodedata.normalize("NFD", str(t or "").lower()) if unicodedata.category(c) != "Mn")
    return " ".join(re.sub(r"[^a-z0-9 ]+", " ", t).split())


def validar_frases(frases):
    if not isinstance(frases, list) or not 1 <= len(frases) <= 4:
        raise ValueError("Use de 1 a 4 frases de ativação")
    saida = []
    for f in frases:
        n = _norm(f)
        if not isinstance(f, str) or not 2 <= len(n) <= 30 or len(n.split()) > 4:
            raise ValueError("Cada frase deve ter de 2 a 30 letras e até 4 palavras")
        if n not in saida:
            saida.append(n)
    return saida


def ler_cfg():
    cfg = dict(PADRAO)
    d = _ler_json(ARQUIVO) or {}
    for k in ("escuta_pc", "falar_respostas_pc", "falar_alarmes_pc", "aceitar_so_nome"):
        if isinstance(d.get(k), bool):
            cfg[k] = d[k]
    try:
        cfg["frases_ativacao"] = validar_frases(d["frases_ativacao"]) if "frases_ativacao" in d else list(PADRAO["frases_ativacao"])
    except ValueError:
        pass
    if isinstance(d.get("modelo_vosk"), str) and 0 < len(d["modelo_vosk"]) < 260:
        cfg["modelo_vosk"] = d["modelo_vosk"]
    if isinstance(d.get("microfone"), (int, str)) and not isinstance(d.get("microfone"), bool):
        cfg["microfone"] = d["microfone"]
    if isinstance(d.get("max_comando_s"), int) and 3 <= d["max_comando_s"] <= 30:
        cfg["max_comando_s"] = d["max_comando_s"]
    if d.get("motor_voz") in notificacao_pc.MOTORES:
        cfg["motor_voz"] = d["motor_voz"]
    if isinstance(d.get("voz_piper"), str) and _nome_voz_ok(d["voz_piper"]):
        cfg["voz_piper"] = d["voz_piper"]
    v = d.get("velocidade")
    if isinstance(v, (int, float)) and not isinstance(v, bool) and notificacao_pc.VEL_MIN <= v <= notificacao_pc.VEL_MAX:
        cfg["velocidade"] = round(float(v), 2)
    if isinstance(d.get("modo_conversa"), bool):
        cfg["modo_conversa"] = d["modo_conversa"]
    if isinstance(d.get("conversa_s"), int) and not isinstance(d.get("conversa_s"), bool) and 3 <= d["conversa_s"] <= 20:
        cfg["conversa_s"] = d["conversa_s"]
    if isinstance(d.get("silencio_ms"), int) and not isinstance(d.get("silencio_ms"), bool) and 400 <= d["silencio_ms"] <= 2000:
        cfg["silencio_ms"] = d["silencio_ms"]
    # v9
    if d.get("motor_escuta") in MOTORES_ESCUTA:
        cfg["motor_escuta"] = d["motor_escuta"]
    if isinstance(d.get("interromper_falando"), bool):
        cfg["interromper_falando"] = d["interromper_falando"]
    if _int_entre(d.get("silencio_fim_ms"), 600, 3000):
        cfg["silencio_fim_ms"] = d["silencio_fim_ms"]
    if _int_entre(d.get("silencio_max_ms"), 1500, 6000):
        cfg["silencio_max_ms"] = d["silencio_max_ms"]
    cfg["silencio_max_ms"] = max(cfg["silencio_max_ms"], cfg["silencio_fim_ms"] + 500)
    for k in ("modelo_whisper", "modelo_vad", "modelo_turno"):
        if isinstance(d.get(k), str) and 0 < len(d[k]) < 260 and "\x00" not in d[k]:
            cfg[k] = d[k]
    if d.get("dispositivo_stt") in DISPOSITIVOS_STT:
        cfg["dispositivo_stt"] = d["dispositivo_stt"]
    if d.get("sensibilidade_ativacao") in SENSIBILIDADES:
        cfg["sensibilidade_ativacao"] = d["sensibilidade_ativacao"]
    if isinstance(d.get("modelo_locutor"), str) and 0 < len(d["modelo_locutor"]) < 260 and "\x00" not in d["modelo_locutor"]:
        cfg["modelo_locutor"] = d["modelo_locutor"]
    if isinstance(d.get("checar_midia_ativacao"), bool):
        cfg["checar_midia_ativacao"] = d["checar_midia_ativacao"]
    if isinstance(d.get("encerrar_apos_comando"), bool):
        cfg["encerrar_apos_comando"] = d["encerrar_apos_comando"]
    return cfg


def _int_entre(v, a, b):
    return isinstance(v, int) and not isinstance(v, bool) and a <= v <= b


def _nome_voz_ok(nome):
    return isinstance(nome, str) and 0 < len(nome) <= 80 and re.fullmatch(r"[A-Za-z0-9_.\-]+", nome) is not None


def salvar_cfg(mudancas):
    permitidas = {"escuta_pc": bool, "falar_respostas_pc": bool, "falar_alarmes_pc": bool, "aceitar_so_nome": bool,
                  "modo_conversa": bool, "interromper_falando": bool, "cancelar_eco": bool, "confirmar_interrupcao": bool, "checar_midia_ativacao": bool, "encerrar_apos_comando": bool}
    with _trava:
        d = _ler_json(ARQUIVO) or {}
        for k, v in mudancas.items():
            if k == "frases_ativacao":
                d[k] = validar_frases(v)
            elif k == "motor_voz":
                if v not in notificacao_pc.MOTORES:
                    raise ValueError("motor de voz deve ser piper ou windows")
                d[k] = v
            elif k == "voz_piper":
                if v is not None and (not _nome_voz_ok(v) or v not in notificacao_pc.vozes_piper()):
                    raise ValueError("voz não instalada em piper\\vozes")
                d[k] = v
            elif k == "velocidade":
                if isinstance(v, bool) or not isinstance(v, (int, float)) or not notificacao_pc.VEL_MIN <= v <= notificacao_pc.VEL_MAX:
                    raise ValueError("velocidade de %.1f a %.1f" % (notificacao_pc.VEL_MIN, notificacao_pc.VEL_MAX))
                d[k] = round(float(v), 2)
            elif k == "conversa_s":
                if isinstance(v, bool) or not isinstance(v, int) or not 3 <= v <= 20:
                    raise ValueError("tempo de conversa de 3 a 20 s")
                d[k] = v
            elif k == "motor_escuta":
                if v not in MOTORES_ESCUTA:
                    raise ValueError("motor de escuta deve ser fluida ou classica")
                d[k] = v
            elif k == "dispositivo_stt":
                if v not in DISPOSITIVOS_STT:
                    raise ValueError("dispositivo deve ser auto, cpu ou cuda")
                d[k] = v
            elif k == "sensibilidade_ativacao":
                if v not in SENSIBILIDADES:
                    raise ValueError("sensibilidade deve ser baixa, media ou alta")
                d[k] = v
            elif k == "silencio_fim_ms":
                if not _int_entre(v, 600, 3000):
                    raise ValueError("silêncio de 0,6 a 3,0 s")
                d[k] = v
                d["silencio_max_ms"] = min(6000, max(int(d.get("silencio_max_ms") or PADRAO["silencio_max_ms"]), v + 1500))
            elif k in permitidas and isinstance(v, permitidas[k]):
                d[k] = v
            else:
                raise ValueError("opção inválida: %s" % k)
        _gravar_json(ARQUIVO, d)
    if any(k in mudancas for k in ("frases_ativacao", "motor_escuta", "dispositivo_stt", "sensibilidade_ativacao")) and _thread is not None and _thread.is_alive():
        reiniciar()                                  # a gramática do reconhecedor muda: recomeça a escuta
    else:
        aplicar()
    return ler_cfg()


# ---------------------------------------------------------------- frase de ativação
SENSIBILIDADES = ("baixa", "media", "alta")
# v12: variantes "fracas" (palavras comuns que a TV/conversa solta) só valem na sensibilidade ALTA
_FRACAS = {"media": set(), "baixa": {"lute", "rei", "oque", "lutter"}, "alta": set()}   # "e" fica: o vosk-pt não tem "ei"
_ENCHE_INICIO = {"ah", "eh", "e", "oi", "ok", "entao", "ai", "hum", "uhm", "a"}


def _variantes(frase, sens="alta"):
    """'hey luther' -> ['hey luther', 'ei luther', 'ei lutero', ...] (tudo normalizado)."""
    palavras = _norm(frase).split()
    fracas = _FRACAS.get(sens, set())
    opcoes = [[p] + [v for v in VARIANTES_SAUDACAO.get(p, []) + VARIANTES_NOME.get(p, []) if v != p and v not in fracas] for p in palavras]
    saida = [""]
    for op in opcoes:
        saida = [(s + " " + o).strip() for s in saida for o in op][:60]
    return saida


def nomes_ativacao(cfg):
    """Última palavra de cada frase (o 'nome') e suas variantes."""
    nomes = set()
    fracas = _FRACAS.get(cfg.get("sensibilidade_ativacao", "media"), set())
    for f in cfg["frases_ativacao"]:
        ult = _norm(f).split()[-1]
        nomes.update([ult] + [v for v in VARIANTES_NOME.get(ult, []) if v not in fracas])
    return nomes


def _inicio_ok(t, m, sens):
    """v12: a frase de ativação tem que vir no COMEÇO da fala (média: aceita 1 palavra de enchimento antes, tipo "ah";
    baixa: nada antes; alta: em qualquer lugar, como na v11)."""
    if sens == "alta":
        return True
    antes = t[:m.start()].split()
    if not antes:
        return True
    return sens == "media" and len(antes) == 1 and antes[0] in _ENCHE_INICIO


def _resto_original(texto, t_norm, fim):
    """Texto original (com acentos) depois das `n` primeiras palavras consumidas."""
    n = len(t_norm[:fim].split())
    palavras = [w for w in str(texto).split() if _norm(w)]
    return " ".join(palavras[n:]).lstrip(" ,.!?;:")


def achar_ativacao(texto, cfg):
    """Se o texto contém a frase de ativação, devolve o que vem DEPOIS dela ('' se nada); senão None."""
    t = _norm(texto)
    if not t:
        return None
    sens = cfg.get("sensibilidade_ativacao", "media")
    for f in cfg["frases_ativacao"]:
        for v in sorted(_variantes(f, sens), key=len, reverse=True):
            m = re.search(r"(^| )" + re.escape(v) + r"( |$)", t)
            if m and (len(v.split()) > 1 or cfg.get("aceitar_so_nome")) and _inicio_ok(t, m, sens):
                return _resto_original(texto, t, m.end())
    if cfg.get("aceitar_so_nome"):
        for n in nomes_ativacao(cfg):
            m = re.search(r"(^| )" + re.escape(n) + r"( |$)", t)
            if m and _inicio_ok(t, m, sens):
                return _resto_original(texto, t, m.end())
    return None


def gramatica(cfg):
    g = set()
    for f in cfg["frases_ativacao"]:
        g.update(_variantes(f, cfg.get("sensibilidade_ativacao", "media")))
    g.update(nomes_ativacao(cfg))
    return sorted(g) + ["[unk]"]


# ---------------------------------------------------------------- estado
def _mudar(estado, motivo=""):
    with _trava:
        _estado.update(estado=estado, motivo=motivo, desde=time.time())


def estado():
    cfg = ler_cfg()
    d = dict(_estado)
    d.update({"habilitada": cfg["escuta_pc"], "frases_ativacao": cfg["frases_ativacao"], "falar_respostas_pc": cfg["falar_respostas_pc"],
              "falar_alarmes_pc": cfg["falar_alarmes_pc"], "aceitar_so_nome": cfg["aceitar_so_nome"],
              "modo_conversa": cfg["modo_conversa"], "conversa_s": cfg["conversa_s"], "silencio_ms": cfg["silencio_ms"],
              "motor_voz": cfg["motor_voz"], "voz_piper": cfg["voz_piper"], "velocidade": cfg["velocidade"],
              "motor_escuta": cfg["motor_escuta"], "interromper_falando": cfg["interromper_falando"],
              "silencio_fim_ms": cfg["silencio_fim_ms"], "silencio_max_ms": cfg["silencio_max_ms"],
              "dispositivo_stt": cfg["dispositivo_stt"], "fluida": _estado_fluida(cfg),
              "sensibilidade_ativacao": cfg["sensibilidade_ativacao"], "checar_midia_ativacao": cfg["checar_midia_ativacao"],
              "encerrar_apos_comando": cfg["encerrar_apos_comando"],
              "dependencias": dependencias(cfg), "tts": notificacao_pc.estado_voz(), "simulado": SIMULAR and not E_WINDOWS})
    return d


def _estado_fluida(cfg):
    from server import voz_fluida
    i = voz_fluida.INFO
    lat = i["latencias"]
    return {"ativa": bool(i["ativo"]) and _estado["motor_em_uso"] == "fluida", "motor_em_uso": _estado["motor_em_uso"],
            "motivo": i["motivo"], "falta": voz_fluida.verificar(cfg), "stt": i["stt"], "dispositivo": i["dispositivo"],
            "precisao": i["precisao"], "motivo_gpu": i["motivo_gpu"], "carga_s": i["carga_s"], "turnos": i["turnos"],
            "interrupcoes": i["interrupcoes"], "ultima": i["latencia"],
            "media_ms": int(sum(lat) / len(lat)) if lat else None}


def _caminho_modelo(cfg):
    p = cfg["modelo_vosk"]
    return p if os.path.isabs(p) else os.path.join(PASTA_PROJETO, p)


def dependencias(cfg=None):
    cfg = cfg or ler_cfg()
    falta = []
    try:
        import vosk  # noqa: F401
    except Exception:
        falta.append("vosk")
    try:
        import sounddevice  # noqa: F401
    except Exception:
        falta.append("sounddevice")
    modelo = os.path.isdir(_caminho_modelo(cfg)) and os.path.exists(os.path.join(_caminho_modelo(cfg), "final.mdl")) or \
        os.path.isdir(os.path.join(_caminho_modelo(cfg), "am"))
    return {"faltam_pacotes": falta, "modelo_ok": bool(modelo), "modelo_pasta": cfg["modelo_vosk"],
            "pronta": not falta and bool(modelo)}


# ---------------------------------------------------------------- atendimento
def _atender_comando(comando, cfg):
    """Manda o pedido à Íris. Devolve True se houve resposta (para seguir no modo conversa)."""
    comando = comando.strip()
    if not comando:
        eventos.assistente("inativo")
        return False
    _estado["ultima_interacao"] = time.time()
    try:
        # v11: devolve o resultado (com a resposta) para saber se a Íris fez uma pergunta
        return assistente.atender(comando, origem="voz-pc", conversa="voz-pc", ip="microfone do PC",
                                  falar_no_pc=cfg["falar_respostas_pc"]) or True
    except ia.IAErro:
        return False
    finally:
        _estado["ultima_interacao"] = time.time()


def _bip(continuar=False):
    if E_WINDOWS:
        def tocar():
            try:
                import winsound
                if continuar:
                    winsound.Beep(1320, 70)
                else:
                    winsound.Beep(880, 90)
                    winsound.Beep(1320, 70)
            except Exception:
                pass
        threading.Thread(target=tocar, daemon=True, name="rannov-bip").start()   # não segura o microfone


def _ativado(cfg, resto, ouvido=None):
    _estado["ativacoes"] += 1
    # v10: não apaga mais o histórico depois de 5 min parado: a memória é única e persistente (server/memoria.py)
    # v12: registra TODA ativação com o que foi ouvido (para achar ativações falsas)
    registrar("voz_ativada", "microfone do PC", "frase de ativação ouvida" + ("; pedido junto" if resto else "") +
              ("; ouvido: '%s'" % str(ouvido)[:120] if ouvido else "") + "; sensibilidade=%s" % cfg.get("sensibilidade_ativacao", "media"))
    eventos.assistente("ouvindo", origem="voz-pc", transcricao=resto or "", continuacao=False)
    _bip()
    try:                                              # v12.5: acorda cérebro e voz enquanto ele ainda fala o pedido
        from server import cerebro_local, notificacao_pc
        cerebro_local.aquecer("voz-pc")
        notificacao_pc.acordar_voz_iris()
    except Exception:
        pass


def _e_fim_de_conversa(texto):
    """v11: aceita "valeu Íris", "tchau, Íris", "pode parar", "era só isso por enquanto"...
    Com alarme tocando, "para"/"chega" é para o ALARME (não encerra); com confirmação pendente
    (fechar programa), "para" vira "não" e é respondido."""
    n = _norm(texto)
    nomes = set(sum(VARIANTES_NOME.values(), [])) | {"ei", "hei", "oi", "ola"}
    palavras = [p for p in n.split() if p not in nomes and not _parece_nome(p)]
    while palavras and palavras[-1] in _ENFEITES_FIM and len(palavras) > 1:
        palavras.pop()
    n2 = " ".join(palavras)
    tinha_nome = len(palavras) < len(n.split())
    if n2 not in FRASES_FIM and n not in FRASES_FIM and not _fim_parecido(n2, 0.8 if tinha_nome else 0.86):
        return False
    try:
        from server import alarmes, confirmacao_voz
        if confirmacao_voz.pendente("voz-pc") is not None:
            return False
        if alarmes.comando_voz(texto) is not None and alarmes.tocando():
            return False
    except Exception:
        pass
    return True


def _parece_nome(p):
    """v12: jeitos que o Whisper escreve "Íris" no fim de "valeu, Íris": Lutero, Lúter, Luter, Louder, Rudder, Looter..."""
    import difflib
    if len(p) < 4:
        return False
    if p.startswith(("lut", "lud", "lout", "luth", "rut", "ruth", "loot", "lot", "rud")) and len(p) <= 8:
        return True
    return (p in ("iris", "yris", "ires", "irys", "iriz")
            or difflib.SequenceMatcher(None, p, "luther").ratio() >= 0.72 or difflib.SequenceMatcher(None, p, "lutero").ratio() >= 0.8)


def _fim_parecido(n2, limite=0.86):
    """v12: tolera pequenas trocas do Whisper ("vale", "valeo", "valéu", "tchau tchau", "pode pará"). Só falas curtas."""
    import difflib
    if not n2 or len(n2.split()) > 5 or len(n2) < 4:
        return False
    melhor = max((difflib.SequenceMatcher(None, n2, f).ratio() for f in FRASES_FIM if abs(len(f) - len(n2)) <= 4), default=0)
    return melhor >= limite


def _e_pergunta(r):
    """v11: a Íris terminou com uma pergunta (ou pediu "tem certeza?")? Então continua ouvindo a resposta
    (mesmo sem o modo conversa)."""
    return assistente.terminou_com_pergunta(r, "voz-pc")


def _espera_conversa(cfg, r):
    """Quanto tempo esperar a pessoa começar a falar depois da resposta (pergunta = mais tempo)."""
    return max(cfg["conversa_s"], 12) if _e_pergunta(r) else cfg["conversa_s"]


def _segue_conversa(cfg, r):
    if not r:
        return False
    if isinstance(r, dict) and str(r.get("local") or "").startswith("alarme"):
        return False                                  # "para" do alarme: resolveu, volta a esperar
    if isinstance(r, dict) and r.get("encerrar"):
        _encerrar_conversa("a Íris encerrou (%s)" % (r.get("encerrar_motivo") or "conversa_encerrar"))
        return False                                  # v12/v12.3: encerrou (Claude, atalho ou rede de segurança)
    return bool(cfg["modo_conversa"] or _e_pergunta(r))


def _continuar_conversa(cfg):
    """Depois da resposta: mostra que ainda está ouvindo (sem precisar da frase de ativação)."""
    eventos.assistente("ouvindo", origem="voz-pc", transcricao="", continuacao=True)
    _bip(continuar=True)


def _encerrar_conversa(motivo):
    registrar("voz_conversa_fim", "microfone do PC", motivo)
    eventos.assistente("inativo")


def _tirar_ativacao(texto, cfg):
    """No modo conversa a pessoa pode repetir 'Ei, Íris': tira a frase se vier no começo."""
    resto = achar_ativacao(texto, dict(cfg, aceitar_so_nome=True))
    return resto if resto else texto


def _laco_simulado():
    """Testes (RANNOV_SIMULAR=1): textos entram por simular() no lugar do microfone."""
    from server import alarmes
    _mudar("aguardando")
    while not _parar.is_set():
        try:
            texto = _fila_sim.get(timeout=0.3)
        except queue.Empty:
            continue
        cfg = ler_cfg()
        resto = achar_ativacao(texto, cfg)
        if resto is None:
            # v11: alarme tocando (até 60 s): escuta SEM a frase de ativação ("para", "soneca", "mais 10 minutos")
            if alarmes.janela_voz() is None:
                continue                               # fala comum: ignorada (nada é enviado)
            registrar("voz_alarme_ouvida", "microfone do PC", "frase sem ativação durante o alarme")
            resto = texto
        else:
            _ativado(cfg, resto)
        if not resto:
            try:
                resto = _fila_sim.get(timeout=cfg["max_comando_s"])
            except queue.Empty:
                resto = ""
            eventos.assistente("ouvindo", transcricao=resto)
        _mudar("ocupada")
        respondeu = _atender_comando(resto, cfg)
        # modo conversa (ou a Íris perguntou algo): escuta a continuação sem a frase de ativação
        while _segue_conversa(cfg, respondeu) and not _parar.is_set():
            while not _fila_sim.empty():                # o que "entrou" enquanto falava é descartado (eco)
                _fila_sim.get_nowait()
            _mudar("conversa")
            _continuar_conversa(cfg)
            try:
                seguinte = _fila_sim.get(timeout=_espera_conversa(cfg, respondeu))
            except queue.Empty:
                _encerrar_conversa("silêncio")
                break
            if _e_fim_de_conversa(seguinte):
                _encerrar_conversa("pedido do usuário")
                break
            seguinte = _tirar_ativacao(seguinte, cfg)
            eventos.assistente("ouvindo", transcricao=seguinte)
            _mudar("ocupada")
            respondeu = _atender_comando(seguinte, cfg)
            cfg = ler_cfg()
        _mudar("aguardando")


def _texto(rec_json, campo="text"):
    try:
        return json.loads(rec_json).get(campo, "")
    except ValueError:
        return ""


def _laco_real():
    cfg = ler_cfg()
    dep = dependencias(cfg)
    if not dep["pronta"]:
        motivo = []
        if dep["faltam_pacotes"]:
            motivo.append("faltam os pacotes: " + ", ".join(dep["faltam_pacotes"]))
        if not dep["modelo_ok"]:
            motivo.append("modelo de voz não encontrado em " + dep["modelo_pasta"])
        _mudar("indisponivel", "; ".join(motivo))
        return
    import vosk
    import sounddevice as sd
    vosk.SetLogLevel(-1)
    _mudar("iniciando")
    try:
        modelo = vosk.Model(_caminho_modelo(cfg))
    except Exception as e:
        _mudar("erro", "não consegui carregar o modelo de voz (%s)" % e.__class__.__name__)
        return
    audio_q = queue.Queue(maxsize=200)

    def cb(dados, frames, tempo, status):
        if notificacao_pc.acabou_de_falar():
            return                                  # não escuta a própria voz (nem o eco logo depois)
        try:
            audio_q.put_nowait(bytes(dados))
        except queue.Full:
            pass
    try:
        # blocos de 100 ms (antes 250 ms): a frase de ativação é percebida mais cedo
        stream = sd.RawInputStream(samplerate=16000, blocksize=1600, dtype="int16", channels=1, callback=cb, device=cfg["microfone"])
        nome_mic = sd.query_devices(stream.device)["name"] if stream.device is not None else "padrão"
    except Exception as e:
        _mudar("erro", "microfone indisponível (%s). Confira se há microfone e a permissão do Windows (Privacidade > Microfone)." % e.__class__.__name__)
        return
    _estado["microfone"] = str(nome_mic)[:80]
    rec_ativ = vosk.KaldiRecognizer(modelo, 16000, json.dumps(gramatica(cfg)))
    rec_livre = vosk.KaldiRecognizer(modelo, 16000)

    def zerar():
        while not audio_q.empty():                   # descarta o que entrou enquanto falava
            try:
                audio_q.get_nowait()
            except queue.Empty:
                break
        rec_ativ.Reset()
        rec_livre.Reset()

    with stream:
        _mudar("aguardando")
        while not _parar.is_set():
            try:
                bloco = audio_q.get(timeout=0.5)
            except queue.Empty:
                continue
            fim_ativ = rec_ativ.AcceptWaveform(bloco)
            fim_livre = rec_livre.AcceptWaveform(bloco)
            ouvido = _texto(rec_ativ.Result()) if fim_ativ else _texto(rec_ativ.PartialResult(), "partial")
            if achar_ativacao(ouvido, cfg) is None:
                if fim_livre:
                    rec_livre.Result()                # descarta frase comum (nada é guardado/enviado)
                continue
            # ativou (já no parcial): tela Jarvis e bipe na hora, e segue ouvindo o pedido
            ja = _texto(rec_livre.Result()) if fim_livre else _texto(rec_livre.PartialResult(), "partial")
            _ativado(cfg, "")
            rec_ativ.Reset()
            cfg = ler_cfg()                           # opções novas (conversa, silêncio) valem já
            frase = _ouvir_pedido(audio_q, rec_livre, cfg, ja_ouvido=ja, ja_fechado=fim_livre, com_ativacao=True)
            resto = achar_ativacao(frase, dict(cfg, aceitar_so_nome=True))
            resto = frase if resto is None else resto
            eventos.assistente("ouvindo", transcricao=resto)
            _mudar("ocupada")
            respondeu = _atender_comando(resto, cfg)
            # modo conversa: depois de falar, escuta a continuação sem a frase de ativação
            while _segue_conversa(cfg, respondeu) and not _parar.is_set():
                notificacao_pc.esperar_fim_fala(limite=60)
                while notificacao_pc.acabou_de_falar():
                    time.sleep(0.05)
                zerar()
                _mudar("conversa")
                _continuar_conversa(cfg)
                seguinte = _ouvir_pedido(audio_q, rec_livre, cfg, espera_inicio=_espera_conversa(cfg, respondeu))
                if not seguinte.strip():
                    _encerrar_conversa("silêncio")
                    break
                if _e_fim_de_conversa(seguinte):
                    _encerrar_conversa("pedido do usuário")
                    break
                seguinte = _tirar_ativacao(seguinte, cfg)
                eventos.assistente("ouvindo", transcricao=seguinte)
                _mudar("ocupada")
                respondeu = _atender_comando(seguinte, cfg)
            zerar()
            _mudar("aguardando")


def _ouvir_pedido(audio_q, rec, cfg, ja_ouvido="", ja_fechado=False, com_ativacao=False, espera_inicio=None):
    """Ouve até a pessoa parar de falar. Termina quando:
       * o texto (sem a frase de ativação) para de mudar por silencio_ms (~0,7 s), ou
       * o vosk fecha a frase e já há pedido, ou
       * passa max_comando_s desde que começou a falar (ou espera_inicio sem ninguém falar)."""
    silencio = cfg["silencio_ms"] / 1000.0
    inicio = time.time()
    espera = espera_inicio if espera_inicio else cfg["max_comando_s"]
    partes = [ja_ouvido] if (ja_ouvido and ja_fechado) else []
    atual = "" if ja_fechado else ja_ouvido
    ultima_mudanca, ultimo_envio, comecou = time.time(), 0.0, None

    def util(texto):
        if not com_ativacao:
            return texto.strip()
        r = achar_ativacao(texto, dict(cfg, aceitar_so_nome=True))
        return (r if r is not None else texto).strip()

    def tudo():
        return " ".join(p for p in partes + [atual] if p).strip()
    while not _parar.is_set():
        agora = time.time()
        if comecou is None and agora - inicio > espera:
            break                                       # ninguém falou
        if comecou is not None and agora - comecou > cfg["max_comando_s"]:
            break
        if util(tudo()) and agora - ultima_mudanca >= silencio:
            break                                       # parou de falar
        try:
            bloco = audio_q.get(timeout=0.1)
        except queue.Empty:
            continue
        if rec.AcceptWaveform(bloco):
            fechado = _texto(rec.Result())
            if fechado:
                partes.append(fechado)
                atual = ""
                ultima_mudanca = time.time()
        else:
            parcial = _texto(rec.PartialResult(), "partial")
            if parcial != atual:
                atual = parcial
                ultima_mudanca = time.time()
        if util(tudo()) and comecou is None:
            comecou = time.time()
        if util(tudo()) and time.time() - ultimo_envio > 0.25:
            ultimo_envio = time.time()
            eventos.assistente("ouvindo", transcricao=util(tudo()))
    final = _texto(rec.FinalResult())
    if final and final != atual:
        atual = final
    rec.Reset()
    return tudo() if com_ativacao else util(tudo())


def _laco_fluido():
    """v9: escuta fluida. Levanta voz_fluida.Indisponivel se não puder começar (aí entra a v8)."""
    from server import voz_fluida
    cfg = ler_cfg()
    dep = dependencias(cfg)
    if not dep["pronta"]:
        raise voz_fluida.Indisponivel("a frase de ativação precisa do vosk/sounddevice e do modelo em " + dep["modelo_pasta"])
    import sounddevice as sd
    _mudar("iniciando", "carregando Whisper, VAD e Smart Turn (pode levar alguns segundos)")
    try:
        modelos = voz_fluida.Modelos(cfg, _caminho_modelo(cfg))
    except voz_fluida.Indisponivel:
        raise
    except Exception as e:
        raise voz_fluida.Indisponivel("erro ao carregar os modelos (%s: %s)" % (e.__class__.__name__, str(e)[:120]))
    motor = voz_fluida.Motor(cfg, modelos, _parar, _mudar, nomes_ativacao(cfg), lambda t: achar_ativacao(t, cfg), gramatica(cfg))
    motor._ao_ativar = lambda ouvido=None: _ativado(cfg, "", ouvido)
    motor._e_fim = _e_fim_de_conversa
    motor._fim_conversa = _encerrar_conversa

    def nome_mic(stream):
        try:
            _estado["microfone"] = str(sd.query_devices(stream.device)["name"] if stream.device is not None else "padrão")[:80]
        except Exception:
            _estado["microfone"] = "padrão"
    i = voz_fluida.INFO
    registrar("voz_motor", "microfone do PC", "escuta fluida: %s em %s (%s)%s" % (
        i["stt"], "GPU" if i["dispositivo"] == "cuda" else "processador", i["precisao"],
        "" if i["dispositivo"] == "cuda" else "; " + (i["motivo_gpu"] or "")) +
        ("; cancelador de eco LIGADO" if i.get("aec") else "; cancelador de eco desligado"))
    _estado["motor_em_uso"] = "fluida"
    _motor_atual[0] = motor
    try:
        motor.rodar(sd, nome_mic)
    except Exception as e:
        if "PortAudio" in e.__class__.__name__ or "PortAudio" in str(e) or isinstance(e, OSError):
            _mudar("erro", "microfone indisponível (%s). Confira se há microfone e a permissão do Windows (Privacidade > Microfone)." % e.__class__.__name__)
            return
        raise
    finally:
        _motor_atual[0] = None


def _rodar():
    from server import voz_fluida
    try:
        if SIMULAR and not E_WINDOWS:
            _estado["motor_em_uso"] = "simulado"
            _laco_simulado()
        else:
            cfg = ler_cfg()
            aviso = ""
            if cfg["motor_escuta"] == "fluida":
                try:
                    _laco_fluido()
                    return
                except voz_fluida.Indisponivel as e:
                    aviso = "Escuta fluida indisponível: %s. Usando a escuta v8." % e
                except Exception as e:
                    aviso = "Escuta fluida falhou (%s: %s). Usando a escuta v8." % (e.__class__.__name__, str(e)[:100])
                voz_fluida.INFO.update(ativo=False, motivo=aviso)
                registrar("voz_motor", "microfone do PC", aviso[:300], "reserva")
                if _parar.is_set():
                    return
            _estado["motor_em_uso"] = "classica"
            _laco_real()
    except Exception as e:
        _mudar("erro", "falha na escuta (%s)" % e.__class__.__name__)
    finally:
        _estado["motor_em_uso"] = None
        if _estado["estado"] in ("aguardando", "ocupada", "iniciando", "conversa"):
            _mudar("desligada")


def aplicar():
    """Liga/desliga a escuta conforme config/voz.json."""
    global _thread
    cfg = ler_cfg()
    notificacao_pc.configurar_fala(cfg["motor_voz"], cfg["voz_piper"], cfg["velocidade"])
    m = _motor_atual[0]
    if m is not None:                                # escuta fluida rodando: opções novas valem na hora
        for k in ("interromper_falando", "silencio_fim_ms", "silencio_max_ms", "modo_conversa", "conversa_s",
                  "falar_respostas_pc", "max_comando_s"):
            m.cfg[k] = cfg[k]
    with _trava:
        vivo = _thread is not None and _thread.is_alive()
    if cfg["escuta_pc"] and not vivo:
        _parar.clear()
        _thread = threading.Thread(target=_rodar, daemon=True, name="rannov-voz")
        _thread.start()
    elif not cfg["escuta_pc"] and vivo:
        _parar.set()
        _thread.join(timeout=3)
        _mudar("desligada")
    elif not cfg["escuta_pc"]:
        _mudar("desligada")


def aplicar_na_subida():
    """v13: chamado quando o servidor sobe. Com escuta_ao_iniciar, liga a escuta mesmo que tenha ficado desligada."""
    cfg = ler_cfg()
    if cfg.get("escuta_ao_iniciar", True) and not cfg["escuta_pc"]:
        try:
            salvar_cfg({"escuta_pc": True})
            registrar("voz_escuta", "servidor", "ligada na subida (escuta_ao_iniciar)")
        except Exception:
            pass
    aplicar()


def reiniciar():
    global _thread
    _parar.set()
    if _thread is not None:
        _thread.join(timeout=3)
    _thread = None
    aplicar()


def trocar_microfone():
    """v13.5: o microfone padrão do Windows mudou. O PortAudio (sounddevice) só relê os aparelhos quando
    reinicia, então: para a escuta, espera a Íris terminar de falar, reinicia o PortAudio e liga de novo.
    Devolve um texto curto para o registro/painel."""
    global _thread
    if SIMULAR and not E_WINDOWS:
        return "teste"
    vivo = _thread is not None and _thread.is_alive()
    if vivo:
        _parar.set()
        _thread.join(timeout=6)
        if _thread.is_alive():
            return "a escuta não parou a tempo; vale no próximo reinício"
        _thread = None
    fim = time.time() + 8
    while notificacao_pc.falando() and time.time() < fim:
        time.sleep(0.2)
    try:
        import sounddevice as sd
        sd._terminate()
        sd._initialize()
    except Exception as e:
        registrar("voz_motor", "microfone do PC", "não reiniciei o PortAudio (%s)" % e.__class__.__name__, "erro")
    aplicar()
    if ler_cfg().get("microfone") is not None:
        return "a Íris usa um microfone fixo nas configurações"
    return "escuta reaberta no microfone novo" if vivo else "escuta desligada; quando ligar, usa o novo"


def simular(texto):
    """Só em testes: como se o microfone tivesse ouvido `texto`."""
    if not SIMULAR:
        raise PermissionError("só no modo de teste")
    _fila_sim.put(str(texto)[:300])
