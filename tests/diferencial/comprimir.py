"""Comprime de forma determinística os casos de grupo gravados por gerar.py."""

import gzip

from .formato import DIRETORIO
from .limites import GRUPOS


def comprimir(diretorio=DIRETORIO):
    for nome in GRUPOS.values():
        origem = diretorio / f"{nome}.json"
        if origem.exists():
            with (diretorio / f"{nome}.json.gz").open("wb") as destino:
                with gzip.GzipFile(filename="", mode="wb", compresslevel=9,
                                   fileobj=destino, mtime=0) as saida:
                    saida.write(origem.read_bytes())
            origem.unlink()


if __name__ == "__main__":
    comprimir()
