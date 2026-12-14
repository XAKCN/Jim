"""Aplica uma mutação por vez na reprodução independente e testa a CLI."""

import argparse
from importlib.machinery import ExtensionFileLoader
from importlib.util import find_spec
import os
from pathlib import Path
import re
from shutil import copy2, copytree, ignore_patterns
import subprocess
import sys
from tempfile import TemporaryDirectory, gettempdir
from textwrap import dedent, indent
from typing import NamedTuple
import venv


class Mutante(NamedTuple):
    arquivo: str
    original: str
    alterado: str
    bloqueante: bool = True
    outras_trocas: tuple = ()


PIOR = '    pior = max(resultados, key=lambda resultado: _ORDEM_VEREDITOS.index(resultado["veredito"]))'
COPIAS = (
    '    for _ in range(2):\n'
    '        with copiar(raiz, inventario) as (copia, antes):\n'
)
REPRODUZIR_EM = 'def reproduzir_em(copia, antes, documento):\n'
REPRODUZIR = '            reproducao = reproduzir_em(copia, antes, documento)'
BLOCO_REPRODUCOES = (
    COPIAS + REPRODUZIR + '\n'
    '            _, atuais = observar_atuais(raiz, dados_contrato)\n'
    '            resultados.append(_core.verificar_fecho(dados_fecho, dados_contrato, atuais,\n'
    '                                                    reproducao, ancora))\n'
    '            observacoes.append(reproducao["execucoes"])\n'
)
PASTAS = (
    '    for nome in _PASTAS_REPRODUCAO:\n'
    '        pasta = copia.parent / nome\n'
    '        pasta.mkdir()\n'
    '        ambiente[nome] = str(pasta)\n'
)
PREPARO_AMBIENTE = (
    '    ambiente = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")\n'
    '    ambiente.pop("PYTHONHASHSEED", None)\n' + PASTAS
)
OBSERVAR_REPRODUCAO = (
    '    execucoes, depois = executar_criterios(copia, antes, documento, ambiente=ambiente)\n'
    '    return {\n'
    '        "inventario_antes": antes,\n'
    '        "execucoes": execucoes,\n'
    '        "inventario_depois": depois,\n'
    '    }\n'
)

