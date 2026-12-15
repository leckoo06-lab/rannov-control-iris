"""Acesso a arquivos SÓ nas pastas que o dono liberar — RANNOV CONTROL v12.

config/arquivos.json: {"pastas": [{"caminho": "C:\\Users\\...\\Documents\\Íris", "escrita": false}]}
  * Começa VAZIO: sem pasta liberada, a Íris não lê nada.
  * Só leitura por padrão. "escrita": true permite SÓ criar arquivo novo .txt/.md (nunca sobrescreve nem apaga).
  * Nunca: a pasta do Rannov Control (tem a chave), raiz de disco, Windows, Arquivos de Programas,
    a pasta do usuário inteira, nem arquivos com cara de segredo (.key, .pem, senha, .env...).
  * Liberar/remover pasta: painel (segurar o botão) ou o arquivo no PC. Toda leitura vai para o log.
"""
import os
import re
import threading
import time
import zipfile

from server.configuracao import _ler_json, _gravar_json
from server.plataforma import PASTA_CONFIG, PASTA_PROJETO, E_WINDOWS

ARQUIVO = os.path.join(PASTA_CONFIG, "arquivos.json")
MAX_PASTAS = 8
MAX_LER_BYTES, MAX_LETRAS = 2_000_000, 20000
EXT_TEXTO = {".txt", ".md", ".csv", ".json", ".log", ".py", ".js", ".ts", ".html", ".htm", ".css", ".xml", ".ini", ".yaml",
             ".yml", ".sql", ".bat", ".ps1", ".svg", ".tsv", ".srt"}
EXT_DOCX = {".docx"}
EXT_ESCRITA = {".txt", ".md"}
_SEGREDO = re.compile(r"(\.key$|\.pem$|\.pfx$|\.p12$|\.kdbx$|\.env$|senha|password|secret|segredo|token|id_rsa|credential|\.hash$|wallet)", re.I)
_trava = threading.Lock()


class ArquivoErro(ValueError):
    pass


def _real(p):
    return os.path.normcase(os.path.realpath(os.path.abspath(p)))


def _proibida(caminho):
    """Motivo se a pasta não pode ser liberada; senão None."""
    r = _real(caminho)
    proj = _real(PASTA_PROJETO)
    if r == proj or r.startswith(proj + os.sep) or proj.startswith(r + os.sep):
        return "a pasta do Rannov Control (ou uma pasta acima dela) não pode ser liberada"
    if os.path.dirname(r) == r or (E_WINDOWS and re.fullmatch(r"[a-z]:\\?", r)):
        return "a raiz do disco não pode ser liberada"
    casa = _real(os.path.expanduser("~"))
    if r == casa or casa.startswith(r + os.sep):
        return "a pasta do usuário inteira não pode ser liberada; escolha uma subpasta (ex.: Documentos\\Íris)"
    for env in ("WINDIR", "SYSTEMROOT", "PROGRAMFILES", "PROGRAMFILES(X86)", "PROGRAMDATA", "APPDATA", "LOCALAPPDATA"):
        v = os.environ.get(env)
        if v and (r == _real(v) or r.startswith(_real(v) + os.sep)):
            return "pastas do sistema e de programas não podem ser liberadas"
    if not E_WINDOWS and (r in ("/etc", "/usr", "/bin", "/root", "/proc", "/sys") or r.startswith(("/etc/", "/proc/", "/sys/"))):
        return "pastas do sistema não podem ser liberadas"
    if _SEGREDO.search(os.path.basename(r)):
        return "pasta com nome de segredo não pode ser liberada"
    return None


def pastas():
    d = _ler_json(ARQUIVO) or {}
    saida = []
    for p in (d.get("pastas") or [])[:MAX_PASTAS]:
        if isinstance(p, dict) and isinstance(p.get("caminho"), str) and os.path.isdir(p["caminho"]) and not _proibida(p["caminho"]):
            saida.append({"caminho": p["caminho"], "nome": os.path.basename(os.path.normpath(p["caminho"])) or p["caminho"],
                          "escrita": p.get("escrita") is True})
    return saida


def validar_pasta(caminho):
    if not isinstance(caminho, str) or not 2 <= len(caminho) <= 260 or "\x00" in caminho:
        raise ArquivoErro("caminho inválido")
    if not os.path.isabs(caminho):
        raise ArquivoErro("use o caminho completo (ex.: C:\\Users\\Voce\\Documents\\Íris)")
    if not os.path.isdir(caminho):
        raise ArquivoErro("essa pasta não existe no PC")
    motivo = _proibida(caminho)
    if motivo:
        raise ArquivoErro(motivo)
    return os.path.normpath(caminho)


def adicionar(caminho, escrita=False):
    c = validar_pasta(caminho)
    with _trava:
        d = _ler_json(ARQUIVO) or {}
        lista = [p for p in (d.get("pastas") or []) if isinstance(p, dict)]
        if any(_real(p.get("caminho", "")) == _real(c) for p in lista):
            for p in lista:
                if _real(p.get("caminho", "")) == _real(c):
                    p["escrita"] = escrita is True
        else:
            if len(lista) >= MAX_PASTAS:
                raise ArquivoErro("no máximo %d pastas" % MAX_PASTAS)
            lista.append({"caminho": c, "escrita": escrita is True})
        _gravar_json(ARQUIVO, {"pastas": lista})
    return pastas()


