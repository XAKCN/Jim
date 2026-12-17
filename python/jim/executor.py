"""Observa a execução dos instrumentos e de seus controles."""

from contextlib import contextmanager, ExitStack, nullcontext
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic

from . import _core
from .arquivos import ErroArquivos, caminho_regular, inventariar_restantes

_PASTAS = ("TMPDIR", "HOME", "XDG_CACHE_HOME", "XDG_CONFIG_HOME")
_AMBIENTE_INSTRUMENTOS = (
    "PATH", "LANG", "LC_ALL", "LC_CTYPE", "LC_COLLATE", "LC_MESSAGES",
    "LC_MONETARY", "LC_NUMERIC", "LC_TIME",
)


def ambiente_instrumentos():
    """Seleciona PATH e as variáveis de locale permitidas nas sondas."""
    return {nome: os.environ[nome] for nome in _AMBIENTE_INSTRUMENTOS if nome in os.environ}


def _criar_pastas(pasta, modo):
    novas = []
    for caminho in (pasta, *pasta.parents):
        if caminho.is_dir():
            break
        novas.append(caminho)
    for caminho in reversed(novas):
        caminho.mkdir(mode=modo, exist_ok=True)


@contextmanager
def copiar(raiz, inventario, destino=None, *, privado=False):
    """Materializa e confere o candidato em uma árvore descartável."""
    contexto = TemporaryDirectory(prefix="jim-") if destino is None else nullcontext()
    with contexto as temporario:
        # Até três níveis acima da cópia ainda pertencem à árvore descartável.
        copia = destino if destino is not None else Path(temporario) / "execucao/pastas/candidato"
        modo = 0o700 if privado or temporario is not None else 0o777
        _criar_pastas(copia.parent, modo)
        copia.mkdir(mode=modo)
        caminhos = list(inventario)
        for relativo in caminhos:
            origem = caminho_regular(raiz, relativo)
            if origem is None:
                raise ErroArquivos(f"R-3.13: arquivo indisponível para cópia: {relativo!r}")
            destino = copia / relativo
            _criar_pastas(destino.parent, modo)
            destino.write_bytes(origem.read_bytes())
        copiados = _core.inventariar(str(copia), caminhos)
        if copiados != inventario:
            raise ErroArquivos("R-3.13: inventário da cópia diverge da origem")
        yield copia, copiados


def executar(copia, comando, timeout_s, ambiente=None):
    instrumento = comando[0]
    if instrumento.startswith("-") or caminho_regular(copia, instrumento) is None:
        raise ErroArquivos(f"R-3.13: instrumento indisponível na cópia: {instrumento!r}")
    ambiente = dict(ambiente_instrumentos() if ambiente is None else ambiente, PYTHONDONTWRITEBYTECODE="1")
    try:
        # Cada controle e cada execução principal têm seus próprios caches.
        with ExitStack() as pastas:
            for nome in _PASTAS:
                pasta = TemporaryDirectory(dir=copia.parent, prefix=f"jim-{nome}-")
                ambiente[nome] = pastas.enter_context(pasta)
            processo = subprocess.run(
                [sys.executable, "-B", *comando],
                cwd=copia,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                env=ambiente,
                timeout=timeout_s,
            )
    except subprocess.TimeoutExpired:
        return {"exit_code": 124, "stdout": "", "stderr": "R-5.3: timeout do instrumento"}
    try:
        return {
            "exit_code": processo.returncode,
            "stdout": processo.stdout.decode("utf-8"),
            "stderr": processo.stderr.decode("utf-8"),
        }
    except UnicodeDecodeError:
        raise ErroArquivos("R-5.16: UTF-8 inválido no stream do instrumento") from None


def aplicar_controle(raiz, alteracoes):
    alterado = False
    for relativo, texto in alteracoes.items():
        arquivo = raiz / relativo
        if texto is None:
            arquivo.unlink()
            alterado = True
        else:
            dados = texto.encode("utf-8")
            if arquivo.read_bytes() != dados:
                arquivo.write_bytes(dados)
                alterado = True
    return alterado


def executar_controles(copia, inventario, criterio, timeout_s, ambiente=None):
    for alteracoes in criterio["controles_negativos"]:
        with copiar(copia, inventario) as (controle, _):
            alterado = aplicar_controle(controle, alteracoes)
            yield {
                "alterado": alterado,
                **executar(controle, criterio["comando"], timeout_s, ambiente=ambiente),
            }


def executar_criterios(copia, inventario, contrato, ambiente=None):
    execucoes = []
    depois = inventario
    criterios = contrato["criterios"]
    for nome, criterio in criterios.items():
        timeout_s = criterio.get("timeout_s", 900)
        execucao = {"criterio": nome, "comando": ["python", *criterio["comando"]]}
        if "controles_negativos" in criterio:
            execucao["controles_negativos"] = list(
                executar_controles(copia, inventario, criterio, timeout_s, ambiente=ambiente)
            )
        # Com vários critérios, a cópia de origem nunca executa instrumentos.
        contexto = copiar(copia, inventario) if len(criterios) > 1 else nullcontext((copia, inventario))
        with contexto as (trabalho, _):
            inicio = monotonic()
            execucao.update(executar(trabalho, criterio["comando"], timeout_s, ambiente=ambiente))
            execucao["duracao_s"] = monotonic() - inicio
            execucoes.append(execucao)
            # O fecho comporta um inventário posterior. Preserve a primeira divergência.
            if depois == inventario:
                depois = inventariar_restantes(trabalho, inventario)
    return execucoes, depois
