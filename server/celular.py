# v13.7 — CONECTAR O CELULAR + CELULAR COMO MOUSE.
# - enderecos(): os endereços em que o painel responde na rede de casa (IP atual + nome luther.local).
# - convites: link de uso único (10 min) que entra sem digitar senha — vira QR code no painel.
# - mouse: o celular manda movimentos por WebSocket e aqui viram SendInput do Windows.
import ctypes
import io
import secrets
import socket
import subprocess
import time

import segno

PORTA = 8765
VALIDADE_CONVITE = 10 * 60
_convites = {}   # codigo -> expira_em


# ------------------------------------------------------------------ endereços
def _ips_da_rede():
    ips = []
    try:
        saida = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             "Get-NetIPAddress -AddressFamily IPv4 | Where-Object { $_.InterfaceAlias -notmatch 'Nord|Loopback|vEthernet|VPN|Tailscale' -and $_.IPAddress -notmatch '^(127|169\\.254)' } | ForEach-Object { $_.IPAddress }"],
            capture_output=True, text=True, timeout=8, creationflags=0x08000000)
        ips = [l.strip() for l in saida.stdout.splitlines() if l.strip()]
    except Exception:
        pass
    if not ips:
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.connect(("192.168.0.1", 9))
            ips = [s.getsockname()[0]]
            s.close()
        except OSError:
            pass
    # rede de casa primeiro (192.168 / 10 / 172)
    return sorted(set(ips), key=lambda ip: (not ip.startswith("192.168."), ip))


_cache = {"quando": 0, "ips": []}


def enderecos():
    if time.time() - _cache["quando"] > 30:
        _cache["ips"] = _ips_da_rede()
        _cache["quando"] = time.time()
    lista = [f"http://{ip}:{PORTA}" for ip in _cache["ips"]]
    lista.append(f"http://{socket.gethostname().lower()}.local:{PORTA}")
    return lista


def qr_svg(texto):
    buf = io.BytesIO()
    segno.make(texto, error="m").save(buf, kind="svg", scale=6, border=2, dark="#0b1520", light="#ffffff",
                                      xmldecl=False, svgns=True)
    return buf.getvalue().decode("utf-8")


# ------------------------------------------------------------------ convites
def novo_convite():
    agora = time.time()
    for c, exp in list(_convites.items()):
        if exp < agora:
            _convites.pop(c, None)
    codigo = secrets.token_urlsafe(18)
    _convites[codigo] = agora + VALIDADE_CONVITE
    return codigo


def usar_convite(codigo):
    exp = _convites.pop(codigo or "", None)
    return bool(exp and exp >= time.time())


def pacote_conectar(destino="/"):
    base = enderecos()
    principal = base[0]
    codigo = novo_convite()
    link = f"{principal}/entrar?c={codigo}&ir={destino}"
    return {
        "principal": principal,
        "enderecos": base,
        "link_convite": link,
        "qr_convite": qr_svg(link),
        "qr_endereco": qr_svg(principal),
        "validade_min": VALIDADE_CONVITE // 60,
        "seguro": _https["ligado"],
        "mouse_seguro": principal + "/mouse",
        "mouse_https": endereco_seguro(principal) + "/mouse" if _https["ligado"] else "",
        "certificado": principal + "/certificado",
        "qr_certificado": qr_svg(principal + "/certificado"),
    }


# ------------------------------------------------------------------ mouse (SendInput)
class _MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", ctypes.c_long), ("dy", ctypes.c_long), ("mouseData", ctypes.c_ulong),
                ("dwFlags", ctypes.c_ulong), ("time", ctypes.c_ulong), ("dwExtraInfo", ctypes.c_size_t)]


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", ctypes.c_ushort), ("wScan", ctypes.c_ushort), ("dwFlags", ctypes.c_ulong),
                ("time", ctypes.c_ulong), ("dwExtraInfo", ctypes.c_size_t)]


class _UNIAO(ctypes.Union):
    _fields_ = [("mi", _MOUSEINPUT), ("ki", _KEYBDINPUT), ("pad", ctypes.c_byte * 32)]


class _INPUT(ctypes.Structure):
    _fields_ = [("type", ctypes.c_ulong), ("u", _UNIAO)]


_MOVE, _LDOWN, _LUP, _RDOWN, _RUP, _MDOWN, _MUP, _WHEEL, _HWHEEL = (
    0x1, 0x2, 0x4, 0x8, 0x10, 0x20, 0x40, 0x800, 0x1000)
