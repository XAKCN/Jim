"""Coordena a preparação, o fecho e a reprodução."""

from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from . import _core, agentes, registro, sondas
from .arquivos import (
    ErroArquivos,
    PadraoSemArquivos,
    caminho_regular,
    gravar_atomico,
    resolver_arquivos,
)
from .executor import ambiente_instrumentos, copiar, executar_criterios

_ORDEM_VEREDITOS = ("PASS", "UNPROVEN", "UNKNOWN", "FAIL")


def ler_contrato(caminho):
    try:
        return caminho.read_bytes()
    except (FileNotFoundError, NotADirectoryError):
        raise ErroArquivos(
            f"J-CLI: contrato não encontrado: {str(caminho)!r} "
            "(crie um jim.json; exemplo pronto em exemplos/minimo/)"
        ) from None


def provar(raiz, contrato, fecho, cadeia, *, ao_concluir=None, ao_rejeitar=None,
           loop=None, ancora=None, contrato_fixado=None, inicio_v2=None):
    origem_contrato = contrato.resolve() if contrato_fixado is None else contrato
    dados = ler_contrato(origem_contrato) if contrato_fixado is None else contrato_fixado
    documento = _core.json_estrito(dados)
    caminhos = resolver_arquivos(raiz, documento)
    try:
        _core.validar_contrato(documento, caminhos)
    except _core.EntradaInvalida as erro:
        if ao_rejeitar is not None:
            ao_rejeitar(erro, documento, caminhos)
        raise
    try:
        relativo = origem_contrato.relative_to(raiz).as_posix()
    except ValueError:
        raise ErroArquivos("R-3.13: contrato fora da raiz do candidato") from None
    _core.validar_caminho(relativo)

    saidas = {fecho, cadeia, registro.caminho_trava(cadeia).resolve()}
    entradas = {origem_contrato, *(raiz / p for p in caminhos)}
    if len(saidas) != 3 or saidas & entradas:
        raise ErroArquivos("R-3.13: arquivos de saída conflitam com o candidato ou entre si")

    inventario = _core.inventariar(str(raiz), caminhos)
    if loop is not None and inventario != loop["arquivos"]:
        raise ErroArquivos("J-L2: árvore selada diverge da prova")
    with copiar(raiz, inventario) as (copia, executados):
        execucoes, depois = executar_criterios(
            copia, executados, documento, ambiente=ambiente_instrumentos(),
        )
    montado = _core.montar_fecho(
        dados, relativo, execucoes, executados, depois,
        _core.sha256_hex(ler_contrato(contrato) if contrato_fixado is None else dados), {},
    )
    evento = {
        "fecho_sha256": montado["sha256"],
        "candidato": montado["fecho"]["candidato"],
        "veredito": montado["veredito"],
    }
    evento_cadeia = {"tipo": "fecho", **evento}
    if loop is not None:
        reprovados = []
        if montado["veredito"] in ("FAIL", "UNKNOWN"):
            gate = montado["fecho"]["gate"]
            reprovados = [[nome, criterio["motivo"]] for nome, criterio in gate["criterios"].items()
                          if criterio["resultado"] in ("FAIL", "UNKNOWN")]
            if not reprovados:
                reprovados = [[None, gate["contrato"]["motivo"] or gate["integracao"]["motivo"]]]
        if inicio_v2 is not None:
            # Fecho canônico e observações vinculados à mesma árvore.
            reprovados.sort(key=lambda item: item[0] or "")
            agentes.recolher_descendentes()
            loop = {**loop, "fecho_utf8": montado["dados"].decode("utf-8"),
                    "sondas": sondas.executar(raiz, inventario, inicio_v2, montado["sha256"],
                                            evento["candidato"], documento)}
        evento_cadeia["loop"] = {**loop, "reprovados": reprovados}
    with registro.preparar_evento(cadeia, evento_cadeia, ancora) as ancora:
        gravar_atomico(fecho, montado["dados"])
    if ao_concluir is not None:
        ao_concluir(montado["fecho"], documento["criterios"])
    return {**evento, "ancora_cadeia": ancora}


