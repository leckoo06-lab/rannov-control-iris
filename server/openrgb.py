"""v6: cliente mínimo do OpenRGB SDK (somente 127.0.0.1). Sem dependências.

O OpenRGB precisa estar aberto com "SDK Server" ligado (aba SDK Server > Start Server,
porta 6742). Protocolo: cabeçalho 'ORGB' + dev_idx + packet_id + tamanho (uint32 LE).
Negociamos no máximo a versão 3 do protocolo (formato estável, sem "segments").
"""
import os
import re
import socket
import struct
import threading

from server.plataforma import SIMULAR

HOST = "127.0.0.1"                 # fixo: nunca conecta em outra máquina
PORTA = 6742
TEMPO = 1.5
VERSAO_MAX = 3

P_CONTAGEM, P_DADOS, P_VERSAO, P_NOME = 0, 1, 40, 50
P_LEDS, P_CUSTOM, P_MODO = 1050, 1100, 1101
TIPOS = {0: "Placa-mãe", 1: "Memória", 2: "Placa de vídeo", 3: "Water cooler", 4: "Fita de LED", 5: "Teclado",
         6: "Mouse", 7: "Mousepad", 8: "Headset", 9: "Suporte de headset", 10: "Controle", 11: "Lâmpada",
         12: "Caixa de som", 13: "Virtual", 14: "Armazenamento", 15: "Gabinete", 16: "Microfone",
         17: "Acessório", 18: "Teclado numérico"}
RE_COR = re.compile(r"^#[0-9a-fA-F]{6}$")
_trava = threading.Lock()


class ErroRGB(Exception):
    def __init__(self, status, mensagem):
        super().__init__(mensagem)
        self.status = status
        self.mensagem = mensagem


def _porta():
    p = os.environ.get("RANNOV_OPENRGB_PORTA") if SIMULAR else None      # só em teste
    return int(p) if p and p.isdigit() else PORTA


class _Leitor:
    def __init__(self, dados):
        self.d, self.i = dados, 0

    def _un(self, fmt):
        v = struct.unpack_from("<" + fmt, self.d, self.i)
        self.i += struct.calcsize("<" + fmt)
        return v[0]

    def u16(self):
        return self._un("H")

    def u32(self):
        return self._un("I")

    def i32(self):
        return self._un("i")

    def texto(self):
        n = self.u16()
        t = self.d[self.i:self.i + n]
        self.i += n
        return t.split(b"\x00", 1)[0].decode("utf-8", "replace")

    def cores(self):
        n = self.u16()
        saida = []
        for _ in range(n):
            r, g, b, _x = struct.unpack_from("<4B", self.d, self.i)
            self.i += 4
            saida.append((r, g, b))
        return saida


def interpretar_controlador(dados, versao):
    """Formato do RGBController::GetDeviceDescription (protocolo 0..3)."""
    L = _Leitor(dados)
    L.u32()                                    # data_size
    tipo = L.i32()
    nome = L.texto()
    vendedor = L.texto() if versao >= 1 else ""
    L.texto()                                  # descrição
    L.texto()                                  # versão
    L.texto()                                  # serial
    L.texto()                                  # local
    n_modos = L.u16()
    ativo = L.i32()
    modos = []
    for idx in range(n_modos):
        ini = L.i
        m_nome = L.texto()
        L.i32()                                # value
        flags = L.u32()
        L.u32()
        L.u32()                                # speed min/max
        if versao >= 3:
            L.u32()
            L.u32()                            # brightness min/max
        L.u32()
        L.u32()                                # colors min/max
        L.u32()                                # speed
        if versao >= 3:
            L.u32()                            # brightness
        L.u32()                                # direction
        modo_cor = L.u32()
        L.cores()
        modos.append({"indice": idx, "nome": m_nome[:32], "flags": flags, "modo_cor": modo_cor, "_bruto": dados[ini:L.i]})
    n_zonas = L.u16()
    zonas = []
    for _ in range(n_zonas):
        z_nome = L.texto()
        L.i32()
        L.u32()
        L.u32()
        z_leds = L.u32()
        tam_matriz = L.u16()
        if tam_matriz:
            L.i += tam_matriz
        zonas.append({"nome": z_nome[:32], "leds": z_leds})
    n_leds = L.u16()
    for _ in range(n_leds):
        L.texto()
        L.u32()
    cores = L.cores()
    return {"tipo": TIPOS.get(tipo, "Dispositivo"), "nome": (nome or "?")[:48], "fabricante": vendedor[:32],
            "modo_ativo": ativo, "modos": modos, "zonas": zonas, "leds": n_leds,
            "cor": "#%02x%02x%02x" % cores[0] if cores else None}