_KEYUP, _UNICODE = 0x2, 0x4
_SendInput = ctypes.windll.user32.SendInput


def _mouse(flags, dx=0, dy=0, dado=0):
    i = _INPUT(type=0)
    i.u.mi = _MOUSEINPUT(int(dx), int(dy), ctypes.c_ulong(int(dado) & 0xFFFFFFFF).value, flags, 0, 0)
    _SendInput(1, ctypes.byref(i), ctypes.sizeof(_INPUT))


def _tecla_vk(vk):
    for f in (0, _KEYUP):
        i = _INPUT(type=1)
        i.u.ki = _KEYBDINPUT(vk, 0, f, 0, 0)
        _SendInput(1, ctypes.byref(i), ctypes.sizeof(_INPUT))


def _texto(t):
    for ch in t[:500]:
        cod = ord(ch)
        if cod > 0xFFFF:
            continue
        for f in (_UNICODE, _UNICODE | _KEYUP):
            i = _INPUT(type=1)
            i.u.ki = _KEYBDINPUT(0, cod, f, 0, 0)
            _SendInput(1, ctypes.byref(i), ctypes.sizeof(_INPUT))


_TECLAS = {"enter": 0x0D, "apagar": 0x08, "esc": 0x1B, "tab": 0x09, "espaco": 0x20,
           "cima": 0x26, "baixo": 0x28, "esquerda": 0x25, "direita": 0x27,
           "volume_mais": 0xAF, "volume_menos": 0xAE, "mudo": 0xAD, "play": 0xB3}
_BOTOES = {"esq": (_LDOWN, _LUP), "dir": (_RDOWN, _RUP), "meio": (_MDOWN, _MUP)}


def comando(msg):
    """Executa uma mensagem vinda do celular. Formato curto para ser rápido:
    {"m":[dx,dy]} mover · {"c":"esq"|"dir"|"meio"} clique · {"d":"esq"}/{"u":"esq"} segurar/soltar
    {"r":[dx,dy]} rolar · {"t":"texto"} digitar · {"k":"enter"} tecla."""
    if "m" in msg:
        dx, dy = msg["m"]
        dx, dy = max(-400, min(400, float(dx))), max(-400, min(400, float(dy)))
        _mouse(_MOVE, round(dx), round(dy))
    elif "c" in msg and msg["c"] in _BOTOES:
        a, b = _BOTOES[msg["c"]]
        _mouse(a); _mouse(b)
        if msg.get("duplo"):
            _mouse(a); _mouse(b)
    elif "d" in msg and msg["d"] in _BOTOES:
        _mouse(_BOTOES[msg["d"]][0])
    elif "u" in msg and msg["u"] in _BOTOES:
        _mouse(_BOTOES[msg["u"]][1])
    elif "r" in msg:
        dx, dy = msg["r"]
        if dy:
            _mouse(_WHEEL, dado=max(-1200, min(1200, int(-float(dy) * 4))))
        if dx:
            _mouse(_HWHEEL, dado=max(-1200, min(1200, int(float(dx) * 4))))
    elif "t" in msg and isinstance(msg["t"], str):
        _texto(msg["t"])
    elif "k" in msg and msg["k"] in _TECLAS:
        _tecla_vk(_TECLAS[msg["k"]])


# ------------------------------------------------------------------ v13.8: endereço seguro (https) + ditado
# O celular só libera o microfone para página "segura" (https). Abrimos uma 2ª porta, 8443, com certificado
# próprio deste PC (gerado aqui, sem serviço externo). Na 1ª vez o celular avisa "conexão não particular":
# toque em Avançado -> Continuar. O cookie de login vale nas duas portas.
import os
import threading

PORTA_SEGURA = 8443
_RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_PASTA_CERT = os.path.join(_RAIZ, "dados", "https")
_CERT, _CHAVE = os.path.join(_PASTA_CERT, "cert.pem"), os.path.join(_PASTA_CERT, "chave.pem")


_CA, _CA_CHAVE = os.path.join(_PASTA_CERT, "ca.pem"), os.path.join(_PASTA_CERT, "ca-chave.pem")


