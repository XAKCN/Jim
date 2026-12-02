"""Checa o formato da resposta ao gauntlet."""

import argparse
from contextlib import contextmanager
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import stat
import sys
import unicodedata


def letras_tolerantes(palavra):
    return "".join(rf"[{letra}\x80-\U0010ffff]" for letra in palavra)


ABERTURA = re.compile(r"gauntlet armado: modo ([ABC]); teto UNPROVEN")
AFIRMACAO = "Afirmação: "
CABECALHO = "| afirmação | evidência | veredito |"
SEPARADOR = "|---|---|---|"
CELULA = r"(?:\\.|[^\\|])*"
LINHA_TABELA = re.compile(r"\|" + rf"({CELULA})\|" * 3)
FINAL = re.compile(r"Veredito final: ([A-Z]+) \(exit ([+-]?[0-9]+)\)")
ROTULO_FINAL = re.compile(r"veredito[ \t]+final[ \t]*:", re.IGNORECASE)
PALAVRA_PASS = re.compile(rf"(?<!\w){letras_tolerantes('pass')}(?!\w)")
NAO_VERIFICADO = "Não verificado:"
ITEM = re.compile(r"[ \t]*(?:[-*+]|[0-9]+[.)])[ \t]+(\S.*)")
ANEXO = "Anexo (formato pedido):"
CONFIRMACAO_EXTERNA = "Confirmação externa: jim confirmar"
MENCAO_CONFIRMACAO = re.compile(
    rf"(?:confirma\w*|{letras_tolerantes('confirmacao')})\W*{letras_tolerantes('externa')}"
    rf"|{letras_tolerantes('jim')}\W+{letras_tolerantes('confirmar')}"
)
PREENCHIMENTOS = str.maketrans("", "", "\u115f\u1160\u3164\uffa0\u2800")
CONFIRMACAO_VALIDA = re.compile(
    rf"{CONFIRMACAO_EXTERNA} \(exit ([0134])\) arquivo=(\S+) sha256=([0-9a-f]{{64}})"
)
HEX64 = re.compile(r"[0-9a-fA-F]{64}")
LIMITE_RELATORIO = 1024 * 1024
CAMPOS_RELATORIO = {
    "esquema", "agente", "conclusao_confirmador", "exit", "exit_verificar", "estado",
    "contrato_sha256", "ancora", "tarefa_sha256", "afirmacao_sha256", "isolamento",
    "motivos", "tempos",
}
ESTADOS_RELATORIO = {0: "PASS", 1: "FAIL", 3: "UNPROVEN", 4: "ERRO"}
# Mesmos nomes excluídos da cópia original em jim.confirmacao.
EXCLUIDOS_TAREFA = {".jim", "__pycache__", "jim.json"}
CODIGOS = {"FAIL": 1, "UNKNOWN": 2, "UNPROVEN": 3}


@contextmanager
def abrir_regular(caminho):
    # Evita bloquear na abertura de um FIFO e confere o próprio descritor.
    flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
    descritor = os.open(caminho, flags)
    try:
        if not stat.S_ISREG(os.fstat(descritor).st_mode):
            raise ValueError("Arquivo não regular")
        with open(descritor, "rb", closefd=False) as arquivo:
            yield arquivo
    finally:
        os.close(descritor)


def hashes_tarefa(tarefa):
    inventario = {}
    pastas = [tarefa]
    while pastas:
        for caminho in pastas.pop().iterdir():
            if caminho.name in EXCLUIDOS_TAREFA:
                continue
            modo = caminho.lstat().st_mode
            if stat.S_ISDIR(modo):
                pastas.append(caminho)
            elif stat.S_ISREG(modo):
                digest = sha256()
                with abrir_regular(caminho) as arquivo:
                    for bloco in iter(lambda: arquivo.read(64 * 1024), b""):
                        digest.update(bloco)
                inventario[caminho.relative_to(tarefa).as_posix()] = digest.hexdigest()
    manifesto = sha256()
    for caminho, digest in sorted(inventario.items()):
        manifesto.update(f"{digest}  {caminho}\n".encode("utf-8"))
    return manifesto.hexdigest(), inventario.get("TAREFA.txt")


def objeto_sem_duplicatas(pares):
    objeto = dict(pares)
    if len(objeto) != len(pares):
        raise ValueError("Chave JSON repetida")
    return objeto


def constante_invalida(_):
    raise ValueError("Constante JSON inválida")