def conferir_publicados(saida, rodada, contrato, fecho_sha256):
    pasta = f"rodadas/{rodada}"
    fecho = caminho_regular(saida, f"{pasta}/fecho.json")
    dados = fecho.read_bytes() if fecho is not None else b""
    if _core.sha256_hex(dados) != fecho_sha256:
        raise ErroArquivos("J-L2: fecho publicado diverge de fecho_sha256")
    artefato = saida / pasta / "artefato"
    if agentes.medir(artefato, resolver_arquivos(artefato, contrato)) != _core.json_estrito(dados)["arquivos"]:
        raise ErroArquivos("J-L4: artefato publicado diverge do fecho")


def loop(args, raiz):
    agentes.proteger_loop()
    try:
        return _rodar_loop(args, raiz)
    finally:
        # Uma interrupção pode chegar durante o recolhimento de uma etapa.
        agentes.recolher_descendentes()


def _rodar_loop(args, raiz):
    config = agentes.ler_config(args.agentes)
    v2 = args.transformer == "2"
    if not v2 and args.sondas_auxiliares is not None:
        raise ErroArquivos("J-L8: sondas auxiliares exigem --transformer 2")
    orcamento = (args.orcamento_rodadas or 4) if v2 else args.orcamento_rodadas
    if v2 and not 1 <= orcamento <= 20:
        raise ErroArquivos("J-L8: orçamento v2 deve ser de 1 a 20 rodadas")
    try:
        meta = args.meta.read_bytes().decode("utf-8")
    except UnicodeDecodeError as erro:
        raise ErroArquivos("J-L1: meta deve ser UTF-8") from erro
    dados = ler_contrato(args.contrato)
    hc = _core.sha256_hex(dados)
    if hc != args.contrato_sha256:
        raise ErroArquivos("J-N2: SHA-256 do contrato difere de --contrato-sha256")
    contrato = _core.json_estrito(dados)
    caminhos = resolver_arquivos(raiz, contrato)
    for opcao, arquivo in (("--contrato", args.contrato), ("--agentes", args.agentes)):
        if any((raiz / p).samefile(arquivo) for p in caminhos):
            raise ErroArquivos(f"J-L4: globs do contrato incluem o arquivo de {opcao}")
    _core.validar_contrato(contrato, caminhos)
    criterios = contrato["criterios"]
    controle = args.controle or next(((k, 1) for k, c in criterios.items() if c.get("controles_negativos")), None)
    nome, indice = controle or ("", 0)
    controles = criterios.get(nome, {}).get("controles_negativos", [])
    if not 1 <= indice <= len(controles):
        raise ErroArquivos("J-L2: controle inexistente")
    artefato, inventario = raiz, agentes.medir(raiz, caminhos)
    especificacoes = sondas.ler_config(args.sondas_auxiliares, [raiz / p for p in inventario]) if v2 else None
    identificador = uuid4().hex
    saida = (args.saida or raiz / ".jim/loop" / identificador).resolve()
    if saida.is_relative_to(raiz) and not saida.is_relative_to(raiz / ".jim"):
        raise ErroArquivos("J-L4: --saida dentro da raiz deve ficar em .jim/")
    saida.mkdir(parents=True)
    cadeia = saida / "cadeia.jsonl"
    construtor, juizes = config["construtor"], config["juizes"]
    inicio = {"tipo": "loop", "esquema": "jim-loop/2" if v2 else "jim-loop/1", "id": identificador, "meta": meta,
              "contrato_utf8": dados.decode("utf-8"), "contrato_sha256": hc, "semente": inventario,
              "controle": {"criterio": nome, "indice": indice}, "orcamento_rodadas": orcamento,
              "perfis": {"construtor": construtor["perfil"], "juizes": {j["papel"]: j["perfil"] for j in juizes}}}
    if v2:
        inicio["sondas"] = especificacoes
    with registro.preparar_evento(cadeia, inicio, {"n": 0, "cabeca": _core.GENESE}) as ancora:
        pass
    rodada, feedback = 0, None
    while True:
        rodada += 1
        pasta = saida / "rodadas" / str(rodada)
        with TemporaryDirectory(prefix="jim-construtor-") as temporario:
            entrada = Path(temporario) / "entrada"
            with copiar(artefato, inventario, entrada / "artefato", privado=True) as (editavel, _):
                autor = agentes.construir(construtor, entrada, editavel, inicio, rodada, inventario, feedback)
                inventario = agentes.medir(editavel, resolver_arquivos(editavel, contrato))
                with copiar(editavel, inventario, pasta / "artefato") as (artefato, _):
                    pass
        fixado = artefato / ".jim/contrato.json"
        gravar_atomico(fixado, dados, sincronizar=False)
        try:
            prova = provar(artefato, fixado, pasta / "fecho.json", cadeia, ancora=ancora, contrato_fixado=dados,
                           loop={"rodada": rodada, "contrato_sha256": hc, "arquivos": inventario, "construtor": autor},
                           inicio_v2=inicio if v2 else None)
        finally:
            # O construtor edita os instrumentos, que também podem deixar descendentes.
            agentes.recolher_descendentes()
        observados = []
        if prova["veredito"] == "UNPROVEN":
            observados = agentes.julgar_lote(juizes, inicio, artefato, inventario, controles[indice - 1])
        revisao = None

        def preparar_revisao(dados_cadeia):
            nonlocal revisao
            revisao = _core.preparar_revisao(dados_cadeia, observados)
            return revisao

        with registro.preparar_evento(cadeia, preparar_revisao, prova["ancora_cadeia"]) as ancora:
            pass
        progresso = revisao["progresso"]
        if not progresso["continua"]:
            conferir_publicados(saida, rodada, contrato, prova["fecho_sha256"])
            resultado = {"saida": str(saida), "rodada": rodada, "motivo": progresso["motivo"],
                         "veredito": revisao["veredito_combinado"], "fecho_sha256": prova["fecho_sha256"],
                         "ancora_cadeia": ancora}
            if v2:
                checkpoint = revisao["transformer"]["checkpoint"]
                if checkpoint is not None:
                    conferir_publicados(saida, checkpoint["rodada"], contrato, checkpoint["fecho_sha256"])
                resultado["checkpoint"] = checkpoint
            return resultado
        chaves = ("rodada", "fecho_sha256", "criticas", "transformer") if v2 else ("rodada", "fecho_sha256", "criticas")
        feedback = agentes.json_linha({k: revisao[k] for k in chaves})
        if v2:
            checkpoint = revisao["transformer"]["checkpoint"]
            conferir_publicados(saida, checkpoint["rodada"], contrato, checkpoint["fecho_sha256"])
            artefato = saida / "rodadas" / str(checkpoint["rodada"]) / "artefato"
            inventario = agentes.medir(artefato, resolver_arquivos(artefato, contrato))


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
    execucoes, depois = executar_criterios(
        copia, antes, documento, ambiente=ambiente_instrumentos(),
    )
    return {
        "inventario_antes": antes,
        "execucoes": execucoes,
        "inventario_depois": depois,
    }


