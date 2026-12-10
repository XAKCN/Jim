"""Observa a execução dos instrumentos e de seus controles."""

from contextlib import contextmanager, nullcontext
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic

from . import _core
from .arquivos import ErroArquivos, caminho_regular, inventariar_restantes


@contextmanager
def copiar(raiz, inventario):
    """Materializa e confere o candidato em uma árvore descartável."""
    with TemporaryDirectory(prefix="jim-") as temporario:
        # Até três níveis acima da cópia ainda pertencem à árvore descartável.
        copia = Path(temporario) / "execucao" / "pastas" / "candidato"
        copia.mkdir(parents=True)
        caminhos = list(inventario)
        for relativo in caminhos:
            origem = caminho_regular(raiz, relativo)
            if origem is None:
                raise ErroArquivos(f"R-3.13: arquivo indisponível para cópia: {relativo!r}")
            destino = copia / relativo
            destino.parent.mkdir(parents=True, exist_ok=True)
            destino.write_bytes(origem.read_bytes())
        copiados = _core.inventariar(str(copia), caminhos)
        if copiados != inventario:
            raise ErroArquivos("R-3.13: inventário da cópia diverge da origem")
        yield copia, copiados


def executar(copia, comando, timeout_s, ambiente=None):
    instrumento = comando[0]
    if instrumento.startswith("-") or caminho_regular(copia, instrumento) is None:
        raise ErroArquivos(f"R-3.13: instrumento indisponível na cópia: {instrumento!r}")
    try:
        processo = subprocess.run(
            [sys.executable, "-B", *comando],
            cwd=copia,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            env=dict(os.environ if ambiente is None else ambiente, PYTHONDONTWRITEBYTECODE="1"),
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


def executar_controles(copia, inventario, criterio, timeout_s, ambiente=None):
    for alteracoes in criterio["controles_negativos"]:
        with copiar(copia, inventario) as (controle, _):
            alterado = False
            for relativo, texto in alteracoes.items():
                arquivo = controle / relativo
                if texto is None:
                    arquivo.unlink()
                    alterado = True
                else:
                    dados = texto.encode("utf-8")
                    if arquivo.read_bytes() != dados:
                        arquivo.write_bytes(dados)
                        alterado = True
            yield {
                "alterado": alterado,
                **executar(controle, criterio["comando"], timeout_s, ambiente=ambiente),
            }


def executar_criterios(copia, inventario, contrato, ambiente=None, *, ao_inventariar=None):
    execucoes = []
    tem_controles = any("controles_negativos" in criterio for criterio in contrato["criterios"].values())
    with (copiar(copia, inventario) if tem_controles else nullcontext((copia, inventario))) as (origem, _):
        for nome, criterio in contrato["criterios"].items():
            timeout_s = criterio.get("timeout_s", 900)
            execucao = {"criterio": nome, "comando": ["python", *criterio["comando"]]}
            if "controles_negativos" in criterio:
                execucao["controles_negativos"] = list(
                    executar_controles(origem, inventario, criterio, timeout_s, ambiente=ambiente)
                )
            inicio = monotonic()
            execucao.update(executar(copia, criterio["comando"], timeout_s, ambiente=ambiente))
            execucao["duracao_s"] = monotonic() - inicio
            execucoes.append(execucao)
            if ao_inventariar is not None:
                ao_inventariar(inventariar_restantes(copia, inventario))
    return execucoes
