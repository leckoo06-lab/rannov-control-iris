"""Calculadora da Íris — RANNOV CONTROL v12 (sem IA: a conta é feita aqui, exata).

  * calcular(expressao): + - * / // % ** ( ), raiz, potências, porcentagem ("15% de 200"), vírgula decimal.
    Avaliação segura por AST (nada de eval): só números, operadores e funções da lista.
  * chapas_acm(...): quantas chapas de ACM uma fachada precisa, com a conta explicada passo a passo.
"""
import ast
import math
import operator
import re

_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
        ast.FloorDiv: operator.floordiv, ast.Mod: operator.mod, ast.Pow: operator.pow}
_UN = {ast.UAdd: operator.pos, ast.USub: operator.neg}
_FUNC = {"raiz": math.sqrt, "sqrt": math.sqrt, "abs": abs, "round": round, "arredondar": round,
         "sen": lambda x: math.sin(math.radians(x)), "cos": lambda x: math.cos(math.radians(x)),
         "tan": lambda x: math.tan(math.radians(x)), "log": math.log10, "ln": math.log,
         "teto": math.ceil, "piso": math.floor, "ceil": math.ceil, "floor": math.floor}
_CONST = {"pi": math.pi}
MAX_LETRAS = 200


class CalcErro(ValueError):
    pass


def _normalizar(expr):
    e = str(expr or "").strip().lower()[:MAX_LETRAS]
    if not e:
        raise CalcErro("Diga a conta")
    e = e.replace("×", "*").replace("x", "*").replace("÷", "/").replace("^", "**").replace("√", "raiz")
    e = re.sub(r"\bvezes\b", "*", e)
    e = re.sub(r"\bmais\b", "+", e)
    e = re.sub(r"\bmenos\b", "-", e)
    e = re.sub(r"\bdividido por\b", "/", e)
    # "15% de 200" -> (15/100*200); "200 + 10%" -> 200*(1+10/100)
    e = re.sub(r"(\d+(?:[.,]\d+)?)\s*%\s*(?:de|of)\s*(\d+(?:[.,]\d+)?)", r"(\1/100*\2)", e)
    e = re.sub(r"(\d+(?:[.,]\d+)?)\s*([+-])\s*(\d+(?:[.,]\d+)?)\s*%", lambda m: "(%s*(1%s%s/100))" % (m.group(1), m.group(2), m.group(3)), e)
    e = re.sub(r"(\d+(?:[.,]\d+)?)\s*%", r"(\1/100)", e)
    # vírgula decimal (1,5) -> 1.5; separador de milhar "1.000,50" -> 1000.50
    e = re.sub(r"(\d{1,3}(?:\.\d{3})+),(\d+)", lambda m: m.group(1).replace(".", "") + "." + m.group(2), e)
    e = re.sub(r"(\d),(\d)", r"\1.\2", e)
    return e


def _avaliar(no, prof=0):
    if prof > 40:
        raise CalcErro("Conta grande demais")
    if isinstance(no, ast.Expression):
        return _avaliar(no.body, prof + 1)
    if isinstance(no, ast.Constant) and isinstance(no.value, (int, float)) and not isinstance(no.value, bool):
        return no.value
    if isinstance(no, ast.Name) and no.id in _CONST:
        return _CONST[no.id]
    if isinstance(no, ast.BinOp) and type(no.op) in _OPS:
        a, b = _avaliar(no.left, prof + 1), _avaliar(no.right, prof + 1)
        if isinstance(no.op, ast.Pow) and (abs(b) > 100 or abs(a) > 1e6):
            raise CalcErro("Potência grande demais")
        return _OPS[type(no.op)](a, b)
    if isinstance(no, ast.UnaryOp) and type(no.op) in _UN:
        return _UN[type(no.op)](_avaliar(no.operand, prof + 1))
    if isinstance(no, ast.Call) and isinstance(no.func, ast.Name) and no.func.id in _FUNC and not no.keywords and 1 <= len(no.args) <= 2:
        return _FUNC[no.func.id](*[_avaliar(a, prof + 1) for a in no.args])
    raise CalcErro("Só números, + - * / ^ ( ) %, raiz, sen, cos, tan, log")


def _fmt(v):
    if isinstance(v, float):
        if v.is_integer() and abs(v) < 1e15:
            v = int(v)
        else:
            v = round(v, 6)
    s = "{:,}".format(v) if isinstance(v, int) else "{:,.6f}".format(v).rstrip("0").rstrip(".")
    return s.replace(",", "X").replace(".", ",").replace("X", ".")


def calcular(expressao):
    e = _normalizar(expressao)
    try:
        arvore = ast.parse(e, mode="eval")
    except SyntaxError:
        raise CalcErro("Não entendi a conta: %s" % str(expressao)[:60])
    try:
        v = _avaliar(arvore)
    except ZeroDivisionError:
        raise CalcErro("Divisão por zero")
    except (OverflowError, ValueError) as ex:
        if isinstance(ex, CalcErro):
            raise
        raise CalcErro("Resultado inválido")
    if isinstance(v, float) and (math.isnan(v) or math.isinf(v)):
        raise CalcErro("Resultado inválido")
    return {"expressao": e, "resultado": v, "resultado_texto": _fmt(v)}


