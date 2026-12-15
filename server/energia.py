"""Ações de energia com proteção em camadas.

1. Desligadas por padrão: só funcionam com "energia_habilitada": true em
   config/painel.json (editado no próprio PC).
2. O navegador pede um nonce de uso único (válido por 30 s, preso à sessão e
   à ação) e só então pede a execução — depois de segurar o botão.
3. Desligar/reiniciar/suspender esperam `energia_atraso_segundos` e podem
   ser canceladas nesse intervalo. Bloquear a tela é imediato.
"""
import secrets
import threading
import time

from server.configuracao import ler_painel
from server.plataforma import E_WINDOWS, SIMULAR, executar
from server.registro import registrar

ACOES = {
    "bloquear":  {"nome": "Bloquear tela", "atraso": False},
    "suspender": {"nome": "Suspender",     "atraso": True},
    "reiniciar": {"nome": "Reiniciar",     "atraso": True},
    "desligar":  {"nome": "Desligar",      "atraso": True},
}
VALIDADE_NONCE = 30

_trava = threading.Lock()
_nonces = {}          # nonce -> (acao, sessao, expira_em)
_pendente = None      # {"acao","executa_em","timer"}
_executadas = []      # só para testes (RANNOV_SIMULAR)


class ErroEnergia(Exception):
    def __init__(self, status, mensagem):
        super().__init__(mensagem)
        self.status = status
        self.mensagem = mensagem


def _limpar_expirados(agora):
    for n in [n for n, (_, _, exp) in _nonces.items() if exp < agora]:
        _nonces.pop(n, None)


def estado():
    cfg = ler_painel()
    with _trava:
        p = _pendente
        pend = None
        if p:
            pend = {"acao": p["acao"], "nome": ACOES[p["acao"]]["nome"], "restante_s": max(0, round(p["executa_em"] - time.time(), 1))}
    return {
        "habilitada": cfg["energia_habilitada"],
        "atraso_segundos": cfg["energia_atraso_segundos"],
        "suportada": E_WINDOWS or SIMULAR,
        "acoes": [{"id": k, "nome": v["nome"], "com_atraso": v["atraso"]} for k, v in ACOES.items()],
        "pendente": pend,
    }


def _exigir_habilitada():
    if not ler_painel()["energia_habilitada"]:
        raise ErroEnergia(403, "Ações de energia desativadas. Ative em config/painel.json no PC.")
    if not (E_WINDOWS or SIMULAR):
        raise ErroEnergia(501, "Ações de energia só funcionam no Windows.")


def gerar_nonce(acao, sessao):
    _exigir_habilitada()
    if acao not in ACOES:
        raise ErroEnergia(400, "Ação desconhecida")
    agora = time.time()
    with _trava:
        _limpar_expirados(agora)
        if _pendente:
            raise ErroEnergia(409, "Já existe uma ação agendada. Cancele antes.")
        # no máximo 5 nonces ativos por sessão
        da_sessao = [n for n, (_, s, _) in _nonces.items() if s == sessao]
        for n in da_sessao[:-4]:
            _nonces.pop(n, None)
        nonce = secrets.token_urlsafe(24)
        _nonces[nonce] = (acao, sessao, agora + VALIDADE_NONCE)
    return {"nonce": nonce, "validade_s": VALIDADE_NONCE}


def _comando(acao):
    if acao == "bloquear":
        return ["rundll32.exe", "user32.dll,LockWorkStation"]
    if acao == "reiniciar":
        return ["shutdown", "/r", "/t", "0"]
    if acao == "desligar":
        return ["shutdown", "/s", "/t", "0"]
    return None   # suspender: via API do Windows


