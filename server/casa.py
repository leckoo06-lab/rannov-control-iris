"""Casa inteligente — RANNOV CONTROL v7.

Interface de "adaptadores" (uma por plataforma). Hoje existe o adaptador Tuya, que cobre
marcas brasileiras que usam a plataforma Tuya por baixo (Elgin Smart, Primebraz, Positivo
Casa Inteligente quando pareada no Smart Life, Nova Digital etc.).

  * DESLIGADO por padrão: sem config/casa.json com "habilitada": true, nada é contatado e a
    tela/Íris dizem "não configurado".
  * Controle LOCAL pela rede de casa (tinytuya) é o preferido; a nuvem Tuya é a reserva
    ("modo": "nuvem" ou "local+nuvem").
  * As chaves (local_key, api_secret) ficam só em config/casa.json no PC: nunca vão para o
    navegador, para o registro (log) nem para a IA.
  * Estados vêm SEMPRE do aparelho. Se ele não responde, aparece "sem resposta" — nunca um
    estado inventado.
"""
import colorsys
import json
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from server.configuracao import _ler_json, _gravar_json
from server.plataforma import PASTA_CONFIG

ARQUIVO = os.path.join(PASTA_CONFIG, "casa.json")
CACHE_S = 4.0
_trava = threading.Lock()
_cache = {"quando": 0.0, "dados": None}

CORES = {"vermelho": "#ff0000", "verde": "#00ff00", "azul": "#0000ff", "amarelo": "#ffd000", "laranja": "#ff7a00",
         "roxo": "#8a2be2", "lilas": "#c080ff", "rosa": "#ff4fb4", "ciano": "#00e5ff", "branco": "#ffffff",
         "magenta": "#ff00ff", "turquesa": "#00c8b4"}
ACOES = ("ligar", "desligar", "brilho", "cor", "temperatura", "modo", "velocidade")


class CasaErro(Exception):
    def __init__(self, mensagem, status=400):
        super().__init__(mensagem)
        self.mensagem, self.status = mensagem, status


# =====================================================================
# Interface comum
# =====================================================================
class Adaptador:
    """Base de um adaptador de casa inteligente. Um adaptador novo (outra marca) só precisa
    implementar estes 3 métodos e entrar em ADAPTADORES."""
    nome = "base"

    def __init__(self, cfg):
        self.cfg = cfg

    def disponivel(self):
        """(True, "") ou (False, motivo em português)."""
        return False, "Adaptador sem implementação"

    def dispositivos(self):
        """Lista de {id, nome, tipo: luz|ar|tomada|outro, online, estado|None, recursos, motivo}."""
        return []

    def comando(self, did, acao, valor=None):
        """Executa e devolve o estado lido do aparelho depois (ou None se ele não informar)."""
        raise CasaErro("Não suportado", 501)


# =====================================================================
# Tuya
# =====================================================================
def _valores(m):
    v = m.get("values")
    if isinstance(v, str):
        try:
            v = json.loads(v)
        except ValueError:
            v = {}
    return v if isinstance(v, dict) else {}


def _tipo_categoria(cat, codigos):
    if cat in ("dj", "dd", "fwd", "xdd", "dc", "tgq", "tgkg") or "switch_led" in codigos:
        return "luz"
    if cat in ("kt", "ktkzq") or ("temp_set" in codigos and ("mode" in codigos or "switch" in codigos)):
        return "ar"
    if cat in ("infrared_ac", "wnykq", "qt"):
        return "ir"
    if cat in ("cz", "kg", "pc", "tdq") or any(c.startswith("switch") for c in codigos):
        return "tomada"
    return "outro"


