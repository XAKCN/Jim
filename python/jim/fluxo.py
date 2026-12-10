"""Coordena a preparação, o fecho e a reprodução."""

import os

from . import _core, registro
from .arquivos import (
    ErroArquivos,
    PadraoSemArquivos,
    gravar_atomico,
    inventariar_restantes,
    resolver_arquivos,
)
from .executor import copiar, executar_criterios

_ORDEM_VEREDITOS = ("PASS", "UNPROVEN", "UNKNOWN", "FAIL")
_PASTAS_REPRODUCAO = ("TMPDIR", "HOME", "XDG_CACHE_HOME", "XDG_CONFIG_HOME")


def ler_contrato(caminho):
    try:
        return caminho.read_bytes()
    except (FileNotFoundError, NotADirectoryError):
        raise ErroArquivos(
            f"J-CLI: contrato não encontrado: {str(caminho)!r} "
            "(crie um jim.json; exemplo pronto em exemplos/minimo/)"
        ) from None


def _executar_observando_inventario(copia, antes, documento, ambiente=None):
    """Executa os critérios e preserva divergência intermediária se o fim igualar o início."""
    divergente = None
    final = None

    def ao_inventariar(atual):
        nonlocal divergente, final
        final = atual
        if divergente is None and atual != antes:
            divergente = atual

    execucoes = executar_criterios(
        copia, antes, documento, ambiente=ambiente, ao_inventariar=ao_inventariar
    )
    if final is None:
        final = inventariar_restantes(copia, antes)
    depois = divergente if (divergente is not None and final == antes) else final
    return execucoes, depois


def provar(raiz, contrato, fecho, cadeia, *, ao_concluir=None, ao_rejeitar=None):
    dados = ler_contrato(contrato)
    documento = _core.json_estrito(dados)
    caminhos = resolver_arquivos(raiz, documento)
    try:
        _core.validar_contrato(documento, caminhos)
    except _core.EntradaInvalida as erro:
        if ao_rejeitar is not None:
            ao_rejeitar(erro, documento, caminhos)
        raise
    try:
        relativo = contrato.relative_to(raiz).as_posix()
    except ValueError:
        raise ErroArquivos("R-3.13: contrato fora da raiz do candidato") from None
    _core.validar_caminho(relativo)

    saidas = {fecho, cadeia, registro.caminho_trava(cadeia).resolve()}
    entradas = {contrato, *(raiz / p for p in caminhos)}
    if len(saidas) != 3 or saidas & entradas:
        raise ErroArquivos("R-3.13: arquivos de saída conflitam com o candidato ou entre si")

    inventario = _core.inventariar(str(raiz), caminhos)
    with copiar(raiz, inventario) as (copia, executados):
        execucoes, depois = _executar_observando_inventario(copia, executados, documento)
    montado = _core.montar_fecho(
        dados, relativo, execucoes, executados, depois,
        _core.sha256_hex(ler_contrato(contrato)), {},
    )
    evento = {
        "fecho_sha256": montado["sha256"],
        "candidato": montado["fecho"]["candidato"],
        "veredito": montado["veredito"],
    }
    with registro.preparar_evento(cadeia, {"tipo": "fecho", **evento}) as ancora:
        gravar_atomico(fecho, montado["dados"])
    if ao_concluir is not None:
        ao_concluir(montado["fecho"], documento["criterios"])
    return {**evento, "ancora_cadeia": ancora}


def observar_atuais(raiz, dados):
    try:
        documento = _core.json_estrito(dados)
        caminhos = resolver_arquivos(raiz, documento)
        return documento, _core.inventariar(str(raiz), caminhos)
    except _core.EntradaInvalida as erro:
        # O verificador recebe os bytes originais e decide sobre o desacordo.
        if not str(erro).startswith(("R-5.16: ", "J-C1: ", "J-C2: ")):
            raise
        return None, {}
    except PadraoSemArquivos:
        return None, {}


def reproduzir_em(copia, antes, documento):
    ambiente = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    ambiente.pop("PYTHONHASHSEED", None)
    for nome in _PASTAS_REPRODUCAO:
        pasta = copia.parent / nome
        pasta.mkdir()
        ambiente[nome] = str(pasta)
    execucoes, depois = _executar_observando_inventario(copia, antes, documento, ambiente=ambiente)
    return {
        "inventario_antes": antes,
        "execucoes": execucoes,
        "inventario_depois": depois,
    }


def sem_duracao(execucoes):
    return [{chave: valor for chave, valor in execucao.items() if chave != "duracao_s"}
            for execucao in execucoes]


def verificar(raiz, contrato, fecho, ancora, reproduzir, contrato_sha256=None):
    if reproduzir:
        faltam = [opcao for opcao, valor in (("--contrato-sha256", contrato_sha256),
                                            ("--ancora", ancora)) if valor is None]
        if faltam:
            return None, f"J-N1: --reproduzir exige {' e '.join(faltam)}"
    dados_contrato = ler_contrato(contrato)
    if contrato_sha256 is not None and _core.sha256_hex(dados_contrato) != contrato_sha256:
        return None, "J-N2: SHA-256 do contrato difere de --contrato-sha256"
    dados_fecho = fecho.read_bytes()
    documento, atuais = observar_atuais(raiz, dados_contrato)
    preliminar = _core.verificar_fecho(dados_fecho, dados_contrato, atuais, ancora=ancora)
    if preliminar["veredito"] == "PASS":
        raise RuntimeError("veredito inesperado antes da reprodução")
    if not reproduzir or preliminar["veredito"] != "UNPROVEN":
        return preliminar, preliminar["motivo"]

    inventario = _core.json_estrito(dados_fecho)["arquivos"]
    resultados = []
    observacoes = []
    for _ in range(2):
        with copiar(raiz, inventario) as (copia, antes):
            reproducao = reproduzir_em(copia, antes, documento)
            _, atuais = observar_atuais(raiz, dados_contrato)
            resultados.append(_core.verificar_fecho(dados_fecho, dados_contrato, atuais,
                                                    reproducao, ancora))
            observacoes.append(reproducao["execucoes"])

    pior = max(resultados, key=lambda resultado: _ORDEM_VEREDITOS.index(resultado["veredito"]))
    if pior["veredito"] == "UNPROVEN":
        return pior, f"J-N3: {pior['motivo']}"
    if pior["veredito"] != "PASS":
        return pior, pior["motivo"]
    if not _core.iguais(*resultados):
        return preliminar, "J-N3: resultados canônicos do núcleo divergem entre as reproduções"
    if not _core.iguais(*(sem_duracao(execucoes) for execucoes in observacoes)):
        return preliminar, "J-N3: execuções observadas divergem entre as reproduções"
    return pior, (
        f"PASS = contrato reproduzido (sha256 {contrato_sha256}, "
        "2 reproduções idênticas em cópias e ambientes separados). "
        "O isolamento do sistema de arquivos não é garantido além das pastas descartáveis. "
        "Caminhos absolutos fora delas continuam compartilhados. "
        "PASS só é confiável com instrumentos revisados por quem verifica. "
        "Isso não atesta que a afirmação em linguagem natural é verdadeira."
    )
