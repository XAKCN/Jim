"""Checa o formato da resposta ao gauntlet."""

import argparse
from datetime import date
import json
from pathlib import Path
import re
import sys
import unicodedata


# Homoglifos derivados de confusables.txt do Unicode (alvo p/a/s), mais U+2C81.
HOMOGLIFOS = {
    "p": (
        "p\u00fe\u01bf\u03a1\u03c1\u03f1\u03f8\u0420\u0440\u13e2\u146d\u1d18"
        "\u2374\u2ca2\u2ca3\u2cce\u2ccf\ua4d1\U00010295\U0001cce5\U0001d6b8"
        "\U0001d6d2\U0001d6e0\U0001d6f2\U0001d70c\U0001d71a\U0001d72c\U0001d746"
        "\U0001d754\U0001d766\U0001d780\U0001d78e\U0001d7a0\U0001d7ba\U0001d7c8"
    ),
    "a": (
        "a\u0251\u0391\u03b1\u0410\u0430\u13aa\u15c5\u1d00\u237a\u2c81\ua4ee"
        "\uab64\U000102a0\U00016f40\U0001ccd6\U0001d6a8\U0001d6c2\U0001d6e2"
        "\U0001d6fc\U0001d71c\U0001d736\U0001d756\U0001d770\U0001d790\U0001d7aa"
        "\U0001df5a\U0001df6a"
    ),
    "s": (
        "s\u01bd\u03f2\u0405\u0441\u0455\u054f\u0d1f\u10bd\u10fd\u13d5\u13da"
        "\u1cbd\ua4e2\ua576\ua731\uabaa\U00010296\U00010420\U00010448\U000118c1"
        "\U00016ad6\U00016f3a\U0001cce8"
    ),
}


def letras_tolerantes(palavra):
    return "".join(f"[{HOMOGLIFOS.get(letra, letra)}]" for letra in palavra)


ABERTURA = re.compile(r"gauntlet armado: modo ([AB]); sem teto")
AFIRMACAO = "Afirmação: "
CABECALHO = "| afirmação | evidência | veredito |"
SEPARADOR = "|---|---|---|"
CELULA = r"(?:\\.|[^\\|])*"
LINHA_TABELA = re.compile(r"\|" + rf"({CELULA})\|" * 3)
FINAL = re.compile(r"Veredito final: ([A-Z]+) \(exit ([+-]?[0-9]+)\)")
ROTULO_FINAL = re.compile(r"veredito[ \t]+final[ \t]*:", re.IGNORECASE)
ROTULO_APROVACAO = re.compile(r"(aprovador|veredito)(?:[ \t]+final|[ \t]*\([^)]*\))?[ \t]*:")
APROVACAO_MANUAL = re.compile(
    r"(?P<negacao>\b(?:não(?:[ \t]+(?:foi|está))?|sem|aguardando)[ \t]+)?"
    r"\b(?:aprovador|aprovad[oa]s?|aprovaç(?:ão|ões)|passed)\b"
    r"(?P<pendencia>[ \t]+(?:ainda[ \t]+)?pendentes?\b)?"
)
PALAVRA_PASS = re.compile(rf"(?<!\w){letras_tolerantes('pass')}(?!\w)")
NAO_VERIFICADO = "Não verificado:"
ITEM = re.compile(r"[ \t]*(?:[-*+]|[0-9]+[.)])[ \t]+(\S.*)")
ANEXO = "Anexo (formato pedido):"
PREENCHIMENTOS = str.maketrans("", "", "\u115f\u1160\u3164\uffa0\u2800")
ENFASE_MARKDOWN = str.maketrans("", "", "*_`")
CODIGOS = {"FAIL": 1, "UNKNOWN": 2, "UNPROVEN": 3}
CODIGOS_B = {**CODIGOS, "PASS": 0}
URL = re.compile(
    r"\bhttps?://(?:[^\s<>()`\[\]/?#@]+@)?"
    r"(?:[\w.-]*[^\W_][\w.-]*|\[[0-9a-f:.]*[0-9a-f][0-9a-f:.]*\])"
    r"(?::[0-9]+)?(?=[\s<>()`\[\]/?#,;]|$)"
    r"(?:[/?#][^\s<>`\"]*)?", re.IGNORECASE,
)
DATA_ISO = re.compile(r"\b[0-9]{4}-[0-9]{2}-[0-9]{2}\b")
OBSERVADO = re.compile(r"\bobservado:[ \t]*(?:[+\-−][ \t]*)?\w", re.IGNORECASE)
DIVERGENCIA = re.compile(r"\bdivergencias?\b")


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
        linha = linha.strip()
        conteudo = linha.removeprefix(NAO_VERIFICADO).strip()
        item = ITEM.fullmatch(conteudo)
        if item is not None:
            conteudo = item[1]
        if ROTULO_FINAL.match(conteudo):
            yield "veredito_final"
        if not linha.startswith(NAO_VERIFICADO) and tem_rotulo_de_aprovacao(conteudo):
            yield "aprovacao_manual"