class DispositivoTuya:
    def __init__(self, bruto):
        self.id = str(bruto.get("id") or "")
        self.nome = str(bruto.get("name") or bruto.get("nome") or self.id)[:60]
        self.key = str(bruto.get("key") or bruto.get("local_key") or "")
        self.ip = str(bruto.get("ip") or "")
        self.versao = str(bruto.get("version") or bruto.get("versao") or "3.3")
        self.categoria = str(bruto.get("category") or "")
        mapping = bruto.get("mapping") if isinstance(bruto.get("mapping"), dict) else {}
        self.por_codigo = {}
        for dp, m in mapping.items():
            if isinstance(m, dict) and m.get("code"):
                self.por_codigo[m["code"]] = {"dp": str(dp), "tipo": m.get("type"), "valores": _valores(m)}
        self.tipo = _tipo_categoria(self.categoria, set(self.por_codigo))

    def codigo(self, *opcoes):
        return next((c for c in opcoes if c in self.por_codigo), None)

    def recursos(self):
        r = []
        if self.tipo == "ir":
            return r
        if self.codigo("switch_led", "switch", "switch_1"):
            r += ["ligar", "desligar"]
        if self.tipo == "luz":
            if self.codigo("bright_value_v2", "bright_value"):
                r.append("brilho")
            if self.codigo("colour_data_v2", "colour_data"):
                r.append("cor")
        if self.tipo == "ar":
            if self.codigo("temp_set"):
                r.append("temperatura")
            if self.codigo("mode"):
                r.append("modo")
            if self.codigo("windspeed", "fan_speed_enum", "fan_speed"):
                r.append("velocidade")
        return r

    def publico(self):
        return {"id": self.id, "nome": self.nome, "tipo": self.tipo, "recursos": self.recursos(),
                "modos": list(_valores_enum(self, "mode")), "velocidades": list(_valores_enum(self, self.codigo("windspeed", "fan_speed_enum", "fan_speed")))}


def _valores_enum(dev, codigo):
    if not codigo or codigo not in dev.por_codigo:
        return []
    r = dev.por_codigo[codigo]["valores"].get("range")
    return [str(x) for x in r] if isinstance(r, list) else []


def _faixa(dev, codigo, padrao):
    v = dev.por_codigo.get(codigo, {}).get("valores", {})
    try:
        return int(v.get("min", padrao[0])), int(v.get("max", padrao[1])), int(v.get("scale", 0))
    except (TypeError, ValueError):
        return padrao[0], padrao[1], 0


def _cor_hsv(cor):
    cor = str(cor or "").strip().lower()
    import unicodedata
    cor = "".join(c for c in unicodedata.normalize("NFD", cor) if unicodedata.category(c) != "Mn")
    cor = CORES.get(cor, cor)
    if not (len(cor) == 7 and cor.startswith("#")):
        raise CasaErro("Cor inválida (use #RRGGBB ou um nome: %s)" % ", ".join(sorted(CORES)))
    try:
        r, g, b = (int(cor[i:i + 2], 16) / 255 for i in (1, 3, 5))
    except ValueError:
        raise CasaErro("Cor inválida")
    h, s, v = colorsys.rgb_to_hsv(r, g, b)
    return cor, int(round(h * 360)) % 360, s, v


def _ler_estado(dev, valores_por_codigo):
    """Converte valores crus (por código) em estado amigável. Só o que o aparelho informou."""
    e = {}
    lig = dev.codigo("switch_led", "switch", "switch_1")
    if lig and lig in valores_por_codigo:
        e["ligado"] = bool(valores_por_codigo[lig])
    bc = dev.codigo("bright_value_v2", "bright_value")
    if bc and bc in valores_por_codigo:
        mn, mx, _ = _faixa(dev, bc, (10, 1000) if bc.endswith("v2") else (25, 255))
        try:
            e["brilho"] = max(0, min(100, round((int(valores_por_codigo[bc]) - mn) * 100 / max(1, mx - mn))))
        except (TypeError, ValueError):
            pass
    for c in ("work_mode",):
        if c in valores_por_codigo:
            e["modo_luz"] = str(valores_por_codigo[c])
    tc = dev.codigo("temp_set")
    if tc and tc in valores_por_codigo:
        _, _, esc = _faixa(dev, tc, (16, 30))
        try:
            e["temperatura_alvo"] = int(valores_por_codigo[tc]) / (10 ** esc)
        except (TypeError, ValueError):
            pass
    ta = dev.codigo("temp_current")
    if ta and ta in valores_por_codigo:
        _, _, esc = _faixa(dev, ta, (0, 50))
        try:
            e["temperatura_ambiente"] = int(valores_por_codigo[ta]) / (10 ** esc)
        except (TypeError, ValueError):
            pass
    if dev.tipo == "ar" and "mode" in valores_por_codigo:
        e["modo"] = str(valores_por_codigo["mode"])
    vc = dev.codigo("windspeed", "fan_speed_enum", "fan_speed")
    if vc and vc in valores_por_codigo:
        e["velocidade"] = str(valores_por_codigo[vc])
    return e