MUTANTES = {
    "sem-hash": Mutante(
        "fluxo.py", '(("--contrato-sha256", contrato_sha256),\n                                            ("--ancora", ancora))',
        '(("--ancora", ancora),)',
    ),
    "sem-ancora": Mutante(
        "fluxo.py", '(("--contrato-sha256", contrato_sha256),\n                                            ("--ancora", ancora))',
        '(("--contrato-sha256", contrato_sha256),)',
    ),
    "hash-invertido": Mutante(
        "fluxo.py", '_core.sha256_hex(dados_contrato) != contrato_sha256',
        '_core.sha256_hex(dados_contrato) == contrato_sha256',
    ),
    "uma-reproducao": Mutante("fluxo.py", REPRODUZIR, REPRODUZIR + ' if not resultados else reproducao'),
    "copias-simultaneas": Mutante(
        "fluxo.py", COPIAS,
        '    with copiar(raiz, inventario) as primeira, \\\n'
        '         copiar(raiz, inventario) as segunda:\n'
        '        for copia, antes in (primeira, segunda):\n',
    ),
    "controles-sem-pai-descartavel": Mutante(
        "executor.py", 'with copiar(copia, inventario) as (controle, _):',
        'with arquivos.copiar(copia, inventario) as (controle, _):',
        outras_trocas=(('from . import _core\n', 'from . import _core, arquivos\n'),),
    ),
    "copia-com-profundidade-um": Mutante(
        "executor.py", 'Path(temporario) / "execucao" / "pastas" / "candidato"',
        'Path(temporario) / "candidato"',
    ),
    "ambiente-fora-da-raiz": Mutante(
        "fluxo.py", REPRODUZIR_EM + PREPARO_AMBIENTE + OBSERVAR_REPRODUCAO,
        REPRODUZIR_EM
        + '    from pathlib import Path\n'
        + '    from tempfile import TemporaryDirectory\n\n'
        + '    with TemporaryDirectory(prefix="jim-ambiente-") as temporario:\n'
        + indent(PREPARO_AMBIENTE.replace('copia.parent / nome', 'Path(temporario) / nome')
                 + OBSERVAR_REPRODUCAO, '    '),
    ),
    "sem-comparar-resultados": Mutante(
        "fluxo.py", '    if not _core.iguais(*resultados):\n'
        '        return preliminar, "J-N3: resultados canônicos do núcleo divergem entre as reproduções"\n',
        '',
    ),
    "sem-comparar-execucoes": Mutante(
        "fluxo.py", '    if not _core.iguais(*(sem_duracao(execucoes) for execucoes in observacoes)):\n'
        '        return preliminar, "J-N3: execuções observadas divergem entre as reproduções"\n',
        '',
    ),
    "com-duracao": Mutante(
        "fluxo.py", '_core.iguais(*(sem_duracao(execucoes) for execucoes in observacoes))',
        '_core.iguais(*observacoes)', bloqueante=False,
    ),
    "ordem-favorece-pass": Mutante(
        "fluxo.py", '_ORDEM_VEREDITOS = ("PASS", "UNPROVEN", "UNKNOWN", "FAIL")',
        '_ORDEM_VEREDITOS = ("UNPROVEN", "UNKNOWN", "FAIL", "PASS")',
    ),
    "min-em-vez-de-max": Mutante("fluxo.py", PIOR, PIOR.replace("max(", "min(")),
    "ignorar-unproven": Mutante(
        "fluxo.py", PIOR,
        '    for indice, resultado in enumerate(resultados):\n'
        '        outro = resultados[1 - indice]\n'
        '        if resultado["veredito"] == "UNPROVEN" and outro["veredito"] == "PASS":\n'
        '            resultados[indice] = outro\n' + PIOR,
    ),
    "ignorar-segundo-fail": Mutante(
        "fluxo.py", PIOR,
        '    if resultados[1]["veredito"] == "FAIL":\n'
        '        resultados[1] = resultados[0]\n' + PIOR,
    ),
    "herdar-semente": Mutante("fluxo.py", '    ambiente.pop("PYTHONHASHSEED", None)\n', ''),
    "herdar-diretorios": Mutante("fluxo.py", PASTAS, ''),
    "reusar-ambiente": Mutante(
        "fluxo.py",
        REPRODUZIR_EM + PREPARO_AMBIENTE + OBSERVAR_REPRODUCAO,
        'def preparar_ambiente(pai):\n' + PREPARO_AMBIENTE.replace('copia.parent / nome', 'pai / nome')
        + '    return ambiente\n\n\n'
        + 'def reproduzir_em(copia, antes, documento, ambiente):\n'
        + OBSERVAR_REPRODUCAO,
        outras_trocas=(
            (
                BLOCO_REPRODUCOES,
                '    from pathlib import Path\n'
                '    from tempfile import TemporaryDirectory\n\n'
                '    with TemporaryDirectory(prefix="jim-ambiente-") as temporario:\n'
                '        ambiente = preparar_ambiente(Path(temporario))\n'
                + indent(BLOCO_REPRODUCOES.replace(
                    'reproduzir_em(copia, antes, documento)',
                    'reproduzir_em(copia, antes, documento, ambiente)',
                ), '    '),
            ),
        ),
    ),
    # O executor também define a variável, antes de iniciar cada instrumento.
    "sem-variavel-bytecode-no-fluxo": Mutante(
        "fluxo.py", 'dict(os.environ, PYTHONDONTWRITEBYTECODE="1")', 'dict(os.environ)', bloqueante=False,
    ),
    "j-n3-retorna-pior": Mutante(
        "fluxo.py", 'return preliminar, "J-N3: resultados canônicos', 'return pior, "J-N3: resultados canônicos',
        outras_trocas=(
            ('return preliminar, "J-N3: execuções observadas', 'return pior, "J-N3: execuções observadas'),
        ),
    ),
    "exit-zero-sem-reproducao": Mutante(
        "cli.py", '_COM_REPRODUCAO if args.reproduzir and resultado["reproducao"] is not None else _SEM_REPRODUCAO',
        '_COM_REPRODUCAO',
    ),
    "exit-zero-sem-resultado": Mutante("cli.py", 'return None, _SEM_REPRODUCAO["UNPROVEN"], motivo', 'return None, 0, motivo'),
    "sem-diagnostico-de-motivo": Mutante(
        "cli.py", '        if motivo is not None:',
        '        if motivo is not None and not (args.comando == "verificar" and codigo == 0):', bloqueante=False,
    ),
}

MODULOS = ("tests.test_reproducao_independente", "tests.test_cli", "tests.test_orquestracao")


def aplicar(nome, caminho, original, mutante):
    texto = original
    for antes, depois in ((mutante.original, mutante.alterado), *mutante.outras_trocas):
        if texto.count(antes) != 1:
            raise RuntimeError(f"{nome}: esperado um único trecho {antes!r}")
        texto = texto.replace(antes, depois, 1)
    compile(texto, str(caminho), "exec")
    caminho.write_text(texto, encoding="utf-8")