def remover(caminho):
    with _trava:
        d = _ler_json(ARQUIVO) or {}
        lista = [p for p in (d.get("pastas") or []) if isinstance(p, dict) and _real(p.get("caminho", "")) != _real(caminho)]
        _gravar_json(ARQUIVO, {"pastas": lista})
    return pastas()


def _resolver(caminho):
    """Caminho dentro de uma pasta liberada -> (absoluto, pasta). Aceita 'NomeDaPasta\\sub\\arq.txt' ou absoluto."""
    if not isinstance(caminho, str) or not caminho.strip() or "\x00" in caminho or len(caminho) > 400:
        raise ArquivoErro("caminho inválido")
    lib = pastas()
    if not lib:
        raise ArquivoErro("nenhuma pasta liberada (Configurações > Rotina > Arquivos)")
    c = caminho.strip().replace("/", os.sep).replace("\\", os.sep)
    candidatos = []
    if os.path.isabs(c):
        candidatos.append(c)
    else:
        primeiro = c.split(os.sep, 1)
        for p in lib:
            if primeiro[0].lower() == p["nome"].lower():
                candidatos.append(os.path.join(p["caminho"], primeiro[1] if len(primeiro) > 1 else ""))
            candidatos.append(os.path.join(p["caminho"], c))
    for cand in candidatos:
        r = _real(cand)
        for p in lib:
            base = _real(p["caminho"])
            if r == base or r.startswith(base + os.sep):
                if os.path.exists(cand) or os.path.isdir(os.path.dirname(cand)):
                    return cand, p
    raise ArquivoErro("fora das pastas liberadas ou não existe")


def listar(caminho=None):
    if not caminho:
        return {"pastas": [{"nome": p["nome"], "caminho": p["caminho"], "escrita": p["escrita"]} for p in pastas()]}
    alvo, p = _resolver(caminho)
    if not os.path.isdir(alvo):
        raise ArquivoErro("não é uma pasta")
    itens = []
    with os.scandir(alvo) as it:
        for e in it:
            if _SEGREDO.search(e.name) or e.name.startswith("."):
                continue
            try:
                st = e.stat()
            except OSError:
                continue
            itens.append({"nome": e.name, "pasta": e.is_dir(), "tamanho_kb": None if e.is_dir() else round(st.st_size / 1024, 1),
                          "modificado": time.strftime("%Y-%m-%d %H:%M", time.localtime(st.st_mtime))})
            if len(itens) >= 200:
                break
    itens.sort(key=lambda x: (not x["pasta"], x["nome"].lower()))
    return {"pasta": alvo, "itens": itens}


