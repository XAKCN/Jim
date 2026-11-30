"""Comprime de forma determinística os casos de grupo gravados por gerar.py.

Rode depois de `gerar.py`.
"""

import gzip
import os
from pathlib import Path
from tempfile import mkstemp

from .formato import DIRETORIO
from .limites import GRUPOS


def comprimir(diretorio=DIRETORIO):
    origens = [diretorio / f"{nome}.json" for nome in GRUPOS.values()]
    ausentes = [origem.name for origem in origens if not origem.is_file()]
    if ausentes:
        raise FileNotFoundError(f"casos ausentes: {', '.join(ausentes)}")
    for origem in origens:
        dados = origem.read_bytes()
        descritor, nome_temporario = mkstemp(dir=diretorio, suffix=".tmp")
        temporario = Path(nome_temporario)
        try:
            with open(descritor, "wb") as destino:
                with gzip.GzipFile(filename="", mode="wb", compresslevel=9,
                                   fileobj=destino, mtime=0) as saida:
                    saida.write(dados)
            temporario.chmod(0o644)  # mkstemp cria com 0600.
            os.replace(temporario, origem.with_name(f"{origem.name}.gz"))
        finally:
            temporario.unlink(missing_ok=True)
    # Só remove as origens no fim: após uma falha, dá para rodar de novo.
    for origem in origens:
        origem.unlink()


if __name__ == "__main__":
    comprimir()
