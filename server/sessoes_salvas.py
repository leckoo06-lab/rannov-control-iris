"""v13.3 — logins que sobrevivem ao reinício do SERVIDOR, mas não ao do PC.

Antes as sessões viviam só na memória: reiniciar o servidor (atualização, correção) pedia a senha de novo em
todos os aparelhos. Agora ficam em dados/sessoes.json junto com a hora em que o Windows ligou: se o PC
reiniciou ou foi desligado, o arquivo é ignorado e a senha volta a ser pedida (uma vez por ligada do PC).

O arquivo fica na pasta do próprio programa (mesma proteção do senha.hash). Sair / trocar a senha /
"encerrar outras sessões" continuam valendo e são gravados na hora.
"""
import json
import os
import threading

import psutil

ARQUIVO = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "dados", "sessoes.json")
_trava = threading.Lock()


def _boot():
    try:
        return float(psutil.boot_time())
    except Exception:
        return 0.0


class Sessoes(set):
    """set de tokens que grava no disco a cada mudança."""
    info = None

    def add(self, t):
        super().add(t)
        salvar(self)

    def discard(self, t):
        if t in self:
            super().discard(t)
            salvar(self)


class InfoSessoes(dict):
    dono = None

    def __setitem__(self, k, v):
        super().__setitem__(k, v)
        if self.dono is not None:
            salvar(self.dono)

    def pop(self, k, *padrao):
        r = super().pop(k, *padrao)
        if self.dono is not None:
            salvar(self.dono)
        return r


def salvar(sessoes):
    info = sessoes.info if sessoes.info is not None else {}
    dados = {"boot": _boot(), "sessoes": {t: dict.get(info, t, {}) for t in set.__iter__(sessoes)}}
    with _trava:
        try:
            os.makedirs(os.path.dirname(ARQUIVO), exist_ok=True)
            tmp = ARQUIVO + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(dados, f)
            os.replace(tmp, ARQUIVO)
        except OSError:
            pass


def carregar():
    """Devolve (SESSOES, SESSOES_INFO) — com os logins salvos se o PC não reiniciou desde então."""
    s, i = Sessoes(), InfoSessoes()
    s.info, i.dono = i, s
    try:
        with open(ARQUIVO, encoding="utf-8") as f:
            dados = json.load(f)
        if abs(float(dados.get("boot", 0)) - _boot()) < 5:          # mesma ligada do PC
            for t, inf in (dados.get("sessoes") or {}).items():
                set.add(s, t)
                dict.__setitem__(i, t, inf if isinstance(inf, dict) else {})
    except (OSError, ValueError, TypeError):
        pass
    salvar(s)                                                        # PC reiniciou: zera o arquivo
    return s, i
