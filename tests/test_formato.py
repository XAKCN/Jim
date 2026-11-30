import json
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
Não verificado: reprodução fora do agente (`jim verificar --contrato <confiável> --reproduzir`)
"""
RESULTADO_EXEMPLO = {
    "ok": True, "violacoes": [], "modo": "A", "veredito_final": "UNPROVEN", "exit": 3,
}


class FormatoTest(unittest.TestCase):
    def test_exemplo_nos_tres_arquivos(self):
        for nome in ("llms.txt", "GAUNTLET.md", "AGENTS.md"):
            with self.subTest(arquivo=nome):
                texto = (RAIZ / nome).read_text(encoding="utf-8")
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
            ("linha1", EXEMPLO.replace("teto UNPROVEN", "teto PASS")),
            ("afirmacao", EXEMPLO.replace(afirmacao, "Afirmação:  ")),
            ("tabela", EXEMPLO.replace(cabecalho + "\n", "")),
            ("tabela", EXEMPLO.replace(separador + "\n", "")),
            ("tabela", EXEMPLO.replace(dados + "\n", "")),
            ("tabela", EXEMPLO.replace("| UNPROVEN |", "| UNPROVEN | extra |")),
            ("pass_declarado", EXEMPLO.replace("| UNPROVEN |", "| PASS |")),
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