class AdaptadorTuya(Adaptador):
    nome = "tuya"

    def __init__(self, cfg):
        super().__init__(cfg)
        self.modo = cfg.get("modo") if cfg.get("modo") in ("local", "nuvem", "local+nuvem") else "local"
        self.devs = [DispositivoTuya(d) for d in cfg.get("dispositivos", []) if isinstance(d, dict) and d.get("id")]
        self._tinytuya = None
        self._nuvem = None

    def _lib(self):
        if self._tinytuya is None:
            try:
                import tinytuya
            except Exception:
                raise CasaErro("O pacote tinytuya não está instalado (veja o LEIA-ME, parte CASA INTELIGENTE)", 503)
            self._tinytuya = tinytuya
        return self._tinytuya

    def disponivel(self):
        try:
            self._lib()
        except CasaErro as e:
            return False, e.mensagem
        if not self.devs:
            return False, "Nenhum aparelho importado (rode o assistente do tinytuya e o importador, veja o LEIA-ME)"
        if self.modo != "local" and not self._cfg_nuvem():
            return False, "Modo nuvem escolhido, mas faltam api_key/api_secret/regiao em config/casa.json"
        return True, ""

    def _cfg_nuvem(self):
        n = self.cfg.get("nuvem") if isinstance(self.cfg.get("nuvem"), dict) else {}
        if n.get("api_key") and n.get("api_secret") and n.get("regiao"):
            return n
        return None

    def _cloud(self):
        if self._nuvem is None:
            n = self._cfg_nuvem()
            if not n:
                raise CasaErro("Nuvem Tuya não configurada", 503)
            self._nuvem = self._lib().Cloud(apiRegion=n["regiao"], apiKey=n["api_key"], apiSecret=n["api_secret"])
        return self._nuvem

    def _local(self, dev):
        if not dev.key or not dev.ip:
            raise CasaErro("%s: falta IP ou chave local (rode o assistente do tinytuya com a busca na rede)" % dev.nome, 503)
        d = self._lib().Device(dev.id, address=dev.ip, local_key=dev.key, version=float(dev.versao or 3.3))
        try:
            d.set_socketTimeout(2.5)
            d.set_socketRetryLimit(1)
        except Exception:
            pass
        return d

    # ---- leitura
    def _status_local(self, dev):
        r = self._local(dev).status()
        if not isinstance(r, dict) or "dps" not in r:
            raise CasaErro("sem resposta na rede", 504)
        dps = r["dps"]
        return {c: dps[i["dp"]] for c, i in dev.por_codigo.items() if i["dp"] in dps}

    def _status_nuvem(self, dev):
        r = self._cloud().getstatus(dev.id)
        if not isinstance(r, dict) or not r.get("success"):
            raise CasaErro("a nuvem Tuya não respondeu", 504)
        return {x.get("code"): x.get("value") for x in r.get("result", []) if isinstance(x, dict)}

    def _ler(self, dev):
        base = dict(dev.publico(), online=False, estado=None, motivo="", via=None)
        if dev.tipo == "ir":
            base["motivo"] = "Controle infravermelho (IR): use o app; ainda não suportado aqui"
            return base
        ordem = {"local": ["local"], "nuvem": ["nuvem"], "local+nuvem": ["local", "nuvem"]}[self.modo]
        ultimo = ""
        for via in ordem:
            try:
                vals = self._status_local(dev) if via == "local" else self._status_nuvem(dev)
                return dict(base, online=True, estado=_ler_estado(dev, vals), via=via)
            except CasaErro as e:
                ultimo = e.mensagem
            except Exception as e:
                ultimo = "falha (%s)" % e.__class__.__name__
        base["motivo"] = "Sem resposta: " + ultimo
        return base

    def dispositivos(self):
        with ThreadPoolExecutor(max_workers=min(8, max(1, len(self.devs)))) as ex:
            return list(ex.map(self._ler, self.devs))

    # ---- comandos
    def _dev(self, did):
        dev = next((d for d in self.devs if d.id == did), None)
        if dev is None:
            raise CasaErro("Aparelho desconhecido", 404)
        return dev

    def _traduzir(self, dev, acao, valor, via):
        """Devolve {codigo: valor} no formato da via (local = por DP, nuvem = por código)."""
        if acao not in dev.recursos():
            raise CasaErro("%s não aceita '%s'" % (dev.nome, acao), 422)
        if acao in ("ligar", "desligar"):
            return {dev.codigo("switch_led", "switch", "switch_1"): acao == "ligar"}
        if acao == "brilho":
            if isinstance(valor, bool) or not isinstance(valor, (int, float)) or not 1 <= valor <= 100:
                raise CasaErro("Brilho de 1 a 100%")
            c = dev.codigo("bright_value_v2", "bright_value")
            mn, mx, _ = _faixa(dev, c, (10, 1000) if c.endswith("v2") else (25, 255))
            r = {c: int(round(mn + (mx - mn) * valor / 100))}
            lig = dev.codigo("switch_led")
            if lig:
                r[lig] = True
            if dev.codigo("work_mode"):
                r["work_mode"] = "white"
            return r
        if acao == "cor":
            _, h, s, v = _cor_hsv(valor)
            c = dev.codigo("colour_data_v2", "colour_data")
            if c == "colour_data_v2":
                cru = {"h": h, "s": int(s * 1000), "v": max(10, int(v * 1000))}
                val = json.dumps(cru) if via == "nuvem" else "%04x%04x%04x" % (cru["h"], cru["s"], cru["v"])
            else:
                cru = {"h": h, "s": int(s * 255), "v": max(25, int(v * 255))}
                if via == "nuvem":
                    val = json.dumps(cru)
                else:
                    rr, gg, bb = (int(x * 255) for x in colorsys.hsv_to_rgb(h / 360, s, v))
                    val = "%02x%02x%02x%04x%02x%02x" % (rr, gg, bb, h, cru["s"], cru["v"])
            r = {c: val}
            if dev.codigo("work_mode"):
                r["work_mode"] = "colour"
            lig = dev.codigo("switch_led")
            if lig:
                r[lig] = True
            return r
        if acao == "temperatura":
            mn, mx, esc = _faixa(dev, "temp_set", (16, 30))
            lo, hi = mn / 10 ** esc, mx / 10 ** esc
            if isinstance(valor, bool) or not isinstance(valor, (int, float)) or not lo <= valor <= hi:
                raise CasaErro("Temperatura entre %g e %g °C" % (lo, hi))
            return {"temp_set": int(round(valor * 10 ** esc))}
        if acao in ("modo", "velocidade"):
            c = "mode" if acao == "modo" else dev.codigo("windspeed", "fan_speed_enum", "fan_speed")
            opcoes = _valores_enum(dev, c)
            if str(valor) not in opcoes:
                raise CasaErro("Opções: %s" % ", ".join(opcoes or ["(o aparelho não informou)"]))
            return {c: str(valor)}
        raise CasaErro("Ação inválida")

    def comando(self, did, acao, valor=None):
        dev = self._dev(did)
        ordem = {"local": ["local"], "nuvem": ["nuvem"], "local+nuvem": ["local", "nuvem"]}[self.modo]
        ultimo = None
        for via in ordem:
            cods = self._traduzir(dev, acao, valor, via)
            try:
                if via == "local":
                    d = self._local(dev)
                    por_dp = {dev.por_codigo[c]["dp"]: v for c, v in cods.items() if c in dev.por_codigo}
                    r = d.set_multiple_values(por_dp) if len(por_dp) > 1 else d.set_value(*next(iter(por_dp.items())))
                    if isinstance(r, dict) and r.get("Error"):
                        raise CasaErro("sem resposta na rede", 504)
                else:
                    r = self._cloud().sendcommand(dev.id, {"commands": [{"code": c, "value": v} for c, v in cods.items()]})
                    if not isinstance(r, dict) or not r.get("success"):
                        raise CasaErro("a nuvem Tuya recusou o comando", 502)
                _cache["quando"] = 0.0
                lido = self._ler(dev)
                return {"ok": True, "via": via, "nome": dev.nome, "estado": lido.get("estado"), "online": lido.get("online")}
            except CasaErro as e:
                ultimo = e
            except Exception as e:
                ultimo = CasaErro("falha (%s)" % e.__class__.__name__, 502)
        raise CasaErro("%s: %s" % (dev.nome, ultimo.mensagem if ultimo else "falhou"), ultimo.status if ultimo else 502)