class _Conexao:
    def __init__(self):
        self.s = socket.create_connection((HOST, _porta()), timeout=TEMPO)
        self.versao = 0
        try:
            self.enviar(P_VERSAO, struct.pack("<I", VERSAO_MAX))
            _, dados = self.receber(P_VERSAO)
            self.versao = min(VERSAO_MAX, struct.unpack("<I", dados[:4])[0])
        except socket.timeout:
            self.versao = 0                     # servidor muito antigo: não responde a versão
        self.enviar(P_NOME, b"Rannov Control\x00")

    def enviar(self, pid, dados=b"", dev=0):
        self.s.sendall(b"ORGB" + struct.pack("<III", dev, pid, len(dados)) + dados)

    def _exato(self, n):
        buf = b""
        while len(buf) < n:
            parte = self.s.recv(n - len(buf))
            if not parte:
                raise ConnectionError("OpenRGB fechou a conexão")
            buf += parte
        return buf

    def receber(self, esperado):
        for _ in range(16):
            cab = self._exato(16)
            if cab[:4] != b"ORGB":
                raise ConnectionError("Resposta inválida do OpenRGB")
            dev, pid, tam = struct.unpack("<III", cab[4:])
            if tam > 4 * 1024 * 1024:
                raise ConnectionError("Resposta grande demais")
            dados = self._exato(tam)
            if pid == esperado:
                return dev, dados
        raise ConnectionError("OpenRGB não respondeu o esperado")

    def contagem(self):
        self.enviar(P_CONTAGEM)
        return struct.unpack("<I", self.receber(P_CONTAGEM)[1][:4])[0]

    def controlador(self, idx):
        self.enviar(P_DADOS, struct.pack("<I", self.versao) if self.versao else b"", dev=idx)
        return interpretar_controlador(self.receber(P_DADOS)[1], self.versao)

    def fechar(self):
        try:
            self.s.close()
        except OSError:
            pass


def _conectar():
    try:
        return _Conexao()
    except (OSError, ConnectionError, struct.error):
        return None


MOTIVO_SEM = ("OpenRGB não encontrado em 127.0.0.1:%d. Abra o OpenRGB e ligue o SDK Server "
              "(aba \"SDK Server\" > \"Start Server\").")


def estado():
    with _trava:
        c = _conectar()
        if c is None:
            return {"disponivel": False, "motivo": MOTIVO_SEM % _porta(), "dispositivos": []}
        try:
            n = min(c.contagem(), 64)
            disp = []
            for i in range(n):
                d = c.controlador(i)
                disp.append({"indice": i, "nome": d["nome"], "tipo": d["tipo"], "fabricante": d["fabricante"],
                             "leds": d["leds"], "cor": d["cor"], "modo_ativo": d["modo_ativo"],
                             "modos": [{"indice": m["indice"], "nome": m["nome"]} for m in d["modos"]][:24]})
            return {"disponivel": True, "motivo": None, "dispositivos": disp, "protocolo": c.versao}
        except (OSError, ConnectionError, struct.error) as e:
            return {"disponivel": False, "motivo": "Falha ao ler o OpenRGB: %s" % e.__class__.__name__, "dispositivos": []}
        finally:
            c.fechar()


def _com_dispositivo(indice, acao):
    if isinstance(indice, bool) or not isinstance(indice, int) or not 0 <= indice < 64:
        raise ErroRGB(400, "Dispositivo inválido")
    with _trava:
        c = _conectar()
        if c is None:
            raise ErroRGB(503, MOTIVO_SEM % _porta())
        try:
            if indice >= c.contagem():
                raise ErroRGB(404, "Esse dispositivo não existe mais no OpenRGB")
            d = c.controlador(indice)
            return acao(c, d)
        except (OSError, ConnectionError, struct.error) as e:
            raise ErroRGB(502, "Falha ao falar com o OpenRGB: %s" % e.__class__.__name__)
        finally:
            c.fechar()


def _pintar(c, indice, d, rgb):
    n = d["leds"]
    if n <= 0:
        raise ErroRGB(422, "Esse dispositivo não tem LEDs controláveis")
    c.enviar(P_CUSTOM, dev=indice)                          # modo "Direct/Custom"
    cores = struct.pack("<%dB" % (4 * n), *([rgb[0], rgb[1], rgb[2], 0] * n))
    corpo = struct.pack("<H", n) + cores
    c.enviar(P_LEDS, struct.pack("<I", 4 + len(corpo)) + corpo, dev=indice)


def cor(indice, hexcor, brilho=100):
    """Cor sólida em todos os LEDs. Brilho 0–100 escala a cor (o SDK não tem brilho global)."""
    if not isinstance(hexcor, str) or not RE_COR.match(hexcor):
        raise ErroRGB(400, "Cor deve ser #rrggbb")
    if isinstance(brilho, bool) or not isinstance(brilho, (int, float)) or not 0 <= brilho <= 100:
        raise ErroRGB(400, "Brilho deve ser de 0 a 100")
    base = [int(hexcor[i:i + 2], 16) for i in (1, 3, 5)]
    rgb = [int(round(v * brilho / 100.0)) for v in base]

    def acao(c, d):
        _pintar(c, indice, d, rgb)
        return d["nome"]
    return _com_dispositivo(indice, acao)


def desligar(indice):
    def acao(c, d):
        _pintar(c, indice, d, (0, 0, 0))
        return d["nome"]
    return _com_dispositivo(indice, acao)


def modo(indice, modo_idx):
    if isinstance(modo_idx, bool) or not isinstance(modo_idx, int) or modo_idx < 0:
        raise ErroRGB(400, "Modo inválido")

    def acao(c, d):
        if modo_idx >= len(d["modos"]):
            raise ErroRGB(404, "Esse modo não existe nesse dispositivo")
        m = d["modos"][modo_idx]
        corpo = struct.pack("<i", modo_idx) + m["_bruto"]          # reenvia o modo como o OpenRGB descreveu
        c.enviar(P_MODO, struct.pack("<I", 4 + len(corpo)) + corpo, dev=indice)
        return "%s → %s" % (d["nome"], m["nome"])
    return _com_dispositivo(indice, acao)