def testar(python, copia, ambiente, log):
    with log.open("wb") as saida:
        try:
            codigo = subprocess.run([python, "-m", "unittest", "-v", *MODULOS], cwd=copia,
                                    env=ambiente, stdout=saida, stderr=subprocess.STDOUT,
                                    timeout=300).returncode
        except subprocess.TimeoutExpired:
            saida.write(b"Tempo limite dos testes excedido.\n")
            return "erro", ""

    texto = log.read_text(encoding="utf-8", errors="replace")
    falhas = re.findall(r"^(?:FAIL|ERROR): (test_\w+) \((?!unittest\.loader\._FailedTest)", texto, re.MULTILINE)
    if codigo == 0 and re.search(r"^OK$", texto, re.MULTILINE):
        return "vivo", ""
    if codigo == 1 and falhas and re.search(r"^FAILED \(", texto, re.MULTILINE):
        return "morto", falhas[0]
    return "erro", ""


def campanha(fonte, temporario, logs, nomes, nucleo):
    copia = temporario / "jim"
    ignorados = ignore_patterns(".git", ".jim", "target", "__pycache__", "_core*.so", "_core*.pyd")
    copytree(fonte, copia, ignore=ignorados)
    copy2(nucleo, copia / "python" / "jim" / nucleo.name)
    # O venv vazio evita carregar qualquer .pth da instalação editável original.
    isolado = temporario / "venv"
    venv.EnvBuilder().create(isolado)
    python = isolado / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    ambiente = dict(os.environ, PYTHONPATH=str(copia / "python"), PYTHONDONTWRITEBYTECODE="1",
                    PYTHONNOUSERSITE="1")
    ambiente.pop("PYTHONHOME", None)
    checar_importacao = dedent('''\
        from pathlib import Path
        from jim import _core, cli, fluxo

        pacote = Path.cwd() / "python" / "jim"
        for modulo in (_core, cli, fluxo):
            if Path(modulo.__file__).resolve().parent != pacote:
                raise SystemExit(f"Módulo importado fora da cópia: {modulo.__file__}")
        if _core.IMPLEMENTADO is not True:
            raise SystemExit("O núcleo Jim precisa estar implementado.")
        ''')
    subprocess.run([python, "-c", checar_importacao], cwd=copia, env=ambiente, check=True, timeout=30)

    base, _ = testar(python, copia, ambiente, logs / "base.log")
    if base != "vivo":
        raise RuntimeError(f"a suíte base deve terminar sem falhas nem pulos, veja {logs / 'base.log'}")

    bloqueantes_vivos = 0
    erros = 0
    largura = max(len(nome) for nome in nomes)
    print(f"{'Mutante':<{largura}}  Bloqueante  Estado  Primeiro teste que falhou", flush=True)
    for nome in nomes:
        mutante = MUTANTES[nome]
        caminho = copia / "python" / "jim" / mutante.arquivo
        original = caminho.read_text(encoding="utf-8")
        aplicar(nome, caminho, original, mutante)
        try:
            estado, teste = testar(python, copia, ambiente, logs / f"{nome}.log")
        finally:
            caminho.write_text(original, encoding="utf-8")
        bloqueante = "sim" if mutante.bloqueante else "não"
        print(f"{nome:<{largura}}  {bloqueante:<10}  {estado:<6}  {teste}", flush=True)
        bloqueantes_vivos += mutante.bloqueante and estado == "vivo"
        erros += estado == "erro"
    print(f"Bloqueantes vivos = {bloqueantes_vivos}. Erros = {erros}. Logs em {logs}.")
    return int(bool(bloqueantes_vivos or erros))


def main():
    fonte = Path(__file__).resolve().parents[2]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mutantes", nargs="*", metavar="MUTANTE", help="omita para executar todos")
    parser.add_argument("--logs", type=Path, default=fonte / ".jim" / "mutacao-reproducao")
    args = parser.parse_args()
    if desconhecidos := set(args.mutantes) - MUTANTES.keys():
        parser.error("mutantes desconhecidos: " + ", ".join(sorted(desconhecidos)))
    try:
        especificacao = find_spec("jim._core")
    except ModuleNotFoundError:
        especificacao = None
    if especificacao is None or not isinstance(especificacao.loader, ExtensionFileLoader):
        parser.error("execute o runner com o Python que tem o núcleo Jim instalado")
    logs = args.logs.resolve()
    logs.mkdir(parents=True, exist_ok=True)
    raiz_temporaria = Path(gettempdir()).resolve()
    if raiz_temporaria == fonte or fonte in raiz_temporaria.parents:
        raiz_temporaria = fonte.parent
    with TemporaryDirectory(prefix="jim-mutacao-reproducao-", dir=raiz_temporaria) as temporario:
        return campanha(fonte, Path(temporario).resolve(), logs, args.mutantes or MUTANTES,
                        Path(especificacao.origin).resolve())


if __name__ == "__main__":
    sys.exit(main())