ADAPTADORES = {"tuya": AdaptadorTuya}


# =====================================================================
# API usada pelo main.py e pela Íris
# =====================================================================
def ler_cfg():
    return _ler_json(ARQUIVO) or {}


def _adaptador():
    cfg = ler_cfg()
    if cfg.get("habilitada") is not True:
        return None, "Casa inteligente não configurada (desligada). Veja o LEIA-ME, parte CASA INTELIGENTE."
    classe = ADAPTADORES.get(cfg.get("adaptador", "tuya"))
    if classe is None:
        return None, "Adaptador desconhecido em config/casa.json"
    a = classe(cfg)
    ok, motivo = a.disponivel()
    return (a, "") if ok else (None, motivo)


def estado(forcar=False):
    """Para a tela CASA e para a Íris. Nunca inclui chaves."""
    agora = time.time()
    with _trava:
        if not forcar and _cache["dados"] is not None and agora - _cache["quando"] < CACHE_S:
            return _cache["dados"]
    a, motivo = _adaptador()
    if a is None:
        dados = {"configurada": False, "motivo": motivo, "dispositivos": [], "adaptador": ler_cfg().get("adaptador", "tuya")}
    else:
        dados = {"configurada": True, "motivo": "", "adaptador": a.nome, "modo": getattr(a, "modo", None),
                 "dispositivos": a.dispositivos(), "lido_em": agora}
    with _trava:
        _cache.update(quando=agora, dados=dados)
    return dados