def _garantir_ca():
    """v13.10: AUTORIDADE própria "RANNOV CONTROL". O celular instala ela UMA vez (perfil no iPhone,
    certificado CA no Android) e passa a confiar no https do PC sem aviso. A chave nunca sai do PC."""
    import datetime
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID
    if os.path.exists(_CA) and os.path.exists(_CA_CHAVE):
        with open(_CA, "rb") as f:
            ca = x509.load_pem_x509_certificate(f.read())
        with open(_CA_CHAVE, "rb") as f:
            chave = serialization.load_pem_private_key(f.read(), None)
        return ca, chave
    chave = ec.generate_private_key(ec.SECP256R1())
    nome = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "RANNOV CONTROL (PC %s)" % socket.gethostname()),
                      x509.NameAttribute(NameOID.ORGANIZATION_NAME, "RANNOV CONTROL")])
    agora = datetime.datetime.now(datetime.timezone.utc)
    ca = (x509.CertificateBuilder().subject_name(nome).issuer_name(nome).public_key(chave.public_key())
          .serial_number(x509.random_serial_number()).not_valid_before(agora - datetime.timedelta(days=1))
          .not_valid_after(agora + datetime.timedelta(days=3650))
          .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
          .add_extension(x509.KeyUsage(digital_signature=True, key_cert_sign=True, crl_sign=True, content_commitment=False,
                                       key_encipherment=False, data_encipherment=False, key_agreement=False,
                                       encipher_only=False, decipher_only=False), critical=True)
          .add_extension(x509.SubjectKeyIdentifier.from_public_key(chave.public_key()), critical=False)
          .sign(chave, hashes.SHA256()))
    os.makedirs(_PASTA_CERT, exist_ok=True)
    with open(_CA_CHAVE, "wb") as f:
        f.write(chave.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                    serialization.NoEncryption()))
    with open(_CA, "wb") as f:
        f.write(ca.public_bytes(serialization.Encoding.PEM))
    return ca, chave


def _gerar_certificado(ips):
    """Certificado do servidor assinado pela autoridade RANNOV (regras do iPhone: até 825 dias, SAN, serverAuth)."""
    import datetime
    import ipaddress
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID, ExtendedKeyUsageOID
    ca, ca_chave = _garantir_ca()
    chave = ec.generate_private_key(ec.SECP256R1())
    host = socket.gethostname().lower()
    alt = [x509.DNSName(host + ".local"), x509.DNSName(host), x509.DNSName("localhost"),
           x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]
    alt += [x509.IPAddress(ipaddress.ip_address(ip)) for ip in ips]
    agora = datetime.datetime.now(datetime.timezone.utc)
    cert = (x509.CertificateBuilder()
            .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, host + ".local")]))
            .issuer_name(ca.subject).public_key(chave.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(agora - datetime.timedelta(days=1))
            .not_valid_after(agora + datetime.timedelta(days=800))
            .add_extension(x509.SubjectAlternativeName(alt), critical=False)
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
            .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_chave.public_key()), critical=False)
            .sign(ca_chave, hashes.SHA256()))
    with open(_CHAVE, "wb") as f:
        f.write(chave.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                    serialization.NoEncryption()))
    with open(_CERT, "wb") as f:      # cadeia: servidor + autoridade
        f.write(cert.public_bytes(serialization.Encoding.PEM) + ca.public_bytes(serialization.Encoding.PEM))
    with open(os.path.join(_PASTA_CERT, "ips.txt"), "w") as f:
        f.write(",".join(sorted(ips)))


def _certificado_em_dia(ips):
    try:
        with open(os.path.join(_PASTA_CERT, "ips.txt")) as f:
            antes = set(filter(None, f.read().split(",")))
        with open(_CERT, "rb") as f:
            assinado_pela_ca = f.read().count(b"BEGIN CERTIFICATE") >= 2
        return os.path.exists(_CHAVE) and os.path.exists(_CA) and assinado_pela_ca and set(ips) <= antes
    except OSError:
        return False


def ca_der():
    from cryptography.hazmat.primitives import serialization
    ca, _ = _garantir_ca()
    return ca.public_bytes(serialization.Encoding.DER)


