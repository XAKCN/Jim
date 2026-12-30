"""Registro local de eventos na cadeia do núcleo."""

import os
from contextlib import contextmanager

from . import _core
from .arquivos import ErroArquivos, gravar_atomico


def ler(caminho, *, aceitar_ausente=True):
    try:
        return caminho.read_bytes()
    except FileNotFoundError:
        if aceitar_ausente:
            return b""
        raise ErroArquivos(f"J-CLI: cadeia não encontrada: {str(caminho)!r}") from None


@contextmanager
def bloquear(caminho):
    # O arquivo de lock tem identidade estável durante as trocas atômicas da cadeia.
    if os.name == "nt":
        import msvcrt

        with caminho.open("a+b") as arquivo:
            arquivo.seek(0)
            msvcrt.locking(arquivo.fileno(), msvcrt.LK_LOCK, 1)
            yield
    else:
        import fcntl

        with caminho.open("ab") as arquivo:
            fcntl.flock(arquivo, fcntl.LOCK_EX)
            yield


def caminho_trava(caminho):
    return caminho.with_name(caminho.name + ".lock")


@contextmanager
def preparar_evento(caminho, evento, ancora=None):
    """Aceita o evento ou uma função que o deriva dos bytes lidos sob o lock."""
    caminho.parent.mkdir(parents=True, exist_ok=True)
    with bloquear(caminho_trava(caminho)):
        dados = ler(caminho)
        if callable(evento):
            evento = evento(dados)
        proxima = (_core.proxima_linha(dados, evento) if ancora is None
                   else _core.proxima_linha(dados, evento, ancora))
        yield proxima["ancora"]
        gravar_atomico(caminho, dados + proxima["linha"])


def verificar(caminho, ancora, *, loop=False):
    return _core.verificar_cadeia(ler(caminho, aceitar_ausente=False), ancora, loop=loop)
