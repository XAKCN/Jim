"""Interface de linha de comando do Jim."""

import argparse
from contextlib import suppress
import json
import os
import re
import select
import signal
import sys
from pathlib import Path

from . import __version__, _core, apresentacao, fluxo, registro
from .arquivos import ErroArquivos

_ERRO = 4
_SEM_REPRODUCAO = {"FAIL": 1, "UNKNOWN": 2, "UNPROVEN": 3}
_COM_REPRODUCAO = {"PASS": 0, **_SEM_REPRODUCAO}
_LIMITE_RESUMO = 512
_R34 = "R-3.4: controles negativos exigem alterações de artefatos do critério: "
_COLUNAS_RESUMO = (
    "Colunas: critério, gate, motivo, esperado, observado, observado é stdout, aviso, exit, stderr, controles"
)
_COLUNAS_CONTROLE = "Controle negativo (na ordem): alterado, exit, observado, observado é stdout, stderr"


class ErroUso(ValueError):
    pass


class ErroControleNegativo(ErroUso):
    def __init__(self, mensagem, detalhes):
        super().__init__(mensagem)
        self.detalhes = detalhes


class Parser(argparse.ArgumentParser):
    def __init__(self, *args, **kwargs):
        loop = kwargs.pop("loop", False)
        super().__init__(*args, add_help=False, **kwargs)
        ajuda = {"action": AjudaLoop, "nargs": 0} if loop else {"action": "help"}
        self.add_argument("-h", "--help", **ajuda, help="Mostra esta ajuda e sai.")

    def error(self, message):
        raise ErroUso(f"J-CLI: {message}")


def ler_ancora(texto):
    correspondencia = re.fullmatch(r"([0-9]+):([a-f0-9]{64})", texto)
    if correspondencia is None:
        raise argparse.ArgumentTypeError("âncora deve ter o formato N:HEX")
    n, cabeca = correspondencia.groups()
    return {"n": int(n), "cabeca": cabeca}


def ler_sha256(texto):
    if re.fullmatch(r"[0-9a-f]{64}", texto) is None:
        raise argparse.ArgumentTypeError("SHA-256 deve ter 64 dígitos hexadecimais minúsculos")
    return texto


class AjudaLoop(argparse.Action):
    def __call__(self, parser, namespace, values, option_string=None):
        with open(sys.stdout.fileno(), "w", encoding=sys.stdout.encoding,
                  errors=sys.stdout.errors, closefd=False) as saida:
            parser.print_help(saida)
        parser.exit(_ERRO)


def positivo(texto):
    digitos = texto.lstrip("0")
    if re.fullmatch(r"[0-9]{1,16}", digitos) and 1 <= int(digitos) < 1 << 53:
        return int(digitos)
    raise argparse.ArgumentTypeError("esperado um inteiro positivo")


def ler_controle(texto):
    criterio, separador, indice = texto.rpartition(":")
    if criterio and separador:
        return criterio, positivo(indice)
    raise argparse.ArgumentTypeError("controle deve ter o formato CRITÉRIO:ÍNDICE")