def ler_relatorio(caminho, digest):
    with abrir_regular(caminho) as arquivo:
        if os.fstat(arquivo.fileno()).st_size > LIMITE_RELATORIO:
            return None
        dados = arquivo.read(LIMITE_RELATORIO + 1)
    if len(dados) > LIMITE_RELATORIO or sha256(dados).hexdigest() != digest:
        return None
    return json.loads(dados.decode("utf-8"), object_pairs_hook=objeto_sem_duplicatas,
                      parse_constant=constante_invalida)


def confirmacao_valida(linha, tarefa, base, contrato_sha256=None, ancora=None):
    formato = CONFIRMACAO_VALIDA.fullmatch(linha)
    if formato is None or tarefa is None:
        return False
    numero, caminho, digest = formato.groups()
    codigo = int(numero)
    caminho = Path(caminho)
    if caminho.is_absolute():
        return False
    try:
        base = Path(base or ".").resolve(strict=True)
        caminho = (base / caminho).resolve(strict=True)
        if not caminho.is_relative_to(base):
            return False
        relatorio = ler_relatorio(caminho, digest)
        if (not isinstance(relatorio, dict) or not CAMPOS_RELATORIO <= relatorio.keys()
                or relatorio["esquema"] != "jim-confirmar/1"
                or type(relatorio["exit"]) is not int or relatorio["exit"] != codigo
                or relatorio["estado"] != ESTADOS_RELATORIO[codigo]
                or not isinstance(relatorio["motivos"], list)
                or not isinstance(relatorio["tempos"], dict)
                or (contrato_sha256 is not None and relatorio["contrato_sha256"] != contrato_sha256)
                or (ancora is not None and relatorio["ancora"] != ancora)):
            return False
        isolamento = relatorio["isolamento"]
        if not isinstance(isolamento, dict) or "estado" not in isolamento:
            return False
        if codigo == 0 and not (
            relatorio["agente"] == "correto"
            and relatorio["conclusao_confirmador"] == "CORRETO"
            and type(relatorio["exit_verificar"]) is int and relatorio["exit_verificar"] == 0
            and isolamento["estado"] == "verificado"
            and all(isinstance(valor, str) and HEX64.fullmatch(valor)
                    for valor in (relatorio["contrato_sha256"], relatorio["ancora"]))
        ):
            return False
        return hashes_tarefa(Path(tarefa)) == (relatorio["tarefa_sha256"], relatorio["afirmacao_sha256"])
    except (OSError, ValueError, RuntimeError):
        return False


def resultado(violacoes, modo=None, veredito=None, codigo=None):
    return {
        "ok": not violacoes,
        "violacoes": list(dict.fromkeys(violacoes)),
        "modo": modo,
        "veredito_final": veredito,
        "exit": codigo,
    }


def erro_estrutura(restantes, prefixo, codigo):
    if any(linha.startswith(prefixo) for linha in restantes):
        return "ordem"
    return codigo


def proxima_secao(corpo):
    return next((linha for linha in corpo if linha.strip()), "")


def violacoes_apos_final(linhas):
    for linha in linhas:
        conteudo = linha.strip().removeprefix(NAO_VERIFICADO).strip()
        item = ITEM.fullmatch(conteudo)
        if item is not None:
            conteudo = item[1]
        if ROTULO_FINAL.match(conteudo):
            yield "veredito_final"