def ler(caminho):
    alvo, p = _resolver(caminho)
    if not os.path.isfile(alvo):
        raise ArquivoErro("arquivo não encontrado")
    if _SEGREDO.search(os.path.basename(alvo)):
        raise ArquivoErro("arquivo com cara de segredo: não leio")
    ext = os.path.splitext(alvo)[1].lower()
    tam = os.path.getsize(alvo)
    if tam > MAX_LER_BYTES:
        raise ArquivoErro("arquivo grande demais (%d KB)" % (tam // 1024))
    if ext in EXT_DOCX:
        try:
            with zipfile.ZipFile(alvo) as z:
                xml = z.read("word/document.xml").decode("utf-8", "replace")
        except Exception:
            raise ArquivoErro("não consegui abrir o .docx")
        xml = re.sub(r"</w:p>", "\n", xml)
        texto = re.sub(r"<[^>]+>", "", xml)
    elif ext in EXT_TEXTO:
        with open(alvo, "rb") as f:
            bruto = f.read(MAX_LER_BYTES)
        for enc in ("utf-8-sig", "cp1252", "latin-1"):
            try:
                texto = bruto.decode(enc)
                break
            except UnicodeDecodeError:
                continue
    else:
        raise ArquivoErro("só leio texto (%s) e .docx" % ", ".join(sorted(EXT_TEXTO))[:120])
    cortado = len(texto) > MAX_LETRAS
    return {"arquivo": alvo, "letras": len(texto), "cortado": cortado, "texto": texto[:MAX_LETRAS]}


def procurar(nome, max_res=30):
    alvo = str(nome or "").strip().lower()
    if len(alvo) < 2:
        raise ArquivoErro("diga pelo menos 2 letras do nome")
    achados, vistos = [], 0
    for p in pastas():
        base_prof = p["caminho"].rstrip(os.sep).count(os.sep)
        for raiz, dirs, arqs in os.walk(p["caminho"]):
            if raiz.count(os.sep) - base_prof >= 4:
                dirs[:] = []
            dirs[:] = [d for d in dirs if not d.startswith(".") and not _SEGREDO.search(d)]
            for a in arqs:
                vistos += 1
                if alvo in a.lower() and not _SEGREDO.search(a):
                    achados.append(os.path.join(raiz, a))
                    if len(achados) >= max_res:
                        return {"achados": achados}
            if vistos > 5000:
                return {"achados": achados, "aviso": "busca parou em 5000 arquivos"}
    return {"achados": achados}


def salvar_texto(pasta, nome, texto):
    lib = [p for p in pastas() if p["nome"].lower() == str(pasta or "").lower() or _real(p["caminho"]) == _real(str(pasta or "."))]
    if not lib:
        raise ArquivoErro("pasta não liberada")
    p = lib[0]
    if not p["escrita"]:
        raise ArquivoErro("essa pasta está liberada só para leitura")
    nome = str(nome or "").strip()
    if not re.fullmatch(r"[\w\- .()]{1,80}", nome) or nome.startswith("."):
        raise ArquivoErro("nome de arquivo inválido")
    if os.path.splitext(nome)[1].lower() not in EXT_ESCRITA:
        nome += ".txt"
    if _SEGREDO.search(nome):
        raise ArquivoErro("nome não permitido")
    destino = os.path.join(p["caminho"], nome)
    if os.path.exists(destino):
        raise ArquivoErro("já existe um arquivo com esse nome (não sobrescrevo)")
    t = str(texto or "")
    if not t.strip() or len(t) > 50000:
        raise ArquivoErro("texto vazio ou grande demais")
    with open(destino, "x", encoding="utf-8") as f:
        f.write(t)
    return {"arquivo": destino, "letras": len(t)}


# ---------------------------------------------------------------- v12.2: navegar para escolher a pasta
MAX_ITENS_NAVEGAR = 400


def _atalhos():
    casa = os.path.expanduser("~")
    nomes = (("Área de trabalho", "Desktop"), ("Documentos", "Documents"), ("Downloads", "Downloads"),
             ("Imagens", "Pictures"), ("Vídeos", "Videos"), ("Músicas", "Music"))
    saida = []
    for rotulo, sub in nomes:
        p = os.path.join(casa, sub)
        if os.path.isdir(p):
            saida.append({"nome": rotulo, "caminho": p})
    for sub in ("OneDrive",):                                   # OneDrive costuma mover Documentos/Área de trabalho
        p = os.path.join(casa, sub)
        if os.path.isdir(p):
            saida.append({"nome": sub, "caminho": p})
    return saida


def _unidades():
    if E_WINDOWS:
        import string
        return [{"nome": "Disco %s:" % l, "caminho": "%s:\\" % l} for l in string.ascii_uppercase if os.path.isdir("%s:\\" % l)]
    return [{"nome": "/", "caminho": "/"}]


def navegar(caminho=None):
    """Só LISTA pastas (nunca arquivos, nunca conteúdo) para o seletor do painel. Não libera nada.
    Sem caminho: discos + atalhos (Documentos, Área de trabalho...)."""
    if caminho in (None, ""):
        return {"caminho": None, "acima": None, "pastas": [], "unidades": _unidades(), "atalhos": _atalhos()}
    if not isinstance(caminho, str) or len(caminho) > 260 or "\x00" in caminho or not os.path.isabs(caminho):
        raise ArquivoErro("caminho inválido")
    c = os.path.normpath(caminho)
    if E_WINDOWS and re.fullmatch(r"[A-Za-z]:", c):
        c += "\\"
    if not os.path.isdir(c):
        raise ArquivoErro("essa pasta não existe no PC")
    itens = []
    try:
        with os.scandir(c) as it:
            for e in it:
                if len(itens) >= MAX_ITENS_NAVEGAR:
                    break
                try:
                    if e.name.startswith((".", "$")) or e.is_symlink() or (hasattr(e, "is_junction") and e.is_junction()):
                        continue
                    if not e.is_dir(follow_symlinks=False):
                        continue
                    if E_WINDOWS:
                        st = e.stat(follow_symlinks=False)
                        if getattr(st, "st_file_attributes", 0) & 0x6:          # oculta (2) ou de sistema (4)
                            continue
                except OSError:
                    continue
                motivo = _proibida(e.path)
                itens.append({"nome": e.name, "caminho": e.path, "pode_liberar": motivo is None, "motivo": motivo or ""})
    except PermissionError:
        raise ArquivoErro("sem permissão para ver essa pasta")
    except OSError as e:
        raise ArquivoErro("não deu para ler essa pasta (%s)" % e.__class__.__name__)
    itens.sort(key=lambda x: x["nome"].lower())
    acima = os.path.dirname(c.rstrip("\\/")) if os.path.dirname(c.rstrip("\\/")) != c.rstrip("\\/") else None
    if E_WINDOWS and acima and re.fullmatch(r"[A-Za-z]:", acima):
        acima += "\\"
    if acima == c:
        acima = None
    motivo = _proibida(c)
    return {"caminho": c, "acima": acima, "pastas": itens, "cortado": len(itens) >= MAX_ITENS_NAVEGAR,
            "pode_liberar": motivo is None, "motivo": motivo or "", "liberada": any(_real(p["caminho"]) == _real(c) for p in pastas())}
