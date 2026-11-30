"""Etiquetas dos casos para bytes, floats especiais e tuplas."""

import base64
import gzip
import math
from pathlib import Path
import json
import zlib

from .limites import GRUPOS

DIRETORIO = Path(__file__).with_name("casos")
# O que comprimir.py emite: magic, CM=8, FLG=0, MTIME=0, XFL=2 (nível 9), OS=255.
CABECALHO_GZIP = b"\x1f\x8b\x08\x00\x00\x00\x00\x00\x02\xff"


def etiquetar(valor):
    if type(valor) is bytes:
        return {"$bytes": base64.b64encode(valor).decode("ascii")}
    if type(valor) is float and not math.isfinite(valor):
        return {"$float": repr(valor)}
    if type(valor) is tuple:
        return {"$tuple": [etiquetar(v) for v in valor]}
    if type(valor) is list:
        return [etiquetar(v) for v in valor]
    if type(valor) is dict:
        return {k: etiquetar(v) for k, v in valor.items()}
    return valor


def decodificar(valor):
    if type(valor) is list:
        return [decodificar(v) for v in valor]
    if type(valor) is dict:
        if set(valor) == {"$bytes"}:
            return base64.b64decode(valor["$bytes"], validate=True)
        if set(valor) == {"$float"}:
            return float(valor["$float"])
        if set(valor) == {"$tuple"}:
            return tuple(decodificar(v) for v in valor["$tuple"])
        return {k: decodificar(v) for k, v in valor.items()}
    return valor


def descomprimir_membro_unico(dados):
    """Descomprime um único membro gzip, com o cabeçalho esperado e sem sobra."""
    if dados[:10] != CABECALHO_GZIP:
        raise ValueError("cabeçalho gzip diferente do determinístico (sem campos opcionais)")
    descompressor = zlib.decompressobj(wbits=31)
    conteudo = descompressor.decompress(dados)
    if not descompressor.eof or descompressor.unused_data != b"":
        raise ValueError("gzip incompleto ou com dados após o membro")
    return conteudo


def carregar_casos():
    for nome in GRUPOS.values():
        dados = gzip.decompress((DIRETORIO / f"{nome}.json.gz").read_bytes())
        yield from json.loads(dados.decode("ascii"))


def textos(valor):
    if type(valor) is str:
        yield valor
    elif type(valor) in (list, tuple):
        for item in valor:
            yield from textos(item)
    elif type(valor) is dict:
        for chave, item in valor.items():
            yield chave
            yield from textos(item)
    elif type(valor) is bytes:
        # Examina também porções textuais dos bytes etiquetados, mesmo num caso inválido.
        yield valor.decode("utf-8", errors="replace")