def parser_cli():
    parser = Parser(prog="jim", description="Registra evidências e verifica provas reproduzíveis.")
    parser.add_argument("--version", action="version", version=f"jim {__version__}",
                        help="Mostra a versão e sai.")
    comandos = parser.add_subparsers(dest="comando", required=True)
    ajuda_provar = "Executa os instrumentos e grava o fecho e a cadeia."
    ajuda_verificar = "Confere o fecho com o contrato e os arquivos atuais."
    provar = comandos.add_parser("provar", help=ajuda_provar, description=ajuda_provar)
    verificar = comandos.add_parser("verificar", help=ajuda_verificar, description=ajuda_verificar)
    for comando in (provar, verificar):
        comando.add_argument("--raiz", type=Path, default=Path("."),
                             help="Diretório do candidato (padrão: diretório atual).")
        comando.add_argument("--contrato", type=Path,
                             help="Caminho do contrato (padrão: RAIZ/jim.json).")
        comando.add_argument("--fecho", type=Path,
                             help="Caminho do fecho (padrão: RAIZ/.jim/fecho.json).")
    provar.add_argument("--cadeia", type=Path,
                        help="Caminho da cadeia (padrão: RAIZ/.jim/cadeia.jsonl).")
    verificar.add_argument("--ancora", metavar="HEX", type=ler_sha256,
                           help="SHA-256 esperado do fecho.")
    verificar.add_argument("--contrato-sha256", metavar="HEX", type=ler_sha256,
                           help="SHA-256 esperado do contrato, obtido fora do candidato.")
    verificar.add_argument("--reproduzir", action="store_true",
                           help="Reexecuta os instrumentos duas vezes. Exige --contrato-sha256 e --ancora.")
    loop = comandos.add_parser("loop", loop=True, help="Constrói, prova e revisa em rodadas.")
    for opcao in ("agentes", "meta", "contrato"):
        loop.add_argument(f"--{opcao}", type=Path, required=True)
    loop.add_argument("--contrato-sha256", type=ler_sha256, required=True)
    loop.add_argument("--controle", type=ler_controle)
    loop.add_argument("--raiz", type=Path, default=Path("."))
    loop.add_argument("--saida", type=Path)
    loop.add_argument("--orcamento-rodadas", type=positivo)
    loop.add_argument("--transformer", choices=("1", "2"), default="1")
    loop.add_argument("--sondas-auxiliares", type=Path)
    ajuda_cadeia = "Opera sobre a cadeia de registros."
    cadeia = comandos.add_parser("cadeia", help=ajuda_cadeia, description=ajuda_cadeia)
    subcomandos = cadeia.add_subparsers(required=True)
    ajuda_conferir = "Confere a integridade da cadeia e a âncora, se fornecida."
    conferir = subcomandos.add_parser("verificar", help=ajuda_conferir, description=ajuda_conferir)
    conferir.add_argument("arquivo", metavar="ARQ", type=Path, help="Arquivo JSONL da cadeia.")
    conferir.add_argument("--ancora", metavar="N:HEX", type=ler_ancora,
                          help="Número e hash esperados da cabeça da cadeia.")
    conferir.add_argument("--loop", action="store_true", help="Exige gênese e revisão terminal do loop.")
    return parser


def valor_resumido(valor):
    eh_texto = isinstance(valor, str)
    texto = valor if eh_texto else repr(valor)
    dados = texto.encode("utf-8")
    if len(dados) <= _LIMITE_RESUMO:
        return repr(texto) if eh_texto else texto
    metade = _LIMITE_RESUMO // 2
    inicio = dados[:metade].decode("utf-8", errors="ignore")
    fim = dados[-metade:].decode("utf-8", errors="ignore")
    if eh_texto:
        inicio, fim = repr(inicio), repr(fim)
    return f"{inicio} [truncado no meio, {len(dados)} bytes no total] {fim}"


def resultado_resumido(gate):
    return _formatar_resultado(*campos_resultado(gate))


def campos_resultado(gate):
    resultado = "aprovado no gate" if gate["resultado"] == "PASS" else gate["resultado"]
    return resultado, valor_resumido(gate["motivo"]) if gate["motivo"] is not None else "nenhum"


def _formatar_resultado(resultado, motivo):
    return f"{resultado}. Motivo: {motivo}"


def campos_observado(execucao):
    if execucao["saida"] is None:
        return valor_resumido(execucao["stdout"]), True
    return valor_resumido(execucao["saida"]), False


def _formatar_observado(observado, eh_stdout):
    rotulo = "Observado (stdout)" if eh_stdout else "Observado"
    return f"{rotulo}: {observado}"


