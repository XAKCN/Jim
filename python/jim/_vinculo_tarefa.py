"""Inventário usado para vincular um relatório à tarefa original."""

from hashlib import sha256
import stat


EXCLUIDOS = {".jim", "__pycache__"}
EXCLUIDOS_TAREFA = EXCLUIDOS | {"jim.json"}


def arquivos_tarefa(tarefa):
    pastas = [tarefa]
    while pastas:
        for caminho in pastas.pop().iterdir():
            if caminho.name in EXCLUIDOS_TAREFA:
                continue
            modo = caminho.lstat().st_mode
            if stat.S_ISDIR(modo):
                pastas.append(caminho)
            elif stat.S_ISREG(modo):
                yield caminho.relative_to(tarefa).as_posix(), caminho


def hashes_inventario(inventario):
    manifesto = sha256()
    for caminho, digest in sorted(inventario.items()):
        manifesto.update(f"{digest}  {caminho}\n".encode("utf-8"))
    return manifesto.hexdigest(), inventario.get("TAREFA.txt")