def achar(nome_ou_id):
    """Procura um aparelho por id ou nome (sem acentos/maiúsculas, parcial)."""
    import unicodedata

    def n(t):
        return "".join(c for c in unicodedata.normalize("NFD", str(t).lower()) if unicodedata.category(c) != "Mn").strip()
    a, motivo = _adaptador()
    if a is None:
        raise CasaErro(motivo, 503)
    alvo = n(nome_ou_id)
    devs = getattr(a, "devs", [])
    for d in devs:
        if d.id == nome_ou_id or n(d.nome) == alvo:
            return a, d
    parecidos = [d for d in devs if alvo and alvo in n(d.nome)]
    if len(parecidos) == 1:
        return a, parecidos[0]
    if parecidos:
        raise CasaErro("Mais de um aparelho com esse nome: %s" % ", ".join(d.nome for d in parecidos), 409)
    raise CasaErro("Não achei o aparelho '%s'" % nome_ou_id, 404)


def comando(nome_ou_id, acao, valor=None):
    if acao not in ACOES:
        raise CasaErro("Ação inválida (use: %s)" % ", ".join(ACOES))
    a, d = achar(nome_ou_id)
    return a.comando(d.id, acao, valor)


def importar_tinytuya(pasta, modo="local"):
    """Lê devices.json (+ snapshot.json e tinytuya.json, se existirem) gerados pelo
    `python -m tinytuya wizard` e grava config/casa.json. Devolve quantos aparelhos."""
    def ler(nome):
        try:
            with open(os.path.join(pasta, nome), encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            return None
    devs = ler("devices.json")
    if not isinstance(devs, list) or not devs:
        raise CasaErro("Não achei devices.json em %s (rode o assistente do tinytuya nessa pasta)" % pasta, 404)
    snap = ler("snapshot.json") or {}
    ips = {d.get("id"): d for d in (snap.get("devices") or []) if isinstance(d, dict)}
    saida = []
    for d in devs:
        if not isinstance(d, dict) or not d.get("id"):
            continue
        s = ips.get(d["id"], {})
        saida.append({"id": d["id"], "name": d.get("name") or d["id"], "key": d.get("key", ""),
                      "ip": d.get("ip") or s.get("ip") or "", "version": str(d.get("version") or s.get("ver") or s.get("version") or "3.3"),
                      "category": d.get("category", ""), "mapping": d.get("mapping") or {}})
    cfg = ler_cfg()
    cfg.update({"habilitada": True, "adaptador": "tuya", "modo": modo, "dispositivos": saida})
    tt = ler("tinytuya.json") or {}
    if tt.get("apiKey") and tt.get("apiSecret"):
        cfg["nuvem"] = {"regiao": tt.get("apiRegion", "us"), "api_key": tt["apiKey"], "api_secret": tt["apiSecret"]}
    _gravar_json(ARQUIVO, cfg)
    _cache["quando"] = 0.0
    return len(saida), sum(1 for d in saida if not d["ip"])



# =====================================================================
# v12.2 — aba CONECTORES: ligar a casa, procurar na rede, adicionar/editar/remover aparelho pelo painel
# =====================================================================
import ipaddress
import re as _re

VERSOES_TUYA = ("3.1", "3.2", "3.3", "3.4", "3.5")
TIPOS_MANUAIS = {   # categoria Tuya + mapa padrão dos DPs (o mais comum; aparelhos importados do assistente usam o mapa real)
    "luz": ("dj", {"20": {"code": "switch_led", "type": "Boolean"},
                   "22": {"code": "bright_value_v2", "type": "Integer", "values": {"min": 10, "max": 1000}},
                   "24": {"code": "colour_data_v2", "type": "Json"}}),
    "tomada": ("cz", {"1": {"code": "switch_1", "type": "Boolean"}}),
    "interruptor": ("kg", {"1": {"code": "switch_1", "type": "Boolean"}}),
}
_RE_ID = _re.compile(r"^[A-Za-z0-9]{10,40}$")
_RE_CHAVE = _re.compile(r"^[\x21-\x7e]{16,32}$")
_trava_cfg = threading.Lock()


def _ip_da_casa(ip):
    """Só IP da rede de casa (privado). Nada de internet."""
    try:
        a = ipaddress.ip_address(str(ip))
    except ValueError:
        return False
    return a.version == 4 and a.is_private and not a.is_loopback and not a.is_link_local


def tinytuya_versao():
    try:
        import tinytuya
        return str(getattr(tinytuya, "__version__", "?"))
    except Exception:
        return None


def _aparelho_publico(d):
    """Sem a chave local (nunca sai do PC)."""
    cat = str(d.get("category") or "")
    tipo = next((t for t, (c, _) in TIPOS_MANUAIS.items() if c == cat), None) or DispositivoTuya(d).tipo
    return {"id": str(d.get("id")), "nome": str(d.get("name") or d.get("id"))[:60], "ip": str(d.get("ip") or ""),
            "versao": str(d.get("version") or "3.3"), "tipo": tipo, "tem_chave": bool(d.get("key")),
            "origem": "manual" if d.get("manual") else "assistente"}


def conectores_estado():
    cfg = ler_cfg()
    return {"tinytuya": tinytuya_versao(), "habilitada": cfg.get("habilitada") is True, "modo": cfg.get("modo", "local"),
            "aparelhos": [_aparelho_publico(d) for d in cfg.get("dispositivos", []) if isinstance(d, dict) and d.get("id")],
            "arquivo": "config\\casa.json", "tipos": list(TIPOS_MANUAIS), "versoes": list(VERSOES_TUYA)}


def _salvar_cfg(cfg):
    _gravar_json(ARQUIVO, cfg)
    with _trava:
        _cache["quando"] = 0.0


def definir_habilitada(ligar):
    if not isinstance(ligar, bool):
        raise CasaErro("habilitada: true/false")
    with _trava_cfg:
        cfg = ler_cfg()
        cfg["habilitada"] = ligar
        cfg.setdefault("adaptador", "tuya")
        cfg.setdefault("modo", "local")
        cfg.setdefault("dispositivos", [])
        _salvar_cfg(cfg)
    return conectores_estado()


def salvar_aparelho(d):
    """Adiciona ou edita um aparelho (rede de casa). Chave em branco = mantém a guardada."""
    if not isinstance(d, dict):
        raise CasaErro("dados inválidos")
    did = str(d.get("id") or "").strip()
    nome = " ".join(str(d.get("nome") or "").split())[:40]
    ip = str(d.get("ip") or "").strip()
    chave = str(d.get("chave") or "")
    versao = str(d.get("versao") or "3.3")
    tipo = str(d.get("tipo") or "")
    if not _RE_ID.match(did):
        raise CasaErro("ID do aparelho inválido (letras e números, 10 a 40)")
    if not nome:
        raise CasaErro("Dê um nome (ex.: Luz da sala)")
    if not _ip_da_casa(ip):
        raise CasaErro("IP inválido: use o IP do aparelho na rede de casa (ex.: 192.168.0.50)")
    if versao not in VERSOES_TUYA:
        raise CasaErro("Versão do protocolo: " + ", ".join(VERSOES_TUYA))
    if chave and not _RE_CHAVE.match(chave):
        raise CasaErro("Chave local inválida (16 a 32 caracteres, sem espaço)")
    with _trava_cfg:
        cfg = ler_cfg()
        devs = [x for x in cfg.get("dispositivos", []) if isinstance(x, dict)]
        atual = next((x for x in devs if x.get("id") == did), None)
        if any(x is not atual and str(x.get("name", "")).lower() == nome.lower() for x in devs):
            raise CasaErro("Já existe um aparelho com esse nome")
        if atual is None:
            if not chave:
                raise CasaErro("Falta a chave local (local_key) do aparelho")
            if tipo not in TIPOS_MANUAIS:
                raise CasaErro("Tipo: " + ", ".join(TIPOS_MANUAIS))
            if len(devs) >= 60:
                raise CasaErro("No máximo 60 aparelhos")
            cat, mapa = TIPOS_MANUAIS[tipo]
            atual = {"id": did, "category": cat, "mapping": json.loads(json.dumps(mapa)), "manual": True}
            devs.append(atual)
            novo = True
        else:
            novo = False
            if tipo in TIPOS_MANUAIS and atual.get("manual"):
                atual["category"], atual["mapping"] = TIPOS_MANUAIS[tipo][0], json.loads(json.dumps(TIPOS_MANUAIS[tipo][1]))
        atual.update(name=nome, ip=ip, version=versao)
        if chave:
            atual["key"] = chave
        cfg.update(dispositivos=devs)
        cfg.setdefault("adaptador", "tuya")
        cfg.setdefault("modo", "local")
        if novo and "habilitada" not in cfg:
            cfg["habilitada"] = True
        _salvar_cfg(cfg)
    return novo, _aparelho_publico(atual)


def remover_aparelho(did):
    with _trava_cfg:
        cfg = ler_cfg()
        devs = [x for x in cfg.get("dispositivos", []) if isinstance(x, dict)]
        alvo = next((x for x in devs if x.get("id") == did), None)
        if alvo is None:
            raise CasaErro("Aparelho não encontrado", 404)
        cfg["dispositivos"] = [x for x in devs if x is not alvo]
        _salvar_cfg(cfg)
    return str(alvo.get("name") or did)


def varrer(segundos=12):
    """Procura aparelhos Tuya na rede de casa (broadcast UDP do tinytuya). Devolve id/IP/versão, nunca chave.
    Aparelho já cadastrado que mudou de IP (DHCP) é atualizado sozinho."""
    try:
        import tinytuya
    except Exception:
        raise CasaErro("O pacote tinytuya não está instalado no PC (veja o LEIA-ME: pip install tinytuya)", 503)
    import inspect
    kw = {"verbose": False, "maxretry": int(segundos), "color": False, "poll": False, "byID": True}
    aceita = inspect.signature(tinytuya.deviceScan).parameters
    achados = tinytuya.deviceScan(**{k: v for k, v in kw.items() if k in aceita}) or {}
    cfg = ler_cfg()
    devs = {x.get("id"): x for x in cfg.get("dispositivos", []) if isinstance(x, dict)}
    saida, mudou = [], []
    for chave_, a in (achados.items() if isinstance(achados, dict) else []):
        if not isinstance(a, dict):
            continue
        did = str(a.get("gwId") or a.get("id") or chave_)
        ip = str(a.get("ip") or "")
        if not _RE_ID.match(did) or not _ip_da_casa(ip):
            continue
        ver = str(a.get("version") or a.get("ver") or "3.3")
        conhecido = devs.get(did)
        if conhecido is not None and ip and conhecido.get("ip") != ip:
            mudou.append((str(conhecido.get("name") or did), conhecido.get("ip"), ip))
            conhecido["ip"] = ip
        saida.append({"id": did, "ip": ip, "versao": ver if ver in VERSOES_TUYA else "3.3",
                      "ja_adicionado": conhecido is not None, "nome": str((conhecido or {}).get("name") or "")[:60],
                      "produto": str(a.get("productKey") or "")[:40]})
    if mudou:
        with _trava_cfg:
            atual = ler_cfg()
            for x in atual.get("dispositivos", []):
                if isinstance(x, dict) and x.get("id") in devs and devs[x["id"]].get("ip"):
                    x["ip"] = devs[x["id"]]["ip"]
            _salvar_cfg(atual)
    saida.sort(key=lambda x: (x["ja_adicionado"], x["ip"]))
    return saida, mudou


def testar(did):
    """Lê o estado DE VERDADE do aparelho agora (online/offline). Nada simulado."""
    a, motivo = _adaptador()
    if a is None:
        raise CasaErro(motivo, 503)
    dev = next((d for d in getattr(a, "devs", []) if d.id == did), None)
    if dev is None:
        raise CasaErro("Aparelho não encontrado", 404)
    t0 = time.time()
    try:
        est = a._ler(dev)
    except CasaErro as e:
        return {"id": did, "nome": dev.nome, "online": False, "motivo": e.mensagem, "ms": int((time.time() - t0) * 1000)}
    except Exception as e:
        return {"id": did, "nome": dev.nome, "online": False, "motivo": "sem resposta (%s)" % e.__class__.__name__,
                "ms": int((time.time() - t0) * 1000)}
    ok = isinstance(est, dict) and est.get("online") is not False
    return {"id": did, "nome": dev.nome, "online": bool(ok), "estado": (est or {}).get("estado") if isinstance(est, dict) else None,
            "motivo": "" if ok else str((est or {}).get("motivo") or "sem resposta"), "ms": int((time.time() - t0) * 1000)}

if __name__ == "__main__":     # python -m server.casa importar <pasta> [local|nuvem|local+nuvem]
    import sys
    if len(sys.argv) >= 3 and sys.argv[1] == "importar":
        try:
            n, sem_ip = importar_tinytuya(sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else "local")
        except CasaErro as e:
            print("ERRO:", e.mensagem)
            sys.exit(1)
        print("ok: %d aparelho(s) importado(s) para config\\casa.json" % n)
        if sem_ip:
            print("atenção: %d sem IP (só funcionam pela nuvem). Rode o assistente de novo e responda Y para procurar na rede." % sem_ip)
    else:
        print("uso: python -m server.casa importar <pasta-do-tinytuya> [local|nuvem|local+nuvem]")