def _entradas_resumo(fecho, criterios):
    for execucao in fecho["execucoes"]:
        nome = execucao["criterio"]
        criterio = criterios[nome]
        esperado = valor_resumido(criterio["esperado"]) if "esperado" in criterio else criterio["regra"]
        observado, eh_stdout = campos_observado(execucao)
        aviso = ""
        if (execucao["saida"] is not None and "esperado" in criterio
                and not _core.iguais(criterio["esperado"], execucao["saida"])
                and esperado == observado):
            aviso = "ATENÇÃO: esperado e observado diferem no trecho omitido (veja o fecho)"
        controles = [
            (c["alterado"], c["exit_code"], *campos_observado(c), valor_resumido(c["stderr"]))
            for c in execucao.get("controles_negativos", ())
        ]
        yield (nome, *campos_resultado(fecho["gate"]["criterios"][nome]), esperado, observado,
               eh_stdout, aviso, execucao["exit_code"], valor_resumido(execucao["stderr"]), controles)


def _formatar_entradas(entradas):
    for nome, gate, motivo, esperado, observado, eh_stdout, aviso, exit_code, stderr, controles in entradas:
        yield f"Critério {nome!r}: {_formatar_resultado(gate, motivo)}"
        detalhe = f" | {aviso}" if aviso else ""
        yield (f"  Esperado: {esperado} | {_formatar_observado(observado, eh_stdout)}{detalhe}"
               f" | exit {exit_code} | stderr: {stderr}")
        for indice, (alterado, exit_c, observado_c, eh_stdout_c, stderr_c) in enumerate(controles, 1):
            yield (f"  Controle negativo {indice}: alterado={str(alterado).lower()}"
                   f" | exit {exit_c} | {_formatar_observado(observado_c, eh_stdout_c)} | stderr: {stderr_c}")


def linhas_resumo(caminho, fecho, criterios):
    veredito = fecho["veredito"]
    yield f"Veredito: {veredito} (exit {_SEM_REPRODUCAO[veredito]})"
    yield f"Fecho: {str(caminho)!r}"
    gate = fecho["gate"]
    reprovados = sum(gate["criterios"][e["criterio"]]["resultado"] != "PASS" for e in fecho["execucoes"])
    yield f"Critérios: {len(fecho['execucoes'])}; não aprovados no gate: {reprovados}"
    for chave, rotulo in (("contrato", "Contrato"), ("integracao", "Integração")):
        if gate[chave]["resultado"] != "PASS":
            yield f"{rotulo}: {resultado_resumido(gate[chave])}"
    entradas = list(_entradas_resumo(fecho, criterios))
    if reprovados < 2:
        yield from _formatar_entradas(entradas)
        return
    linhas = list(_formatar_entradas(entradas))
    original = "\n".join(linhas).encode("utf-8")
    compacto = b"\n".join([_COLUNAS_RESUMO.encode(), _COLUNAS_CONTROLE.encode(),
                           *(apresentacao.json_bytes(e) for e in entradas)])
    if apresentacao.menor(original, compacto) == compacto:
        compactas = compacto.decode().split("\n")
        if _compactas_cabem_no_stderr(compactas, linhas):
            linhas = compactas
    yield from linhas


def _compactas_cabem_no_stderr(compactas, linhas):
    codificacao = getattr(sys.stderr, "encoding", None) or "utf-8"
    if codificacao.lower() == "utf-8":
        return True
    if "\n".encode(codificacao) != b"\n":
        return False
    try:
        dados = [(linha + "\n").encode(codificacao) for linha in compactas]
    except UnicodeEncodeError:
        return False
    if any(dado.decode(codificacao) != linha + "\n" for dado, linha in zip(dados, compactas)):
        return False
    tamanho_original = sum(len((linha + "\n").encode(codificacao, errors="backslashreplace")) for linha in linhas)
    return sum(map(len, dados)) < tamanho_original