# ---------------------------------------------------------------- ACM
CHAPAS = {"1220x5000": (1.22, 5.00), "1500x5000": (1.50, 5.00), "1250x5000": (1.25, 5.00), "1220x3000": (1.22, 3.00),
          "1220x6000": (1.22, 6.00), "1500x6000": (1.50, 6.00)}


def chapas_acm(largura_m, altura_m, chapa="1220x5000", dobra_cm=0, perda_pct=10, quantidade=1, preco_chapa=None):
    """Fachada retangular de largura x altura (m), em faixas horizontais cortadas no comprimento da chapa.
    dobra_cm: aba de dobra em cada borda (soma 2x na largura e na altura de cada peça).
    Devolve as duas contas (por faixas e por área) e o número recomendado (o maior dos dois)."""
    def num(v, nome, minimo, maximo):
        if isinstance(v, bool):
            raise CalcErro("%s inválido" % nome)
        try:
            v = float(str(v).replace(",", "."))
        except (TypeError, ValueError):
            raise CalcErro("%s inválido" % nome)
        if not minimo <= v <= maximo:
            raise CalcErro("%s deve ficar entre %s e %s" % (nome, _fmt(minimo), _fmt(maximo)))
        return v
    L = num(largura_m, "largura (m)", 0.05, 200)
    H = num(altura_m, "altura (m)", 0.05, 50)
    dobra = num(dobra_cm or 0, "dobra (cm)", 0, 30) / 100
    perda = num(perda_pct if perda_pct is not None else 10, "perda (%)", 0, 50)
    qtd = int(num(quantidade or 1, "quantidade", 1, 100))
    chave = str(chapa or "1220x5000").lower().replace(" ", "").replace("mm", "").replace("*", "x")
    if chave not in CHAPAS:
        raise CalcErro("Chapa deve ser uma de: %s" % ", ".join(CHAPAS))
    cw, cl = CHAPAS[chave]
    larg_peca, alt_total = L + 2 * dobra, H + 2 * dobra
    faixas = math.ceil(round(alt_total / cw, 6))
    # cada faixa tem o comprimento da fachada; emenda quando passa do comprimento da chapa
    pedacos_por_faixa = math.ceil(round(larg_peca / cl, 6))
    metros_lineares = faixas * larg_peca * qtd
    chapas_faixas = math.ceil(round(metros_lineares * (1 + perda / 100) / cl, 6))
    area_fachada = L * H * qtd
    area_com_dobra = larg_peca * alt_total * qtd
    area_chapa = cw * cl
    chapas_area = math.ceil(round(area_com_dobra * (1 + perda / 100) / area_chapa, 6))
    recomendado = max(chapas_faixas, chapas_area)
    passos = [
        "Peça com dobra: %s m x %s m (dobra de %s cm em cada borda)" % (_fmt(round(larg_peca, 3)), _fmt(round(alt_total, 3)), _fmt(round(dobra * 100, 1))),
        "Faixas na altura: %s ÷ %s = %s faixa(s)" % (_fmt(round(alt_total, 3)), _fmt(cw), faixas),
        "Metros lineares: %s faixa(s) x %s m x %s = %s m" % (faixas, _fmt(round(larg_peca, 3)), qtd, _fmt(round(metros_lineares, 2))),
        "Por faixas: %s m x (1 + %s%% de perda) ÷ %s m = %s chapa(s)" % (_fmt(round(metros_lineares, 2)), _fmt(perda), _fmt(cl), chapas_faixas),
        "Por área: %s m² x (1 + %s%%) ÷ %s m² = %s chapa(s)" % (_fmt(round(area_com_dobra, 2)), _fmt(perda), _fmt(round(area_chapa, 2)), chapas_area),
    ]
    r = {"chapa": chave, "chapa_m": [cw, cl], "largura_m": L, "altura_m": H, "dobra_cm": round(dobra * 100, 1), "perda_pct": perda,
         "quantidade": qtd, "faixas": faixas, "emendas_por_faixa": max(0, pedacos_por_faixa - 1),
         "metros_lineares": round(metros_lineares, 2), "area_fachada_m2": round(area_fachada, 2),
         "area_com_dobra_m2": round(area_com_dobra, 2), "chapas_por_faixas": chapas_faixas, "chapas_por_area": chapas_area,
         "chapas_recomendadas": recomendado, "passos": passos,
         "observacao": "Conta para fachada retangular simples. Recortes, letras caixa e estrutura não entram."}
    if preco_chapa is not None:
        p = num(preco_chapa, "preço da chapa", 0, 100000)
        r["custo_estimado"] = round(recomendado * p, 2)
        r["passos"].append("Custo: %s chapa(s) x R$ %s = R$ %s" % (recomendado, _fmt(p), _fmt(round(recomendado * p, 2))))
    return r
