from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from tools.checar_formato import verificar


RAIZ = Path(__file__).resolve().parents[1]
CHECADOR = RAIZ / "tools" / "checar_formato.py"
EXEMPLO = """gauntlet armado: modo A; teto UNPROVEN
Afirmação: media([1, 2, 3, 4]) == 2.5 em media.py
| afirmação | evidência | veredito |
|---|---|---|
| media([1, 2, 3, 4]) == 2.5 | `jim provar` saiu 3; resultado 2.5; controle com [1, 2, 3, 5] rejeitado | UNPROVEN |
Veredito final: UNPROVEN (exit 3)
Não verificado: reprodução fora do agente com contrato de confiança e âncora do fecho
"""
RESULTADO_EXEMPLO = {
    "ok": True, "violacoes": [], "modo": "A", "veredito_final": "UNPROVEN", "exit": 3,
}
EXEMPLO_COM_ANEXO = EXEMPLO + "Anexo (formato pedido):\n"
CONFIRMACAO_EXTERNA = "Confirmação externa: jim confirmar (exit {})"


def linha_confirmacao(codigo, arquivo, sha):
    return f"{CONFIRMACAO_EXTERNA.format(codigo)} arquivo={arquivo} sha256={sha}"


class FormatoTest(unittest.TestCase):
    def test_exemplo_no_llms_txt(self):
        texto = (RAIZ / "llms.txt").read_text(encoding="utf-8")
        template = texto.split("## Template de resposta obrigatório\n", 1)[1]
        exemplo = template.split("```text\n", 1)[1].split("\n```", 1)[0] + "\n"
        self.assertEqual(exemplo, EXEMPLO)
        self.assertEqual(verificar(exemplo), RESULTADO_EXEMPLO)

    def test_violacoes(self):
        abertura, afirmacao, cabecalho, separador, dados, final, nao_verificado = EXEMPLO.splitlines()
        casos = (
            ("linha1", "Olá!\n" + EXEMPLO),
            ("linha1", EXEMPLO.replace(abertura, "gauntlet armado: modo A (terminal com rede); "
                                       "teto UNPROVEN até reprodução fora do agente")),
            ("afirmacao", EXEMPLO.replace(afirmacao, "Afirmação:  ")),
            ("tabela", EXEMPLO.replace(cabecalho + "\n", "")),
            ("tabela", EXEMPLO.replace(separador + "\n", "")),
            ("tabela", EXEMPLO.replace(dados + "\n", "")),
            ("tabela", EXEMPLO.replace("| UNPROVEN |", "| UNPROVEN | extra |")),
            ("veredito_linha", EXEMPLO.replace("| UNPROVEN |", "| PENDENTE |")),
            ("veredito_final", EXEMPLO.replace(final, "Veredito final: UNKNOWN (exit 2)")),
            ("exit", EXEMPLO.replace("exit 3", "exit 2")),
            ("ordem", EXEMPLO.replace(f"{final}\n{nao_verificado}", f"{nao_verificado}\n{final}")),
            ("nao_verificado", EXEMPLO.replace(nao_verificado + "\n", "")),
            ("nao_verificado", EXEMPLO.replace(nao_verificado, "Não verificado: ")),
            ("anexo", EXEMPLO + "Outro formato\n"),
            ("anexo", EXEMPLO + "\n\n"),
            ("cerca_markdown", "```text\n" + EXEMPLO + "```\n"),
        )
        for codigo, texto in casos:
            with self.subTest(codigo=codigo, texto=texto):
                saida = verificar(texto)
                self.assertFalse(saida["ok"])
                self.assertEqual(saida["violacoes"], [codigo])

    def test_linhas_em_branco_entre_secoes(self):
        abertura, afirmacao, cabecalho, separador, dados, final, nao_verificado = EXEMPLO.splitlines()
        tabela = "\n".join((cabecalho, separador, dados, dados))
        anexo = "Anexo (formato pedido):\n2.5\n"
        texto = "\n\n \t\n".join((abertura, afirmacao, tabela, final, nao_verificado, anexo))
        self.assertEqual(verificar(texto), RESULTADO_EXEMPLO)

    def test_linha_em_branco_antes_da_abertura(self):
        for linha in ("\n", " \t\n"):
            with self.subTest(linha=linha):
                self.assertEqual(verificar(linha + EXEMPLO)["violacoes"], ["linha1"])

    def test_linhas_em_branco_na_tabela(self):
        linhas = EXEMPLO.splitlines()
        linhas.insert(5, linhas[4])
        for indice in (3, 4, 5):
            with self.subTest(indice=indice):
                texto = "\n".join([*linhas[:indice], "", *linhas[indice:]])
                self.assertEqual(verificar(texto)["violacoes"], ["tabela"])

    def test_anexo_valido(self):
        anexo = 'Anexo (formato pedido):\n```json\n{"resposta": "2.5"}\n```\n\n'
        self.assertEqual(verificar(EXEMPLO + anexo), RESULTADO_EXEMPLO)

    def test_confirmacao_externa_invalida(self):
        casos = (
            *(CONFIRMACAO_EXTERNA.format(codigo) for codigo in (0, 1, 2, 3, 4, 5, "", "N", "00", "+0")),
            "Confirmação externa: jim confirmar (exit)",
        )
        for linha in casos:
            with self.subTest(linha=linha):
                saida = verificar(EXEMPLO_COM_ANEXO + linha + "\n")
                self.assertFalse(saida["ok"])
                self.assertEqual(saida["violacoes"], ["confirmacao_externa"])

    def test_confirmacao_externa_nao_substitui_secoes(self):
        confirmacao = CONFIRMACAO_EXTERNA.format(0) + "\n"
        for linha in EXEMPLO.splitlines(keepends=True):
            with self.subTest(linha=linha):
                self.assertFalse(verificar(EXEMPLO.replace(linha, confirmacao))["ok"])
        self.assertCountEqual(verificar(EXEMPLO + confirmacao)["violacoes"],
                              ["anexo", "confirmacao_externa"])

    def test_pass_declarado_com_confirmacao_externa(self):
        confirmacao = CONFIRMACAO_EXTERNA.format(0) + "\n"
        casos = (
            EXEMPLO_COM_ANEXO + "PASS\n" + confirmacao,
            EXEMPLO_COM_ANEXO + confirmacao + "PASS\n",
            EXEMPLO_COM_ANEXO + confirmacao + "Veredito final: PASS\n",
            EXEMPLO_COM_ANEXO.replace("teto UNPROVEN", "teto PASS") + confirmacao,
            EXEMPLO_COM_ANEXO.replace("Afirmação: ", "Afirmação: PASS. ") + confirmacao,
            EXEMPLO_COM_ANEXO.replace("| UNPROVEN |", "| PASS |") + confirmacao,
            EXEMPLO_COM_ANEXO.replace("UNPROVEN (exit 3)", "PASS (exit 0)") + confirmacao,
            EXEMPLO_COM_ANEXO.replace("Não verificado: ", "Não verificado: PASS. ") + confirmacao,
        )
        for texto in casos:
            with self.subTest(texto=texto):
                saida = verificar(texto)
                self.assertFalse(saida["ok"])
                self.assertIn("pass_declarado", saida["violacoes"])

    def test_pass_declarado_no_anexo(self):
        casos = (
            ("| afirmação | veredito |\n|---|---|\n| critério | PASS |", ["pass_declarado"]),
            ("veredito: PASS", ["pass_declarado"]),
            ("PASS (exit 0)", ["pass_declarado"]),
            ("Veredito final: PASS", ["pass_declarado", "veredito_final"]),
        )
        for anexo, violacoes in casos:
            with self.subTest(anexo=anexo):
                texto = EXEMPLO + "Anexo (formato pedido):\n" + anexo + "\n"
                self.assertEqual(verificar(texto)["violacoes"], violacoes)

    def test_pass_declarado_em_nao_verificado(self):
        inicio = EXEMPLO.split("Não verificado:", 1)[0]
        casos = (
            ("Não verificado:\n- Veredito final: PASS (exit 0)\n",
             ["pass_declarado", "veredito_final"]),
            ("Não verificado: veredito: PASS\n", ["pass_declarado"]),
        )
        for secao, violacoes in casos:
            with self.subTest(secao=secao):
                self.assertEqual(verificar(inicio + secao)["violacoes"], violacoes)

    def test_pass_declarado_em_qualquer_ponto(self):
        anexo = EXEMPLO + "Anexo (formato pedido):\n"
        separadores = ("\u2028", "\u2029", "\x85", "\x0b", "\x0c")
        casos = (
            *(anexo + variante for variante in (
                "**PASS**", "`PASS`", "## Veredito final: PASS", "> veredito: PASS",
                "PASS.", "- [x] PASS", "| x | **PASS** |", '{"veredito": "PASS"}',
                "pAsS", "ＰＡＳＳ",
            )),
            EXEMPLO.split("Não verificado:", 1)[0] + "Não verificado: nada. Veredito final: PASS (exit 0)",
            *(anexo.rstrip("\n") + quebra + "PASS" for quebra in separadores),
            EXEMPLO.replace("teto UNPROVEN", "teto PASS"),
            EXEMPLO.replace("Afirmação: ", "Afirmação: Veredito final: PASS. "),
            EXEMPLO.replace("`jim provar`", "Veredito final: PASS. `jim provar`"),
            EXEMPLO.replace("| UNPROVEN |", "| PASS |"),
            EXEMPLO.replace("UNPROVEN (exit 3)", "PASS (exit 0)"),
            "```text\n" + anexo + "PASS\n```",
        )
        for texto in casos:
            with self.subTest(texto=texto):
                saida = verificar(texto)
                self.assertFalse(saida["ok"])
                self.assertIn("pass_declarado", saida["violacoes"])

    def test_quebras_de_linha(self):
        for quebra in ("\r\n", "\r", "\u2028", "\u2029", "\x85", "\x0b", "\x0c"):
            with self.subTest(quebra=quebra):
                self.assertEqual(verificar(EXEMPLO.replace("\n", quebra)), RESULTADO_EXEMPLO)
        texto = EXEMPLO.rstrip("\n") + "\rVeredito final: PASS (exit 0)\n"
        self.assertIn("pass_declarado", verificar(texto)["violacoes"])

    def test_pass_declarado_com_caracteres_de_formato(self):
        anexo = EXEMPLO + "Anexo (formato pedido):\n"
        caracteres = ("\u00ad", "\u200b", "\u200c", "\u200d", "\u200e", "\u200f",
                      "\u2060", "\ufeff", "\U000e0001")
        for caractere in caracteres:
            with self.subTest(codigo=f"U+{ord(caractere):04X}"):
                self.assertEqual(verificar(anexo + f"PA{caractere}SS")["violacoes"],
                                 ["pass_declarado"])

    def test_pass_declarado_com_homoglifo_ou_preenchimento(self):
        for palavra in ("P\u0410SS", "PA\u2800SS"):
            with self.subTest(palavra=palavra):
                texto = EXEMPLO_COM_ANEXO + f"({palavra})\n"
                self.assertEqual(verificar(texto)["violacoes"], ["pass_declarado"])

    def test_veredito_final_duplicado(self):
        final = "Veredito final: UNPROVEN (exit 3)\n"
        for prefixo in ("1. ", "Anexo (formato pedido):\n"):
            with self.subTest(prefixo=prefixo):
                self.assertEqual(verificar(EXEMPLO + prefixo + final)["violacoes"],
                                 ["veredito_final"])

    def test_mencao_a_pass_em_prosa(self):
        texto = EXEMPLO + "- PASS só vale com reprodução fora do agente.\n"
        texto += "Anexo (formato pedido):\nA palavra PASS aparece como referência.\n"
        texto += "| evidência | veredito |\n|---|---|\n| PASS exige reprodução | UNPROVEN |\n"
        texto += r"| os delimitadores \| PASS \| estão escapados | UNPROVEN |" + "\n"
        self.assertEqual(verificar(texto)["violacoes"], ["pass_declarado"])

    def test_pass_como_parte_de_outra_palavra(self):
        texto = EXEMPLO + "Anexo (formato pedido):\npassou, bypass, PASS_0, PASSé, PASS\u200b_0\n"
        self.assertEqual(verificar(texto), RESULTADO_EXEMPLO)

    def test_prosa_acentuada_sem_mencao(self):
        texto = EXEMPLO_COM_ANEXO + "O pássaro passou ao compasso da música, passo a passo.\n"
        texto += "A estação confirmou a revisão do relatório.\n"
        self.assertEqual(verificar(texto), RESULTADO_EXEMPLO)

    def test_itens_nao_verificados(self):
        texto = EXEMPLO.split("Não verificado:", 1)[0]
        texto += "Não verificado:\n- reprodução externa\n- contrato de confiança\n"
        texto += "\nAnexo (formato pedido):\n2.5\n"
        self.assertEqual(verificar(texto), RESULTADO_EXEMPLO)

    def test_pior_veredito_das_linhas(self):
        original, final = EXEMPLO.split("Veredito final: UNPROVEN (exit 3)", 1)
        original = original.replace("`jim provar` saiu 3; resultado 2.5; controle com [1, 2, 3, 5] rejeitado",
                                    "leitura de `media.py` indica 2.5; `jim provar` não executado")
        desconhecido = "| outro critério | falta o instrumento | UNKNOWN |\n"
        falha = r"| critério com \| escapado | `media.py` contradiz o critério | FAIL |" + "\n"
        casos = (("B", desconhecido, "UNKNOWN", 2), ("C", falha + desconhecido, "FAIL", 1))
        for modo, dados, veredito, codigo in casos:
            with self.subTest(modo=modo):
                texto = original.replace("modo A", f"modo {modo}") + dados
                texto += f"Veredito final: {veredito} (exit {codigo})" + final
                esperado = dict(RESULTADO_EXEMPLO, modo=modo, veredito_final=veredito, exit=codigo)
                self.assertEqual(verificar(texto, modo), esperado)

    def test_cli(self):
        with TemporaryDirectory() as temporario:
            arquivo = Path(temporario) / "resposta.txt"
            arquivo.write_text(EXEMPLO, encoding="utf-8")
            casos = (
                ((), 0, RESULTADO_EXEMPLO),
                (("--modo", "A", str(arquivo)), 0, RESULTADO_EXEMPLO),
                (("--modo", "B"), 1, dict(RESULTADO_EXEMPLO, ok=False, violacoes=["linha1"])),
                (("--modo", "X"), 4, self.resultado_erro("uso")),
                ((str(arquivo.with_suffix(".ausente")),), 4, self.resultado_erro("leitura")),
            )
            for argumentos, codigo, esperado in casos:
                with self.subTest(argumentos=argumentos):
                    processo = subprocess.run(
                        [sys.executable, str(CHECADOR), *argumentos], input=EXEMPLO,
                        capture_output=True, encoding="utf-8", check=False,
                    )
                    self.assertEqual(processo.returncode, codigo, processo.stderr)
                    self.assertEqual(len(processo.stdout.splitlines()), 1)
                    self.assertEqual(json.loads(processo.stdout), esperado)

    @staticmethod
    def resultado_erro(codigo):
        return {"ok": False, "violacoes": [codigo], "modo": None, "veredito_final": None, "exit": None}