def expandir_resumo(texto):
    """Restaura o resumo de referência a partir das linhas JSON de `jim provar`."""
    linhas = texto.split("\n")
    indice = 3
    while indice < len(linhas) and linhas[indice].startswith(("Contrato: ", "Integração: ")):
        indice += 1
    if linhas[indice:indice + 2] != [_COLUNAS_RESUMO, _COLUNAS_CONTROLE]:
        return texto
    fim = linhas[-1] == ""
    registros = linhas[indice + 2:-1] if fim else linhas[indice + 2:]
    expandidas = _formatar_entradas(map(json.loads, registros))
    return "\n".join([*linhas[:indice], *expandidas]) + ("\n" if fim else "")


def apresentar_verificacao(resultado, original):
    """Tenta compactar a linha JSON canônica de verificação para um adaptador."""
    criterios = (resultado.get("gate") or {}).get("criterios", {})
    if sum(c["resultado"] in ("FAIL", "UNKNOWN") for c in criterios.values()) < 2:
        return original
    caminho = ("gate", "criterios")
    compacto = apresentacao.agrupar_campo(resultado, caminho)
    expandido = apresentacao.expandir_campo(compacto, caminho)
    if _core.json_canonico(expandido) + b"\n" != original:
        return original
    return apresentacao.menor(original, _core.json_canonico(compacto) + b"\n")


def imprimir_detalhes(linhas):
    if sys.stderr is None:
        return
    with suppress(OSError):
        sys.stderr.flush()
        codificacao = sys.stderr.encoding or "utf-8"
        # Uma falha de escrita não deve deixar dados para o Python descarregar ao sair.
        for linha in linhas:
            dados = (linha + "\n").encode(codificacao, errors="backslashreplace")
            while dados:
                try:
                    escritos = os.write(2, dados)
                except BlockingIOError:
                    # Pipe não bloqueante cheio: espera o leitor, no máximo 5 s por tentativa.
                    if not select.select([], [2], [], 5)[1]:
                        return
                    continue
                if escritos == 0:
                    return
                dados = dados[escritos:]


def detalhar_contrato_rejeitado(erro, documento, caminhos):
    mensagem = str(erro)
    if not mensagem.startswith(_R34):
        return
    criterio = documento["criterios"][mensagem[len(_R34):]]
    controles = criterio["controles_negativos"]
    dependencias = set(criterio.get("depende_de", caminhos))
    detalhes = []
    if not isinstance(controles, list):
        detalhes.append("controles_negativos deve ser uma lista.")
    elif not controles:
        detalhes.append("Lista vazia de controles_negativos.")
    else:
        for indice, controle in enumerate(controles, 1):
            if not isinstance(controle, dict):
                detalhes.append(f"Controle {indice} deve ser um objeto de alterações.")
                continue
            if not controle:
                detalhes.append(f"Controle {indice} vazio.")
            for chave, valor in controle.items():
                motivos = []
                if chave.endswith(".py"):
                    motivos.append("termina em .py. Código ou instrumento não pode ser alterado")
                if chave not in dependencias:
                    motivos.append("fora de depende_de")
                if valor is not None and not isinstance(valor, str):
                    motivos.append("valor deve ser texto ou nulo")
                if motivos:
                    detalhes.append(f"Controle {indice}, chave {chave!r}: " + ", ".join(motivos))
    detalhes.append("Use arquivos de entrada sem a extensão .py listados em depende_de "
                    "(por padrão, os arquivos resolvidos do candidato). Informe ao menos um controle "
                    "com uma alteração. Use texto para substituir ou nulo para remover o arquivo.")
    raise ErroControleNegativo(mensagem, detalhes) from erro