def _privilegio_desligar():
    """Liga o privilégio SeShutdownPrivilege do próprio processo (exigido por SetSuspendState)."""
    import ctypes
    from ctypes import wintypes

    class LUID(ctypes.Structure):
        _fields_ = [("LowPart", wintypes.DWORD), ("HighPart", wintypes.LONG)]

    class LUID_AND_ATTRIBUTES(ctypes.Structure):
        _fields_ = [("Luid", LUID), ("Attributes", wintypes.DWORD)]

    class TOKEN_PRIVILEGES(ctypes.Structure):
        _fields_ = [("PrivilegeCount", wintypes.DWORD), ("Privileges", LUID_AND_ATTRIBUTES * 1)]

    advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    advapi32.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
    advapi32.LookupPrivilegeValueW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR, ctypes.POINTER(LUID)]
    advapi32.AdjustTokenPrivileges.argtypes = [wintypes.HANDLE, wintypes.BOOL, ctypes.POINTER(TOKEN_PRIVILEGES),
                                               wintypes.DWORD, ctypes.c_void_p, ctypes.c_void_p]
    token = wintypes.HANDLE()
    if not advapi32.OpenProcessToken(kernel32.GetCurrentProcess(), 0x0020 | 0x0008, ctypes.byref(token)):
        return False
    try:
        luid = LUID()
        if not advapi32.LookupPrivilegeValueW(None, "SeShutdownPrivilege", ctypes.byref(luid)):
            return False
        tp = TOKEN_PRIVILEGES(1, (LUID_AND_ATTRIBUTES * 1)(LUID_AND_ATTRIBUTES(luid, 0x00000002)))
        ctypes.set_last_error(0)
        advapi32.AdjustTokenPrivileges(token, False, ctypes.byref(tp), 0, None, None)
        return ctypes.get_last_error() == 0
    finally:
        kernel32.CloseHandle(token)


def _realizar(acao):
    """Executa de fato. Em falha, grava no registro (roda numa thread do Timer)."""
    if SIMULAR:
        _executadas.append((acao, time.time()))
        return
    try:
        if acao == "suspender":
            import ctypes
            from ctypes import wintypes
            _privilegio_desligar()
            powrprof = ctypes.WinDLL("powrprof", use_last_error=True)
            powrprof.SetSuspendState.argtypes = [wintypes.BOOLEAN, wintypes.BOOLEAN, wintypes.BOOLEAN]
            powrprof.SetSuspendState.restype = wintypes.BOOLEAN
            if not powrprof.SetSuspendState(False, True, False):   # suspender (não hibernar)
                registrar("energia_falhou", detalhe="suspender: erro %d" % ctypes.get_last_error(), resultado="falhou")
            return
        r = executar(_comando(acao), timeout=10)
        if r.returncode != 0:
            registrar("energia_falhou", detalhe="%s: %s" % (acao, (r.stderr or r.stdout).strip()[:200]), resultado="falhou")
    except Exception as erro:
        registrar("energia_falhou", detalhe="%s: %s" % (acao, erro), resultado="falhou")


def executar_acao(acao, nonce, sessao, ao_executar=None):
    global _pendente
    _exigir_habilitada()
    agora = time.time()
    with _trava:
        dados = _nonces.pop(nonce, None) if isinstance(nonce, str) else None   # uso único: some já aqui
        if dados is None:
            raise ErroEnergia(403, "Confirmação inválida ou já usada. Segure o botão de novo.")
        n_acao, n_sessao, expira = dados
        if expira < agora:
            raise ErroEnergia(403, "Confirmação expirada. Segure o botão de novo.")
        if n_sessao != sessao or n_acao != acao:
            raise ErroEnergia(403, "Confirmação não corresponde a esta ação.")
        if _pendente:
            raise ErroEnergia(409, "Já existe uma ação agendada.")
        if not ACOES[acao]["atraso"]:
            imediato = True
        else:
            imediato = False
            atraso = ler_painel()["energia_atraso_segundos"]

            def disparar():
                global _pendente
                with _trava:   # se foi cancelada no último instante, não executa
                    if not _pendente or _pendente.get("timer") is not timer:
                        return
                    _pendente = None
                if ao_executar:
                    ao_executar(acao)
                _realizar(acao)

            timer = threading.Timer(atraso, disparar)
            timer.daemon = True
            _pendente = {"acao": acao, "executa_em": agora + atraso, "timer": timer}
            timer.start()
    if imediato:
        if ao_executar:
            ao_executar(acao)
        _realizar(acao)
    return estado()


def cancelar():
    global _pendente
    with _trava:
        p = _pendente
        if not p:
            raise ErroEnergia(404, "Nenhuma ação agendada")
        p["timer"].cancel()
        _pendente = None
    return p["acao"]