def perfil_iphone():
    """Perfil .mobileconfig (iPhone/iPad) que só contém a autoridade RANNOV (nenhuma outra configuração)."""
    import base64
    import uuid
    der = base64.b64encode(ca_der()).decode()
    u1 = str(uuid.uuid5(uuid.NAMESPACE_DNS, "ca.rannov." + socket.gethostname())).upper()
    u2 = str(uuid.uuid5(uuid.NAMESPACE_DNS, "perfil.rannov." + socket.gethostname())).upper()
    return ("""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>PayloadContent</key><array><dict>
<key>PayloadCertificateFileName</key><string>rannov-control.cer</string>
<key>PayloadContent</key><data>%s</data>
<key>PayloadDisplayName</key><string>RANNOV CONTROL (seu PC)</string>
<key>PayloadIdentifier</key><string>rannov.control.ca</string>
<key>PayloadType</key><string>com.apple.security.root</string>
<key>PayloadUUID</key><string>%s</string><key>PayloadVersion</key><integer>1</integer>
</dict></array>
<key>PayloadDescription</key><string>Deixa o celular confiar no painel do seu PC (mouse, microfone, copiar e colar) sem o aviso de site nao confiavel.</string>
<key>PayloadDisplayName</key><string>RANNOV CONTROL</string>
<key>PayloadIdentifier</key><string>rannov.control.perfil</string>
<key>PayloadRemovalDisallowed</key><false/>
<key>PayloadType</key><string>Configuration</string>
<key>PayloadUUID</key><string>%s</string><key>PayloadVersion</key><integer>1</integer>
</dict></plist>
""" % (der, u1, u2)).encode("utf-8")


_https = {"ligado": False, "erro": ""}


def iniciar_https(app):
    """Sobe a porta 8443 (https) no MESMO processo, com o mesmo app (mesmas sessões). Sem lifespan: o
    servidor principal (8765) é quem liga telemetria, escuta etc."""
    def _rodar():
        try:
            import uvicorn
            ips = _ips_da_rede()
            if not _certificado_em_dia(ips):
                _gerar_certificado(ips)
            cfg = uvicorn.Config(app, host="0.0.0.0", port=PORTA_SEGURA, ssl_certfile=_CERT, ssl_keyfile=_CHAVE,
                                 lifespan="off", log_level="warning", ws="websockets")
            _https["ligado"] = True
            uvicorn.Server(cfg).run()
        except Exception as e:
            _https["erro"] = "%s: %s" % (e.__class__.__name__, e)
        _https["ligado"] = False
    threading.Thread(target=_rodar, name="https-celular", daemon=True).start()


def endereco_seguro(principal):
    """http://IP:8765 -> https://IP:8443"""
    return principal.replace("http://", "https://").replace(":%d" % PORTA, ":%d" % PORTA_SEGURA)


# Ditado: o áudio gravado no celular vira texto aqui (Whisper local, no PROCESSADOR — não pesa a placa de
# vídeo, funciona até no MODO LEVE). Carrega na 1ª vez e se solta depois de 5 min sem uso.
_whisper = {"modelo": None, "usado": 0.0}
_trava_ditado = threading.Lock()


def _modelo():
    if _whisper["modelo"] is None:
        from faster_whisper import WhisperModel
        _whisper["modelo"] = WhisperModel(os.path.join(_RAIZ, "modelos", "whisper-small"), device="cpu",
                                          compute_type="int8", cpu_threads=4)

        def _soltar():
            while True:
                time.sleep(30)
                if time.time() - _whisper["usado"] > 300:
                    with _trava_ditado:
                        _whisper["modelo"] = None
                    return
        threading.Thread(target=_soltar, daemon=True).start()
    _whisper["usado"] = time.time()
    return _whisper["modelo"]


def _decodificar(caminho):
    """Qualquer áudio do celular (webm/opus do Android, mp4/aac do iPhone, wav) -> float32 16 kHz mono."""
    import av
    import numpy as np
    partes = []
    with av.open(caminho, mode="r") as cont:
        conv = av.AudioResampler(format="s16", layout="mono", rate=16000)
        for quadro in cont.decode(audio=0):
            for q in conv.resample(quadro) or []:
                partes.append(q.to_ndarray().reshape(-1))
        for q in conv.resample(None) or []:
            partes.append(q.to_ndarray().reshape(-1))
    if not partes:
        return np.zeros(0, dtype=np.float32)
    return np.concatenate(partes).astype(np.float32) / 32768.0


def ditado(dados, digitar=True, enter=False):
    import tempfile
    with tempfile.NamedTemporaryFile(delete=False, suffix=".audio") as f:
        f.write(dados)
        caminho = f.name
    try:
        audio = _decodificar(caminho)
    finally:
        try:
            os.remove(caminho)
        except OSError:
            pass
    if len(audio) < 16000 * 0.3:
        return ""
    with _trava_ditado:
        segs, _ = _modelo().transcribe(audio, language="pt", beam_size=1, vad_filter=True,
                                       condition_on_previous_text=False)
        texto = " ".join(s.text.strip() for s in segs).strip()
        _whisper["usado"] = time.time()
    if texto and digitar:
        _texto(texto)
        if enter:
            _tecla_vk(_TECLAS["enter"])
    return texto
