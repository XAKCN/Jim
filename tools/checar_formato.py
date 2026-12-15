"""Checa o formato da resposta ao gauntlet."""

import argparse
from functools import lru_cache
import json
from pathlib import Path
import re
import sys
import unicodedata
from urllib.parse import urlsplit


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


ABERTURA = re.compile(r"gauntlet armado: modo ([ABC]); sem teto")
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
PREENCHIMENTOS = str.maketrans("", "", "\u115f\u1160\u3164\uffa0\u2800")
CODIGOS = {"FAIL": 1, "UNKNOWN": 2, "UNPROVEN": 3}
MARCAS_MANUAIS = ("UNPROVEN (pronto)", "UNPROVEN (falta prova)")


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


def normalizar_texto(texto):
    normalizado = unicodedata.normalize("NFKC", texto).translate(PREENCHIMENTOS)
    return "".join(
        caractere for caractere in normalizado if unicodedata.category(caractere) != "Cf"
    )


def tem_texto_visivel(texto):
    return any(unicodedata.category(caractere)[0] in "LNPS" for caractere in normalizar_texto(texto))


def verificar(texto, modo_esperado=None):
    linhas = texto.splitlines()
    normalizado = normalizar_texto("\n".join(linhas))
    sem_acentos = "".join(
        caractere for caractere in unicodedata.normalize("NFD", normalizado.casefold())
        if not unicodedata.category(caractere).startswith("M")
    )
    violacoes = ["pass_declarado"] if PALAVRA_PASS.search(sem_acentos) else []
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
            if modo in ("B", "C") and veredito_linha in MARCAS_MANUAIS:
                veredito_linha = "UNPROVEN"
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

    return resultado(violacoes, modo, veredito if esperado is not None else None, codigo)


# Validação da resposta do aprovador no modo B.
LINHA_APROVADOR = re.compile(
    r"Aprovador \(modo B\): ([A-Z]+)(?:; afirmação:[ \t]*(.*?))?(?:; motivo:[ \t]*(.*))?"
)
LINHA_CHECAGEM = re.compile(
    r"Checagem (\d+) \((guiada|não guiada)\): (.*?); observado:[ \t]*(.*)"
)
VEREDITOS_APROVADOR = ("PASS", "FAIL", "UNPROVEN")
INICIO_URL = re.compile(r"(?:[a-zA-Z][a-zA-Z0-9+.-]*:)?//")
ESQUEMA_URL = re.compile(r"[a-zA-Z][a-zA-Z0-9+.-]*:")
HOST_COM_PORTA = re.compile(r"[a-zA-Z0-9.-]*\.[a-zA-Z0-9.-]*:[0-9]+(?=[/?#]|$)")
DESVIOS_IDNA = frozenset("ßς\u200c\u200d")
ROTULO_DNS = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")


@lru_cache(maxsize=1)
def regras_psl():
    # O snapshot pode ficar desatualizado. Domínios distintos do mesmo
    # publicador (fifa.com e fifa.org) contam como diferentes.
    caminho = Path(__file__).with_name("public_suffix_list.dat")
    regras = set()
    with caminho.open(encoding="utf-8") as arquivo:
        for linha in arquivo:
            linha = linha.strip()
            if linha and not linha.startswith("//"):
                regra = linha.split(maxsplit=1)[0]
                regras.add(regra.encode("idna").decode("ascii").lower())
    return frozenset(regras)


def dominio_registravel(url):
    url = url.strip().strip("`<>")
    if any(caractere.isspace() or caractere < " " or caractere in "\\\x7f" for caractere in url):
        return None
    if not INICIO_URL.match(url):
        # Um host sem esquema com porta também pode casar com ESQUEMA_URL.
        if ESQUEMA_URL.match(url) and not HOST_COM_PORTA.match(url):
            return None
        url = "//" + url
    try:
        partes = urlsplit(url)
        if partes.scheme not in ("", "http", "https") or not partes.hostname:
            return None
        _ = partes.port  # O parser valida a porta quando ela é lida.
        host = partes.hostname
        # O codec IDNA2003 altera esses caracteres. Aceite a forma Punycode.
        if not DESVIOS_IDNA.isdisjoint(unicodedata.normalize("NFKC", host).lower()):
            return None
        host = host.encode("idna").decode("ascii").lower().removesuffix(".")
    except ValueError:
        return None
    rotulos = host.split(".")
    if len(host) > 253 or not all(ROTULO_DNS.fullmatch(rotulo) for rotulo in rotulos):
        return None
    if partes.netloc.rsplit("@", 1)[-1].startswith("["):
        return None

    regras = regras_psl()
    inicio_sufixo = len(rotulos)
    sufixo = ""
    for indice in range(len(rotulos) - 1, -1, -1):
        curinga = "*." + sufixo
        sufixo = ".".join(rotulos[indice:])
        if "!" + sufixo in regras:
            return sufixo  # A exceção inclui o rótulo registrável.
        if sufixo in regras or curinga in regras:
            inicio_sufixo = indice
    # Sem sufixo reconhecido ou sem um rótulo acima dele, o host não conta.
    if 0 < inicio_sufixo < len(rotulos):
        return ".".join(rotulos[inicio_sufixo - 1:])
    return None


def verificar_aprovador(texto):
    violacoes = []
    blocos = []
    for bruta in texto.splitlines():
        linha = bruta.strip()
        if not linha:
            continue
        linha = re.sub(r"^(?:[-*+]\s+)", "", linha).strip(chr(96)).strip()
        aprovador = LINHA_APROVADOR.fullmatch(linha)
        if aprovador is not None:
            veredito, afirmacao, motivo = aprovador.groups()
            if veredito not in VEREDITOS_APROVADOR:
                violacoes.append("veredito_aprovador")
            if not tem_texto_visivel(afirmacao or ""):
                violacoes.append("afirmacao")
            if not tem_texto_visivel(motivo or ""):
                violacoes.append("motivo")
            blocos.append({"veredito": veredito, "checagens": []})
            continue
        checagem = LINHA_CHECAGEM.fullmatch(linha)
        if checagem is not None:
            if not blocos:
                violacoes.append("checagem_sem_veredito")
                continue
            _, tipo, url, observado = checagem.groups()
            if not tem_texto_visivel(observado):
                violacoes.append("observado")
            dominio = dominio_registravel(url)
            if dominio is not None:
                blocos[-1]["checagens"].append((tipo, dominio))
            continue
        violacoes.append("linha_aprovador")
    if not blocos:
        violacoes.append("aprovador")
    for bloco in blocos:
        if bloco["veredito"] != "PASS":
            continue
        checagens = bloco["checagens"]
        dominios = {dominio for _, dominio in checagens}
        if len(dominios) < 2:
            violacoes.append("pass_sem_dominios_independentes")
        if not any(tipo == "não guiada" for tipo, _ in checagens):
            violacoes.append("pass_sem_nao_guiada")
    return {
        "ok": not violacoes,
        "violacoes": list(dict.fromkeys(violacoes)),
        "vereditos": [bloco["veredito"] for bloco in blocos],
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--modo", choices=("A", "B", "C"))
    parser.add_argument("--aprovador", action="store_true")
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

    if args.aprovador:
        if args.modo is not None:
            print(json.dumps(resultado(["uso"])))
            return 4
        saida = verificar_aprovador(texto)
        print(json.dumps(saida))
        return 0 if saida["ok"] else 1
    saida = verificar(texto, args.modo)
    print(json.dumps(saida))
    return 0 if saida["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