def sem_duracao(execucoes):
    return [{chave: valor for chave, valor in execucao.items() if chave != "duracao_s"}
            for execucao in execucoes]


def verificar(raiz, contrato, fecho, ancora, reproduzir, contrato_sha256=None):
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
    faltam = [opcao for opcao, valor in (("--contrato-sha256", contrato_sha256),
                                        ("--ancora", ancora)) if valor is None]
    if faltam:
        return preliminar, f"J-N1: --reproduzir exige {' e '.join(faltam)}"

    inventario = _core.json_estrito(dados_fecho)["arquivos"]
    resultados = []
    observacoes = []
    for _ in range(2):
        with copiar(raiz, inventario) as (copia, antes):
            reproducao = reproduzir_em(copia, antes, documento)
        # TMPDIR pode estar dentro da raiz abrangida pelos globs do contrato.
        _, atuais = observar_atuais(raiz, dados_contrato)
        fecho_atual = fecho.read_bytes()
        contrato_atual = ler_contrato(contrato)
        resultados.append(_core.verificar_fecho(fecho_atual, contrato_atual, atuais,
                                                reproducao, ancora))
        observacoes.append(reproducao["execucoes"])
        # Uma alteração durante a execução invalida a checagem preliminar.
        if fecho_atual != dados_fecho or contrato_atual != dados_contrato or atuais != inventario:
            break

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
