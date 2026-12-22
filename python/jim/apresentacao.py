"""Projeções reversíveis para a CLI e adaptadores de modelos."""

import json
import re

from . import _core


_ESPACOS_JSON = re.compile(rb'("[^"\\]*(?:\\.[^"\\]*)*")|[ \t\r\n]+')


def json_bytes(valor):
    return json.dumps(valor, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")


def menor(original, candidato):
    if len(candidato) < len(original) and len(candidato.decode()) < len(original.decode()):
        return candidato
    return original


def _tabela(registros):
    if not isinstance(registros, (dict, list)) or len(registros) < 2:
        return registros
    valores = list(registros.values()) if isinstance(registros, dict) else registros
    primeiro = valores[0]
    if not isinstance(primeiro, dict) or any(
            not isinstance(v, dict) or list(v) != list(primeiro) for v in valores[1:]):
        return registros
    colunas = list(primeiro)
    comuns = {}
    for k in colunas:
        inicial = json_bytes(primeiro[k])
        if all(json_bytes(v[k]) == inicial for v in valores[1:]):
            comuns[k] = primeiro[k]
    variaveis = [k for k in colunas if k not in comuns]
    linhas = [[v[k] for k in variaveis] for v in valores]
    if isinstance(registros, dict):
        linhas = dict(zip(registros, linhas))
    return {"comuns": comuns, "colunas": colunas, "linhas": linhas}


def _expandir_tabela(tabela):
    if (not isinstance(tabela, dict) or set(tabela) != {"comuns", "colunas", "linhas"}
            or not isinstance(tabela["comuns"], dict)
            or not isinstance(tabela["colunas"], list)
            or not isinstance(tabela["linhas"], (dict, list))):
        return tabela
    comuns, colunas, linhas = (tabela[k] for k in ("comuns", "colunas", "linhas"))

    def expandir(linha):
        celulas = iter(linha)
        return {k: comuns[k] if k in comuns else next(celulas) for k in colunas}

    if isinstance(linhas, dict):
        return {nome: expandir(linha) for nome, linha in linhas.items()}
    return [expandir(linha) for linha in linhas]


def _transformar_campo(valor, caminho, transformar):
    if not caminho:
        return transformar(valor)
    chave, *resto = caminho
    if not isinstance(valor, dict) or chave not in valor:
        return valor
    return {**valor, chave: _transformar_campo(valor[chave], resto, transformar)}


def agrupar_campo(valor, caminho):
    return _transformar_campo(valor, caminho, _tabela)


def expandir_campo(valor, caminho):
    """Expande comuns e células seguindo a ordem completa de colunas."""
    return _transformar_campo(valor, caminho, _expandir_tabela)


def compactar_documento(original, caminho, *, tabela_apenas=False):
    try:
        valor = _core.json_estrito(original)
    except _core.EntradaInvalida:
        return original
    fim = b"\n" if original.endswith(b"\n") else b""
    simples = _ESPACOS_JSON.sub(lambda m: m[1] or b"", original) + fim
    base = original if tabela_apenas else menor(original, simples)
    agrupado = agrupar_campo(valor, caminho)
    # A tabela só é emitida se também preservar a ordem e a grafia dos tokens JSON.
    if agrupado != valor and json_bytes(expandir_campo(agrupado, caminho)) + fim == simples:
        return menor(base, json_bytes(agrupado) + fim)
    return base
