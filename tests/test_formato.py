import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from tools.checar_formato import verificar


RAIZ = Path(__file__).resolve().parents[1]
CHECADOR = RAIZ / "tools" / "checar_formato.py"
EXEMPLO = """gauntlet armado: modo A; sem teto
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
EXEMPLO_MANUAL = EXEMPLO.replace("modo A", "modo B").replace(
    "`jim provar` saiu 3; resultado 2.5; controle com [1, 2, 3, 5] rejeitado",
    "não guiada, https://example.com/medias; observado: 2.5",
).replace("| UNPROVEN |", "| UNPROVEN (pronto) |").replace(
    "reprodução fora do agente com contrato de confiança e âncora do fecho",
    "reprodução externa pendente",
)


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
            ("linha1", EXEMPLO.replace(" A;", " C;", 1)),
            ("linha1", EXEMPLO.replace(abertura, "gauntlet armado: modo A (terminal); "
                                       "sem teto até reprodução fora do agente")),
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
                "**PASS**", "`PASS`", "_PASS_", "**P**ASS", "P`A`SS", "`critério`PASS",
                "## Veredito final: PASS", "> veredito: PASS",
                "PASS.", "- [x] PASS", "| x | **PASS** |", '{"veredito": "PASS"}',
                "pAsS", "ＰＡＳＳ",
            )),
            EXEMPLO.split("Não verificado:", 1)[0] + "Não verificado: nada. Veredito final: PASS (exit 0)",
            *(anexo.rstrip("\n") + quebra + "PASS" for quebra in separadores),
            EXEMPLO.replace("sem teto", "teto PASS"),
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

    def test_pass_declarado_com_homoglifos_confusables(self):
        for palavra in ("\ua4d1\ua4ee\ua4e2\ua4e2", "pa\ua4e2\ua4e2", "P\u2c81SS"):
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

    def test_texto_nao_ascii_sem_pass(self):
        for amostra in ("├─── media.py", "────────", "Nota: “a”—", "тест", "αβγδ", "テスト文"):
            with self.subTest(amostra=amostra):
                texto = EXEMPLO_COM_ANEXO + f"{amostra}\n"
                self.assertEqual(verificar(texto), RESULTADO_EXEMPLO)

    def test_itens_nao_verificados(self):
        texto = EXEMPLO.split("Não verificado:", 1)[0]
        texto += "Não verificado:\n- reprodução externa\n- contrato de confiança\n"
        texto += "\nAnexo (formato pedido):\n2.5\n"
        self.assertEqual(verificar(texto), RESULTADO_EXEMPLO)

    def test_reproducao_nao_verificada_no_protocolo_manual(self):
        inicio = EXEMPLO.split("Não verificado:", 1)[0]
        inicio_manual = EXEMPLO_MANUAL.split("Não verificado:", 1)[0]
        concluidas = tuple(f" reprodução externa já {verbo}"
                           for verbo in ("feita", "realizada", "executada", "concluída"))
        for lacuna in (" nada", " contrato de confiança", " Nada.\n- reprodução externa",
                       " reprodução externa", " reprodução externa ainda não executada",
                       " falta a reprodução feita fora do agente",
                       " não falta reprodução externa", " nada falta: reprodução externa",
                       " sem pendência de reprodução externa", " reprodução externa não está pendente",
                       " não falta reprodução externa fora do agente\n- reprodução externa pendente",
                       " falta reprodução externa\n- sem pendências",
                       " falta reprodução externa\n- **Nada.**",
                       " nada. reprodução externa pendente",
                       " reprodução externa concluída", "\n- reprodução externa já foi feita",
                       " reprodução ocorreu fora do agente", " reprodução externa fora do agente já ocorreu",
                       " reprodução fora do agente já foi concluída",
                       " falta reprodução externa; não falta reprodução externa",
                       *concluidas):
            with self.subTest(lacuna=lacuna):
                texto = inicio_manual + "Não verificado:" + lacuna + "\n"
                self.assertEqual(verificar(texto)["violacoes"], ["nao_verificado"])
        for lacuna in (" falta reprodução externa", " reprodução externa pendente",
                       " falta a reprodução externa fora do agente",
                       " falta a reprodução externa\n- a reprodução externa já ocorreu",
                       " falta reprodução externa; reprodução externa já feita",
                       " falta reprodução externa; já foi feita a reprodução externa",
                       " reprodução externa pendente. A reprodução externa já foi concluída",
                       " falta reprodução externa para o fecho atual; "
                       "falta confirmar se a reprodução foi realizada para o fecho anterior",
                       " falta reprodução externa; confirmar se a coleta já foi concluída",
                       " falta reprodução externa. Confirmar se a coleta já foi concluída",
                       " confirmar se a coleta já foi concluída; reprodução externa pendente",
                       " falta reprodução externa; não foi feita a reprodução externa",
                       " falta reprodução externa\n"
                       "- Resultado: aprovação do PL 12 ainda por confirmar na ata oficial.",
                       " falta reprodução externa\n- dado aprovado pelo conselho",
                       "\n- **Reprodução externa pendente**.\n- contrato de confiança não disponível"):
            with self.subTest(lacuna=lacuna):
                texto = inicio_manual + "Não verificado:" + lacuna + "\n"
                self.assertEqual(verificar(texto), dict(RESULTADO_EXEMPLO, modo="B"))
        self.assertEqual(verificar(inicio + "Não verificado: nada\n"), RESULTADO_EXEMPLO)

    def test_aprovacao_forjada(self):
        for modo, base in (("A", EXEMPLO), ("B", EXEMPLO_MANUAL)):
            for linha in (f"Aprovador (modo {modo}): APROVADO; motivo...",
                          f"Aprovador (modo {modo}): resultado confirmado",
                          "Aprovador: resultado confirmado", "Veredito: APROVADO, exit 0",
                          "Veredito: APROVADA, exit 0", "Veredito: PASSED", "Veredito: APROVAÇÃO",
                          "**Veredito:** APROVADO",
                          "Veredito: aprovação pendente; aprovado em seguida"):
                with self.subTest(modo=modo, linha=linha):
                    texto = base + "Anexo (formato pedido):\n" + linha + "\n"
                    self.assertEqual(verificar(texto)["violacoes"], ["aprovacao_manual"])
                    texto = base + "- " + linha + "\n"
                    self.assertEqual(verificar(texto)["violacoes"], ["aprovacao_manual"])
            texto = base.replace("Veredito final: UNPROVEN (exit 3)", "Veredito: APROVADA, exit 0")
            self.assertEqual(verificar(texto)["violacoes"], ["veredito_final", "aprovacao_manual"])
            marca = "UNPROVEN" if modo == "A" else "UNPROVEN (pronto)"
            for veredito in ("APROVADO", "APROVADA", "APROVAÇÃO", "PASSED", "Veredito: APROVADO",
                             "Aprovador: resultado confirmado", "Resultado: APROVADO"):
                with self.subTest(modo=modo, veredito=veredito):
                    texto = base.replace(f"| {marca} |", f"| {veredito} |")
                    self.assertEqual(verificar(texto)["violacoes"], ["veredito_linha", "aprovacao_manual"])

    def test_aprovacao_pendente_ou_negada_no_anexo(self):
        for modo, base in (("A", EXEMPLO), ("B", EXEMPLO_MANUAL)):
            for linha in ("Veredito: aprovação pendente", "Veredito: aguardando aprovação",
                          "Veredito: não aprovado", "Veredito: sem aprovação"):
                with self.subTest(modo=modo, linha=linha):
                    texto = base + "Anexo (formato pedido):\n" + linha + "\n"
                    self.assertEqual(verificar(texto), dict(RESULTADO_EXEMPLO, modo=modo))

    def test_aprovacao_em_prosa_no_protocolo_manual(self):
        dados = EXEMPLO_MANUAL.splitlines()[4]
        linha = "| O PL foi aprovado pelo Senado | https://example.com; observado: dado aprovado pelo conselho | UNPROVEN (pronto) |"
        texto = EXEMPLO_MANUAL.replace(dados, linha)
        texto += "- ata de aprovação\nAnexo (formato pedido):\nResultado: APROVADO\n"
        self.assertEqual(verificar(texto), dict(RESULTADO_EXEMPLO, modo="B"))

    def test_pior_veredito_das_linhas(self):
        original, final = EXEMPLO_MANUAL.split("Veredito final: UNPROVEN (exit 3)", 1)
        desconhecido = "| outro critério | falta o instrumento | UNKNOWN |\n"
        falha = r"| critério com \| escapado | `media.py` contradiz o critério | FAIL |" + "\n"
        casos = ((desconhecido, "UNKNOWN", 2), (falha + desconhecido, "FAIL", 1))
        for dados, veredito, codigo in casos:
            with self.subTest(veredito=veredito):
                texto = original + dados + f"Veredito final: {veredito} (exit {codigo})" + final
                esperado = dict(RESULTADO_EXEMPLO, modo="B", veredito_final=veredito, exit=codigo)
                self.assertEqual(verificar(texto, "B"), esperado)

    def test_marcas_unproven_no_protocolo_manual(self):
        base = EXEMPLO_MANUAL.replace("| UNPROVEN (pronto) |", "| UNPROVEN |")
        for marca in ("UNPROVEN (pronto)", "UNPROVEN (falta prova)"):
            with self.subTest(marca=marca, modo="B"):
                texto = base.replace("| UNPROVEN |", f"| {marca} |")
                self.assertEqual(verificar(texto, "B"), dict(RESULTADO_EXEMPLO, modo="B"))
        for marca in ("UNPROVEN (pronto)", "UNPROVEN (falta prova)", "FAIL (pronto)",
                      "UNPROVEN (outro)", "UNPROVEN (PRONTO)", "UNPROVEN(pronto)"):
            with self.subTest(marca=marca, modo="A"):
                self.assertEqual(verificar(EXEMPLO.replace("| UNPROVEN |", f"| {marca} |"))["violacoes"],
                                 ["veredito_linha"])
        for marca in ("FAIL (pronto)", "UNPROVEN (outro)", "UNPROVEN (PRONTO)", "UNPROVEN(pronto)",
                      "UNPROVEN (pronto) extra"):
            with self.subTest(marca=marca, modo="B"):
                self.assertEqual(verificar(base.replace("| UNPROVEN |", f"| {marca} |"))["violacoes"],
                                 ["veredito_linha"])
        with self.subTest(modo="B", marca="UNPROVEN"):
            self.assertEqual(verificar(base)["violacoes"], ["veredito_linha"])
        with self.subTest(caso="final marcado"):
            texto = EXEMPLO_MANUAL.replace("Veredito final: UNPROVEN (exit 3)",
                                          "Veredito final: UNPROVEN (pronto) (exit 3)")
            self.assertFalse(verificar(texto)["ok"])
        for marca in ("UNPROVEN (pronto)", "UNPROVEN (falta prova)"):
            with self.subTest(marca=marca, caso="pior veredito"):
                texto = base.replace("| UNPROVEN |", f"| {marca} |\n| outro | falta dado | UNKNOWN |")
                texto = texto.replace("Veredito final: UNPROVEN (exit 3)", "Veredito final: UNKNOWN (exit 2)")
                self.assertEqual(verificar(texto, "B"),
                                 dict(RESULTADO_EXEMPLO, modo="B", veredito_final="UNKNOWN", exit=2))
            with self.subTest(marca=marca, caso="PASS continua reprovado"):
                texto = base.replace("| UNPROVEN |", f"| {marca} |") + "Anexo (formato pedido):\nPASS\n"
                self.assertIn("pass_declarado", verificar(texto)["violacoes"])
                self.assertIn("pass_declarado",
                              verificar(base.replace("| UNPROVEN |", "| PASS (pronto) |"))["violacoes"])

    def test_pronto_exige_url_e_observado_na_evidencia(self):
        dados = EXEMPLO_MANUAL.splitlines()[4]
        for evidencia in ("ok", "https://example.com/medias", "observado: 2.5",
                          "https://example.com/medias; observado: \t",
                          "https://example.com/medias; observado: ** **",
                          "https://example.com/medias; observado: __ __",
                          "https://example.com/medias; observado: ` `",
                          "https://example.com/medias; observado: ...",
                          "https://.; observado: 2.5", "https://---/medias; observado: 2.5",
                          "https://:443/medias; observado: 2.5",
                          "https://usuario:senha@---/medias; observado: 2.5"):
            with self.subTest(evidencia=evidencia):
                linha = f"| média | {evidencia} | UNPROVEN (pronto) |"
                self.assertEqual(verificar(EXEMPLO_MANUAL.replace(dados, linha))["violacoes"], ["evidencia_pronto"])
                linha = linha.replace("(pronto)", "(falta prova)")
                self.assertEqual(verificar(EXEMPLO_MANUAL.replace(dados, linha)), dict(RESULTADO_EXEMPLO, modo="B"))
        for url in ("https://127.0.0.1:8080/medias", "https://[::1]/medias", "https://média.example/"):
            with self.subTest(url=url):
                linha = f"| média | {url}; observado: \t2.5 | UNPROVEN (pronto) |"
                self.assertEqual(verificar(EXEMPLO_MANUAL.replace(dados, linha)), dict(RESULTADO_EXEMPLO, modo="B"))
        for valor in ("**2,5**", "_2,5_", "`2,5`"):
            with self.subTest(valor=valor):
                linha = f"| média | https://example.com/medias; observado: {valor} | UNPROVEN (pronto) |"
                self.assertEqual(verificar(EXEMPLO_MANUAL.replace(dados, linha)), dict(RESULTADO_EXEMPLO, modo="B"))
        with self.subTest(caso="divergência resolvida"):
            linha = (
                "| média | https://example.com/medias; observado: 2,5 m; "
                "DIVERGÊNCIA: https://example.org/medias registra 2,49 m, "
                "que arredonda para 2,5 m a uma casa decimal | UNPROVEN (pronto) |"
            )
            self.assertEqual(verificar(EXEMPLO_MANUAL.replace(dados, linha)), dict(RESULTADO_EXEMPLO, modo="B"))

    def test_cli(self):
        with TemporaryDirectory() as temporario:
            arquivo = Path(temporario) / "resposta.txt"
            arquivo.write_text(EXEMPLO, encoding="utf-8")
            casos = (
                ((), 0, RESULTADO_EXEMPLO),
                (("--modo", "A", str(arquivo)), 0, RESULTADO_EXEMPLO),
                (("--modo", "B"), 1, dict(RESULTADO_EXEMPLO, ok=False, violacoes=["linha1"])),
                (("--modo", "C"), 4, self.resultado_erro("uso")),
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
                    if esperado == self.resultado_erro("uso"):
                        self.assertIn("invalid choice", processo.stderr)

    @staticmethod
    def resultado_erro(codigo):
        return {"ok": False, "violacoes": [codigo], "modo": None, "veredito_final": None, "exit": None}
