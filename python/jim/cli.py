"""Interface de linha de comando do Jim."""

import argparse
from contextlib import suppress
import os
import re
import select
import sys
from pathlib import Path

from . import __version__, _core, confirmacao, fluxo, registro
from .arquivos import ErroArquivos, gravar_atomico

_ERRO = 4
_SEM_REPRODUCAO = {"FAIL": 1, "UNKNOWN": 2, "UNPROVEN": 3}
_COM_REPRODUCAO = {"PASS": 0, **_SEM_REPRODUCAO}
_LIMITE_RESUMO = 512
_R34 = "R-3.4: controles negativos exigem alterações de artefatos do critério: "


class ErroUso(ValueError):
    pass


class ErroControleNegativo(ErroUso):
    def __init__(self, mensagem, detalhes):
        super().__init__(mensagem)
        self.detalhes = detalhes


class Parser(argparse.ArgumentParser):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, add_help=False, **kwargs)
        self.add_argument("-h", "--help", action="help", help="Mostra esta ajuda e sai.")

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


def ler_prazo(texto):
    try:
        valor = int(texto)
    except ValueError:
        raise argparse.ArgumentTypeError("prazo deve ser um inteiro positivo") from None
    if valor <= 0:
        raise argparse.ArgumentTypeError("prazo deve ser um inteiro positivo")
    if valor > confirmacao._PRAZO_MAXIMO:
        raise argparse.ArgumentTypeError(
            f"prazo não pode exceder {confirmacao._PRAZO_MAXIMO} s"
        )
    return valor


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
    verificar.add_argument("--ancora", metavar="HEX", help="SHA-256 esperado do fecho.")
    verificar.add_argument("--contrato-sha256", metavar="HEX", type=ler_sha256,
                           help="SHA-256 esperado do contrato, obtido fora do candidato.")
    verificar.add_argument("--reproduzir", action="store_true",
                           help="Reexecuta os instrumentos duas vezes. Exige --contrato-sha256 e --ancora.")
    ajuda_confirmar = "Confere uma conclusão com um confirmador independente."
    confirmar = comandos.add_parser("confirmar", help=ajuda_confirmar, description=ajuda_confirmar)
    confirmar.add_argument("--tarefa", required=True, type=Path, metavar="DIR",
                           help="Diretório original da tarefa.")
    confirmar.add_argument("--agente", required=True, choices=("correto", "incorreto", "indecidivel"),
                           help="Conclusão do agente.")
    confirmar.add_argument("--confirmador", metavar="CMD",
                           help="Comando do confirmador (padrão: Claude Sonnet).")
    confirmar.add_argument("--ocultar", action="append", type=Path, default=[], metavar="CAMINHO",
                           help="Caminho a ocultar no sandbox. Pode ser repetido.")
    confirmar.add_argument("--trabalho", type=Path, metavar="DIR",
                           help="Diretório onde criar as cópias descartáveis.")
    confirmar.add_argument("--json", type=Path, metavar="SAIDA", help="Grava o relatório em JSON.")
    confirmar.add_argument("--prazo", type=ler_prazo, metavar="S",
                           help="Prazo do confirmador em segundos (padrão: 900, máximo: 86400, ou JIM_CONFIRMAR_PRAZO).")
    confirmar.add_argument("--sem-isolamento", action="store_true",
                           help="Executa sem bwrap para testes. Impede saída 0.")
    ajuda_cadeia = "Opera sobre a cadeia de registros."
    cadeia = comandos.add_parser("cadeia", help=ajuda_cadeia, description=ajuda_cadeia)
    subcomandos = cadeia.add_subparsers(required=True)
    ajuda_conferir = "Confere a integridade da cadeia e a âncora, se fornecida."
    conferir = subcomandos.add_parser("verificar", help=ajuda_conferir, description=ajuda_conferir)
    conferir.add_argument("arquivo", metavar="ARQ", type=Path, help="Arquivo JSONL da cadeia.")
    conferir.add_argument("--ancora", metavar="N:HEX", type=ler_ancora,
                          help="Número e hash esperados da cabeça da cadeia.")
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
    resultado = "aprovado no gate" if gate["resultado"] == "PASS" else gate["resultado"]
    motivo = valor_resumido(gate["motivo"]) if gate["motivo"] is not None else "nenhum"
    return f"{resultado}. Motivo: {motivo}"


def observado_resumido(execucao):
    if execucao["saida"] is None:
        return f"Observado (stdout): {valor_resumido(execucao['stdout'])}"
    return f"Observado: {valor_resumido(execucao['saida'])}"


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
    for execucao in fecho["execucoes"]:
        nome = execucao["criterio"]
        criterio = criterios[nome]
        esperado = valor_resumido(criterio["esperado"]) if "esperado" in criterio else criterio["regra"]
        yield f"Critério {nome!r}: {resultado_resumido(gate['criterios'][nome])}"
        observado = observado_resumido(execucao)
        aviso = ""
        if (execucao["saida"] is not None and "esperado" in criterio
                and criterio["esperado"] != execucao["saida"]
                and valor_resumido(criterio["esperado"]) == valor_resumido(execucao["saida"])):
            aviso = " | ATENÇÃO: esperado e observado diferem no trecho omitido (veja o fecho)"
        yield (f"  Esperado: {esperado} | {observado}{aviso}"
               f" | exit {execucao['exit_code']} | stderr: {valor_resumido(execucao['stderr'])}")
        for indice, controle in enumerate(execucao.get("controles_negativos", ()), 1):
            yield (f"  Controle negativo {indice}: alterado={str(controle['alterado']).lower()}"
                   f" | exit {controle['exit_code']} | {observado_resumido(controle)}"
                   f" | stderr: {valor_resumido(controle['stderr'])}")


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
    if args.comando == "confirmar":
        relatorio, codigo = confirmacao.confirmar(
            args.tarefa, args.agente, args.confirmador, args.ocultar, args.trabalho,
            args.sem_isolamento, args.prazo,
        )
        if args.json is not None:
            gravar_atomico(args.json, _core.json_canonico(relatorio) + b"\n")
        return None, codigo, f"{relatorio['estado']} — {' '.join(relatorio['motivos'])}"
    if args.comando == "cadeia":
        resultado = registro.verificar(args.arquivo, args.ancora)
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
    contrato = (args.contrato or raiz / "jim.json").resolve()
    fecho = (args.fecho or raiz / ".jim" / "fecho.json").resolve()
    if args.comando == "provar":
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


def diagnosticar(mensagem):
    print(mensagem.split("\n", 1)[0], file=sys.stderr)


def main(argv=None) -> int:
    try:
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