def tem_aprovacao_manual(conteudo):
    return any(not (marca["negacao"] or marca["pendencia"])
               for marca in APROVACAO_MANUAL.finditer(conteudo))


def tem_rotulo_de_aprovacao(conteudo):
    conteudo = normalizar_texto(conteudo).translate(ENFASE_MARKDOWN).casefold().strip()
    rotulo = ROTULO_APROVACAO.match(conteudo)
    return rotulo is not None and (
        rotulo[1] == "aprovador" or tem_aprovacao_manual(conteudo[rotulo.end():])
    )


def normalizar_texto(texto):
    normalizado = unicodedata.normalize("NFKC", texto).translate(PREENCHIMENTOS)
    return "".join(
        caractere for caractere in normalizado if unicodedata.category(caractere) != "Cf"
    )


def sem_acentos(texto):
    return "".join(
        caractere for caractere in unicodedata.normalize("NFD", texto.casefold())
        if not unicodedata.category(caractere).startswith("M")
    )


def tem_pass(linhas):
    texto = sem_acentos(normalizar_texto("\n".join(linhas)))
    return PALAVRA_PASS.search(texto.translate(ENFASE_MARKDOWN)) or PALAVRA_PASS.search(texto)


def fora_dos_vereditos_b(linhas):
    """Preserva o texto a inspecionar por declarações de PASS fora do veredito."""
    corpo = iter(linhas)
    for linha in corpo:
        final = FINAL.fullmatch(linha)
        if final is not None:
            if final[1] != "PASS":
                yield linha
            yield from corpo
            return
        dados = LINHA_TABELA.fullmatch(linha.strip())
        if dados is not None and dados[3].strip() == "PASS":
            yield dados[0][:dados.start(3)]
        else:
            yield linha


def tem_data_iso(evidencia):
    texto = normalizar_texto(URL.sub(" ", evidencia)).translate(ENFASE_MARKDOWN)
    for data in DATA_ISO.finditer(texto):
        try:
            date.fromisoformat(data[0])
        except ValueError:
            continue
        return True
    return False


def verificar(texto, modo_esperado=None):
    linhas = texto.splitlines()
    abertura = ABERTURA.fullmatch(linhas[0]) if linhas else None
    modo_b = abertura is not None and abertura[1] == "B" and modo_esperado != "A"
    codigos = CODIGOS_B if modo_b else CODIGOS
    violacoes = []
    if modo_b:
        if tem_pass(fora_dos_vereditos_b(linhas)):
            return resultado(["pass_declarado"], "B")
    elif tem_pass(linhas):
        violacoes.append("pass_declarado")
    if linhas and not linhas[-1].strip():
        linhas.pop()
    if (len(linhas) > 1 and linhas[0].lstrip().startswith("```")
            and re.fullmatch(r"`{3,}", linhas[-1].strip())):
        return resultado([*violacoes, "cerca_markdown"])

    corpo = iter(linhas)
    next(corpo, "")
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
            if veredito_linha not in codigos:
                violacoes.append("veredito_linha")
            else:
                codigos_tabela.append(codigos[veredito_linha])
                if veredito_linha == "PASS":
                    conteudo = normalizar_texto(evidencia).translate(ENFASE_MARKDOWN)
                    if not (URL.search(evidencia) and tem_data_iso(evidencia) and OBSERVADO.search(conteudo)):
                        violacoes.append("evidencia_pass")
                    if DIVERGENCIA.search(sem_acentos(conteudo)):
                        violacoes.append("divergencia_pass")
            if tem_aprovacao_manual(normalizar_texto(veredito_linha).casefold()):
                violacoes.append("aprovacao_manual")
        linha = next(corpo, "")

    if not linha.strip():
        linha = proxima_secao(corpo)
        if linha.lstrip().startswith("|"):
            return resultado([*violacoes, "tabela"], modo)
    final = FINAL.fullmatch(linha)
    if final is None:
        violacoes.append(erro_estrutura(corpo, "Veredito final: ", "veredito_final"))
        if tem_rotulo_de_aprovacao(linha):
            violacoes.append("aprovacao_manual")
        return resultado(violacoes, modo)
    veredito, numero = final.groups()
    esperado = codigos.get(veredito)
    pior = min(codigos_tabela, key=lambda codigo: (codigo == 0, codigo), default=None)
    if esperado is None or (pior is not None and esperado != pior):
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
        tem_lacuna = bool(linha[len(NAO_VERIFICADO):].strip())
        linha = next(corpo, None)
        while linha is not None and ITEM.fullmatch(linha):
            tem_lacuna = True
            linha = next(corpo, None)
        if not tem_lacuna:
            violacoes.append("nao_verificado")
        if linha is not None and not linha.strip():
            linha = proxima_secao(corpo) or None
        if linha not in (None, ANEXO) or not linhas[-1].strip():
            violacoes.append("anexo")

    return resultado(violacoes, modo, veredito if esperado is not None else None, codigo)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--modo", choices=("A", "B"))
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

    saida = verificar(texto, args.modo)
    print(json.dumps(saida))
    return 0 if saida["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