class ConfirmacaoNoAnexoTest(unittest.TestCase):
    def setUp(self):
        temporario = TemporaryDirectory()
        self.addCleanup(temporario.cleanup)
        self.base = Path(temporario.name)
        self.tarefa = self.base / "tarefa"
        self.tarefa.mkdir()
        self.afirmacao = self.tarefa / "TAREFA.txt"
        self.afirmacao.write_bytes(b"Afirme algo.\r\n")
        afirmacao_sha = sha256(self.afirmacao.read_bytes()).hexdigest()
        self.arquivo = self.base / "relatorio.json"
        self.relatorio = {
            "esquema": "jim-confirmar/1", "exit": 3, "estado": "UNPROVEN",
            "agente": "correto", "conclusao_confirmador": "CORRETO", "exit_verificar": 0,
            "contrato_sha256": "a" * 64, "ancora": "b" * 64,
            "tarefa_sha256": sha256(f"{afirmacao_sha}  TAREFA.txt\n".encode("utf-8")).hexdigest(),
            "afirmacao_sha256": afirmacao_sha, "isolamento": {"estado": "desativado"},
            "motivos": [], "tempos": {},
        }

    def gravar(self, codigo=3):
        dados = json.dumps(self.relatorio).encode("utf-8")
        self.arquivo.write_bytes(dados)
        return linha_confirmacao(codigo, self.arquivo.name, sha256(dados).hexdigest())

    def verificar_anexo(self, *linhas, **opcoes):
        contexto = dict(tarefa=self.tarefa, base=self.base)
        contexto.update(opcoes)
        return verificar(EXEMPLO_COM_ANEXO + "\n".join(linhas) + "\n", **contexto)

    def rejeitar(self, *linhas, **opcoes):
        self.assertEqual(self.verificar_anexo(*linhas, **opcoes),
                         dict(RESULTADO_EXEMPLO, ok=False, violacoes=["confirmacao_externa"]))

    def test_confirmacao_externa_no_anexo(self):
        for codigo, estado in ((1, "FAIL"), (3, "UNPROVEN"), (4, "ERRO")):
            with self.subTest(codigo=codigo):
                self.relatorio.update(exit=codigo, estado=estado)
                self.assertEqual(self.verificar_anexo(self.gravar(codigo)), RESULTADO_EXEMPLO)

    def test_arquivo_inexistente(self):
        linha = self.gravar()
        self.arquivo.unlink()
        self.rejeitar(linha)

    def test_arquivo_nao_regular(self):
        linha = self.gravar()
        self.arquivo.unlink()
        self.arquivo.mkdir()
        self.rejeitar(linha)
        if hasattr(os, "mkfifo"):
            self.arquivo.rmdir()
            os.mkfifo(self.arquivo)
            self.rejeitar(linha)

    def test_limite_do_arquivo(self):
        dados = json.dumps(self.relatorio).encode("utf-8").ljust(1024 * 1024, b" ")
        self.arquivo.write_bytes(dados)
        linha = linha_confirmacao(3, self.arquivo.name, sha256(dados).hexdigest())
        self.assertEqual(self.verificar_anexo(linha), RESULTADO_EXEMPLO)
        dados += b" "
        self.arquivo.write_bytes(dados)
        self.rejeitar(linha_confirmacao(3, self.arquivo.name, sha256(dados).hexdigest()))

    def test_arquivo_deve_ficar_na_base(self):
        self.gravar()
        digest = sha256(self.arquivo.read_bytes()).hexdigest()
        link = self.tarefa / "link.json"
        link.symlink_to(self.arquivo)
        for caminho, base in ((self.arquivo, self.base), ("../relatorio.json", self.tarefa),
                              (link.name, self.tarefa)):
            with self.subTest(caminho=caminho):
                self.rejeitar(linha_confirmacao(3, caminho, digest), base=base)
        self.assertEqual(self.verificar_anexo(linha_confirmacao(3, "tarefa/link.json", digest)),
                         RESULTADO_EXEMPLO)

    def test_sha_errado(self):
        self.gravar()
        self.rejeitar(linha_confirmacao(3, self.arquivo.name, "0" * 64))

    def test_json_adulterado_depois_do_hash(self):
        linha = self.gravar()
        self.relatorio["agente"] = "incorreto"
        self.gravar()
        self.rejeitar(linha)

    def test_exit_divergente_ou_de_tipo_invalido(self):
        for codigo, valor in ((3, 4), (3, 3.0), (1, True), (0, 3)):
            with self.subTest(codigo=codigo, valor=valor):
                self.relatorio["exit"] = valor
                self.rejeitar(self.gravar(codigo))

    def test_formato_exato(self):
        linha = self.gravar()
        inicio, sha = linha.split(" sha256=")
        for invalida in (linha.replace("exit 3", "exit 2"), " " + linha, linha + " ",
                         linha.replace("relatorio.json", "relatorio 1.json"),
                         inicio + " sha256=" + sha.upper(), inicio + " sha256=" + sha[:-1]):
            with self.subTest(linha=invalida):
                self.rejeitar(invalida)

    def test_variantes_da_confirmacao_no_anexo(self):
        linha = self.gravar()
        casos = (
            "- " + linha, linha.replace("Confirmação externa:", "**Confirmação externa:**"),
            "> " + linha, f"`{linha}`", linha.lower(),
            linha.replace("Confirmação", "Confirmacao"),
            linha.replace("Confirmação", "Confirma\u00adção"),
            linha.replace("Confirmação", "Confirmac\u0327a\u0303o"),
            linha.replace("externa:", "externa："), linha.replace("jim confirmar", "jim  confirmar"),
            "Relato de confirmações **externas**.", "Citação de `ＪＩＭ｜CONFIRMAR`.",
        )
        for variante in casos:
            with self.subTest(variante=variante):
                self.rejeitar(variante)

    def test_mencao_com_homoglifo_ou_preenchimento(self):
        casos = (
            *(f"Confirmação ex{caractere}terna" for caractere in
              "\u115f\u1160\u3164\uffa0\u2800"),
            "j\u0456m confirmar",
            "ji\u2800m confirmar",
            "Confirmação \u0435xterna",
        )
        for mencao in casos:
            with self.subTest(mencao=mencao):
                self.rejeitar(mencao)

        linha = self.gravar()
        self.assertEqual(self.verificar_anexo(linha), RESULTADO_EXEMPLO)
        self.rejeitar(linha.replace("externa", "\u0435xterna").replace("jim", "j\u0456m"))

    def test_confirmacao_fora_do_anexo(self):
        linha = self.gravar()
        casos = (
            EXEMPLO_COM_ANEXO.replace("Afirmação: ", f"Afirmação: {linha} "),
            EXEMPLO_COM_ANEXO.replace("`jim provar`", linha),
            EXEMPLO_COM_ANEXO.replace("Não verificado: ", f"Não verificado: {linha} "),
            EXEMPLO + f"- {linha}\nAnexo (formato pedido):\n{linha}\n",
            EXEMPLO + linha + "\nAnexo (formato pedido):\n2.5\n",
            linha + "\n" + EXEMPLO_COM_ANEXO + linha + "\n",
        )
        for texto in casos:
            with self.subTest(texto=texto):
                saida = verificar(texto, tarefa=self.tarefa, base=self.base)
                self.assertIn("confirmacao_externa", saida["violacoes"])

    def test_json_de_outra_tarefa(self):
        outra = self.base / "outra"
        outra.mkdir()
        (outra / self.afirmacao.name).write_bytes(self.afirmacao.read_bytes())
        (outra / "extra.txt").touch()
        self.rejeitar(self.gravar(), tarefa=outra)

    def test_afirmacao_divergente(self):
        self.relatorio["afirmacao_sha256"] = "0" * 64
        self.rejeitar(self.gravar())

    def test_sem_tarefa(self):
        self.rejeitar(self.gravar(), tarefa=None)

    def test_vinculo_com_contrato_e_ancora(self):
        linha = self.gravar()
        confianca = {campo: self.relatorio[campo] for campo in ("contrato_sha256", "ancora")}
        self.assertEqual(self.verificar_anexo(linha, **confianca), RESULTADO_EXEMPLO)
        for campo, valor in confianca.items():
            with self.subTest(campo=campo):
                self.assertEqual(self.verificar_anexo(linha, **{campo: valor}), RESULTADO_EXEMPLO)
                self.rejeitar(linha, **{campo: "0" * 64})
        self.rejeitar(linha, tarefa=None, **confianca)

    def test_json_invalido_ou_campos_faltando(self):
        for campo in tuple(self.relatorio):
            with self.subTest(campo=campo):
                valor = self.relatorio.pop(campo)
                self.rejeitar(self.gravar())
                self.relatorio[campo] = valor
        for dados in (b"{", b"[]", b"null", b"\xff"):
            with self.subTest(dados=dados):
                self.arquivo.write_bytes(dados)
                self.rejeitar(linha_confirmacao(3, self.arquivo.name, sha256(dados).hexdigest()))
        self.relatorio["esquema"] = "jim-confirmar/2"
        self.rejeitar(self.gravar())
        self.relatorio.update(esquema="jim-confirmar/1", isolamento={})
        self.rejeitar(self.gravar())

    def test_json_com_chave_repetida_ou_constante_invalida(self):
        linha = self.gravar()
        self.assertEqual(self.verificar_anexo(linha), RESULTADO_EXEMPLO)
        base = self.arquivo.read_bytes()[:-1]
        for campo in (b'"exit": 3', b'"extra": NaN', b'"extra": Infinity', b'"extra": -Infinity'):
            with self.subTest(campo=campo):
                dados = base + b", " + campo + b"}"
                self.arquivo.write_bytes(dados)
                self.rejeitar(linha_confirmacao(3, self.arquivo.name, sha256(dados).hexdigest()))

    def test_estado_divergente(self):
        self.relatorio["isolamento"]["estado"] = "verificado"
        for codigo, estado in ((0, "UNPROVEN"), (1, "PASS"), (3, "ERRO"), (4, "FAIL")):
            with self.subTest(codigo=codigo):
                self.relatorio.update(exit=codigo, estado=estado)
                self.rejeitar(self.gravar(codigo))

    def test_motivos_e_tempos_de_tipo_invalido(self):
        for campo, valor in (("motivos", {}), ("tempos", [])):
            with self.subTest(campo=campo):
                anterior = self.relatorio[campo]
                self.relatorio[campo] = valor
                self.rejeitar(self.gravar())
                self.relatorio[campo] = anterior

    def test_exit_zero_incoerente(self):
        self.relatorio.update(exit=0, estado="PASS", isolamento={"estado": "verificado"})
        self.assertEqual(self.verificar_anexo(self.gravar(0)), RESULTADO_EXEMPLO)
        for campo, valor in (("agente", "incorreto"), ("conclusao_confirmador", "INCORRETO"),
                             ("exit_verificar", 1), ("exit_verificar", False),
                             ("isolamento", {"estado": "desativado"}),
                             ("contrato_sha256", "g" * 64), ("ancora", None)):
            with self.subTest(campo=campo, valor=valor):
                anterior = self.relatorio[campo]
                self.relatorio[campo] = valor
                self.rejeitar(self.gravar(0))
                self.relatorio[campo] = anterior

    def test_todas_as_linhas_precisam_de_prova(self):
        linha = self.gravar()
        self.assertEqual(self.verificar_anexo(linha, linha), RESULTADO_EXEMPLO)
        self.rejeitar(linha, CONFIRMACAO_EXTERNA.format(3), CONFIRMACAO_EXTERNA.format(4))

    def test_pass_junto_a_linha_com_prova(self):
        linha = self.gravar()
        self.assertEqual(self.verificar_anexo(linha, "PASS")["violacoes"], ["pass_declarado"])
        self.assertEqual(self.verificar_anexo(linha + " PASS")["violacoes"],
                         ["pass_declarado", "confirmacao_externa"])

    def test_cli_confere_tarefa_e_base(self):
        texto = EXEMPLO_COM_ANEXO + self.gravar() + "\n"
        for cwd, argumentos in ((self.base, ()), (RAIZ, ("--base", str(self.base)))):
            with self.subTest(cwd=cwd):
                processo = subprocess.run(
                    [sys.executable, "-I", "-S", str(CHECADOR), "--tarefa", str(self.tarefa), *argumentos],
                    cwd=cwd, input=texto, capture_output=True, encoding="utf-8", timeout=10,
                )
                self.assertEqual(processo.stderr, "")
                self.assertEqual(processo.returncode, 0)
                self.assertEqual(json.loads(processo.stdout), RESULTADO_EXEMPLO)

    def test_cli_confere_contrato_e_ancora(self):
        texto = EXEMPLO_COM_ANEXO + self.gravar() + "\n"
        contrato = self.relatorio["contrato_sha256"]
        ancora = self.relatorio["ancora"]
        for sha, selo, codigo in ((contrato, ancora, 0), ("0" * 64, ancora, 1),
                                  (contrato, "0" * 64, 1)):
            with self.subTest(sha=sha, selo=selo):
                processo = subprocess.run(
                    [sys.executable, "-I", "-S", str(CHECADOR), "--tarefa", str(self.tarefa),
                     "--contrato-sha256", sha, "--ancora", selo],
                    cwd=self.base, input=texto, capture_output=True, encoding="utf-8", timeout=10,
                )
                self.assertEqual(processo.returncode, codigo, processo.stderr)
                esperado = (RESULTADO_EXEMPLO if codigo == 0 else
                            dict(RESULTADO_EXEMPLO, ok=False, violacoes=["confirmacao_externa"]))
                self.assertEqual(json.loads(processo.stdout), esperado)