def executar(args):
    if args.comando == "cadeia":
        resultado = registro.verificar(args.arquivo, args.ancora, loop=args.loop)
        if not resultado["integra"] or resultado["ancorada"] is False:
            codigo = 1
        else:
            codigo = 0 if resultado["ancorada"] is True else 3
        return resultado, codigo, resultado["erro"]

    try:
        raiz = args.raiz.resolve(strict=True)
    except (FileNotFoundError, NotADirectoryError):
        raise ErroUso(f"J-CLI: diretório de --raiz não encontrado: {str(args.raiz.absolute())!r}") from None
    if not raiz.is_dir():
        raise ErroUso(f"J-CLI: --raiz não é um diretório: {str(raiz)!r}")
    if args.comando == "loop":
        resultado = executar_loop(args, raiz)
        return resultado, _SEM_REPRODUCAO[resultado["veredito"]], None
    # A releitura das entradas deve observar também uma troca de symlink.
    contrato = (args.contrato or raiz / "jim.json").absolute()
    fecho = args.fecho or raiz / ".jim" / "fecho.json"
    if args.comando == "provar":
        fecho = fecho.resolve()
        cadeia = (args.cadeia or raiz / ".jim" / "cadeia.jsonl").resolve()
        resultado = fluxo.provar(
            raiz, contrato, fecho, cadeia,
            ao_concluir=lambda documento, criterios: imprimir_detalhes(linhas_resumo(fecho, documento, criterios)),
            ao_rejeitar=detalhar_contrato_rejeitado,
        )
        return resultado, _SEM_REPRODUCAO[resultado["veredito"]], None

    resultado, motivo = fluxo.verificar(raiz, contrato, fecho, args.ancora, args.reproduzir,
                                         contrato_sha256=args.contrato_sha256)
    if resultado is None:
        return None, _SEM_REPRODUCAO["UNPROVEN"], motivo
    codigos = _COM_REPRODUCAO if args.reproduzir and resultado["reproducao"] is not None else _SEM_REPRODUCAO
    return resultado, codigos[resultado["veredito"]], motivo


def executar_loop(args, raiz):
    sinal_recebido = None

    def interromper(sinal, _quadro):
        nonlocal sinal_recebido
        # Um segundo sinal não deve interromper o recolhimento em curso.
        if sinal_recebido is None:
            sinal_recebido = sinal
            raise KeyboardInterrupt

    sinais = (getattr(signal, nome) for nome in ("SIGTERM", "SIGHUP") if hasattr(signal, nome))
    anteriores = {}
    try:
        for sinal in sinais:
            anterior = signal.getsignal(sinal)
            if anterior == signal.SIG_IGN:
                continue
            anteriores[sinal] = anterior
            signal.signal(sinal, interromper)
        return fluxo.loop(args, raiz)
    except KeyboardInterrupt:
        if sinal_recebido is not None:
            imprimir_detalhes((f"J-L3: jim loop interrompido por {signal.Signals(sinal_recebido).name}",))
            raise SystemExit(_ERRO) from None
        raise
    finally:
        for sinal, anterior in anteriores.items():
            signal.signal(sinal, anterior)


def diagnosticar(mensagem):
    if sys.stderr is None:
        return
    print(mensagem.split("\n", 1)[0], file=sys.stderr)


def main(argv=None) -> int:
    try:
        # SIG_IGN faz o sistema descartar o status de saída dos filhos.
        if hasattr(signal, "SIGCHLD"):
            signal.signal(signal.SIGCHLD, signal.SIG_DFL)
        args = parser_cli().parse_args(argv)
        resultado, codigo, motivo = executar(args)
        linha = _core.json_canonico(resultado) + b"\n" if resultado is not None else None
        if motivo is not None:
            diagnosticar(motivo)
        if linha is not None:
            sys.stdout.buffer.write(linha)
        return codigo
    except SystemExit as saida:
        return saida.code
    except ErroControleNegativo as erro:
        diagnosticar(str(erro))
        imprimir_detalhes(erro.detalhes)
    except (ErroUso, ErroArquivos, _core.EntradaInvalida, _core.NaoImplementado) as erro:
        diagnosticar(str(erro))
    except OSError as erro:
        diagnosticar(f"J-IO: erro de sistema ({erro.strerror or type(erro).__name__})")
    except Exception as erro:
        diagnosticar(f"J-0: falha interna ({type(erro).__name__})")
    return _ERRO


if __name__ == "__main__":
    sys.exit(main())