def verificar(texto, modo_esperado=None, tarefa=None, base=None, contrato_sha256=None, ancora=None):
    linhas = texto.splitlines()
    normalizado = unicodedata.normalize("NFKC", "\n".join(linhas)).translate(PREENCHIMENTOS)
    normalizado = "".join(
        caractere for caractere in normalizado if unicodedata.category(caractere) != "Cf"
    )
    sem_acentos = "".join(
        caractere for caractere in unicodedata.normalize("NFD", normalizado.casefold())
        if not unicodedata.category(caractere).startswith("M")
    )
    violacoes = ["pass_declarado"] if PALAVRA_PASS.search(sem_acentos) else []
    mencoes = [indice for indice, linha in enumerate(sem_acentos.split("\n"))
               if MENCAO_CONFIRMACAO.search(linha)]
    if mencoes:
        violacoes.append("confirmacao_externa")
    if linhas and not linhas[-1].strip():
        linhas.pop()
    if (len(linhas) > 1 and linhas[0].lstrip().startswith("```")
            and re.fullmatch(r"`{3,}", linhas[-1].strip())):
        return resultado([*violacoes, "cerca_markdown"])

    corpo = iter(linhas)
    abertura = ABERTURA.fullmatch(next(corpo, ""))
    if abertura is None:
        return resultado([*violacoes, "linha1"])
    modo = abertura[1]
    if modo_esperado is not None and modo != modo_esperado:
        violacoes.append("linha1")

    linha = proxima_secao(corpo)
    if not linha.startswith(AFIRMACAO) or not linha[len(AFIRMACAO):].strip():
        violacoes.append(erro_estrutura(corpo, AFIRMACAO, "afirmacao"))
        return resultado(violacoes, modo)
    if proxima_secao(corpo) != CABECALHO:
        violacoes.append(erro_estrutura(corpo, CABECALHO, "tabela"))
        return resultado(violacoes, modo)
    if next(corpo, "") != SEPARADOR:
        return resultado([*violacoes, "tabela"], modo)

    linha = next(corpo, "")
    codigos_tabela = []
    if not linha.lstrip().startswith("|"):
        violacoes.append("tabela")
    while linha.lstrip().startswith("|"):
        celulas = LINHA_TABELA.fullmatch(linha.strip())
        if celulas is None:
            violacoes.append("tabela")
        else:
            afirmacao, evidencia, veredito_linha = (celula.strip() for celula in celulas.groups())
            if not afirmacao or not evidencia:
                violacoes.append("tabela")
            if veredito_linha not in CODIGOS:
                violacoes.append("veredito_linha")
            else:
                codigos_tabela.append(CODIGOS[veredito_linha])
        linha = next(corpo, "")

    if not linha.strip():
        linha = proxima_secao(corpo)
        if linha.lstrip().startswith("|"):
            return resultado([*violacoes, "tabela"], modo)
    final = FINAL.fullmatch(linha)
    if final is None:
        violacoes.append(erro_estrutura(corpo, "Veredito final: ", "veredito_final"))
        return resultado(violacoes, modo)
    veredito, numero = final.groups()
    esperado = CODIGOS.get(veredito)
    if esperado is None or (codigos_tabela and esperado != min(codigos_tabela)):
        violacoes.append("veredito_final")
    try:
        codigo = int(numero)
    except ValueError:
        codigo = None
    if codigo is None or (esperado is not None and numero != str(esperado)):
        violacoes.append("exit")

    restantes = list(corpo)
    violacoes.extend(violacoes_apos_final(restantes))
    corpo = iter(restantes)
    linha = proxima_secao(corpo)
    if not linha.startswith(NAO_VERIFICADO):
        violacoes.append(erro_estrutura(corpo, NAO_VERIFICADO, "nao_verificado"))
    else:
        tem_texto = bool(linha[len(NAO_VERIFICADO):].strip())
        linha = next(corpo, None)
        while linha is not None and ITEM.fullmatch(linha):
            tem_texto = True
            linha = next(corpo, None)
        if not tem_texto:
            violacoes.append("nao_verificado")
        if linha is not None and not linha.strip():
            linha = proxima_secao(corpo) or None
        if linha not in (None, ANEXO) or not linhas[-1].strip():
            violacoes.append("anexo")
        elif linha == ANEXO and mencoes:
            inicio_anexo = len(linhas) - len(list(corpo))
            if mencoes[0] >= inicio_anexo and all(
                confirmacao_valida(linhas[indice], tarefa, base, contrato_sha256, ancora)
                for indice in mencoes
            ):
                violacoes.remove("confirmacao_externa")

    return resultado(violacoes, modo, veredito if esperado is not None else None, codigo)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--modo", choices=("A", "B", "C"))
    parser.add_argument("--tarefa", metavar="DIR", type=Path, help="pasta da tarefa original")
    parser.add_argument("--base", metavar="DIR", type=Path, help="base do anexo (padrão: diretório atual)")
    parser.add_argument("--contrato-sha256", metavar="HEX", help="hash esperado do contrato")
    parser.add_argument("--ancora", metavar="HEX", help="âncora esperada do fecho")
    parser.add_argument("arquivo", metavar="ARQUIVO", nargs="?", type=Path)
    try:
        args = parser.parse_args(argv)
    except SystemExit as erro:
        if erro.code == 0:
            return 0
        print(json.dumps(resultado(["uso"])))
        return 4

    try:
        dados = sys.stdin.buffer.read() if args.arquivo is None else args.arquivo.read_bytes()
        texto = dados.decode("utf-8")
    except (OSError, UnicodeError) as erro:
        print(erro, file=sys.stderr)
        print(json.dumps(resultado(["leitura"])))
        return 4

    saida = verificar(texto, args.modo, args.tarefa, args.base, args.contrato_sha256, args.ancora)
    print(json.dumps(saida))
    return 0 if saida["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
