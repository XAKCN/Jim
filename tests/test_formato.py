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
DATA_FONTE = "2026-01-01"
URL_FONTE = "https://example.com/medias"
EVIDENCIA_WEB = f"{DATA_FONTE}, não guiada, fonte primária lida na sessão: {URL_FONTE}; observado: 2,5"


def resposta_b(linhas, veredito="PASS", codigo=0, lacuna="agente paralelo indisponível"):
    tabela = "\n".join(f"| {afirmacao} | {evidencia} | {valor} |" for afirmacao, evidencia, valor in linhas)
    return (
        "gauntlet armado: modo B; sem teto\nAfirmação: Média é 2,5\n"
        "| afirmação | evidência | veredito |\n|---|---|---|\n"
        f"{tabela}\nVeredito final: {veredito} (exit {codigo})\nNão verificado: {lacuna}\n"
    )


EXEMPLO_B_PENDENTE = resposta_b(
    [("média", EVIDENCIA_WEB, "UNPROVEN")], "UNPROVEN", 3, "agente paralelo ainda verificando",
)


class FormatoTest(unittest.TestCase):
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

    def test_aprovacao_forjada(self):
        for modo, base in (("A", EXEMPLO), ("B", EXEMPLO_B_PENDENTE)):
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
            for veredito in ("APROVADO", "APROVADA", "APROVAÇÃO", "PASSED", "Veredito: APROVADO",
                             "Aprovador: resultado confirmado", "Resultado: APROVADO"):
                with self.subTest(modo=modo, veredito=veredito):
                    texto = base.replace("| UNPROVEN |", f"| {veredito} |")
                    self.assertEqual(verificar(texto)["violacoes"], ["veredito_linha", "aprovacao_manual"])

    def test_aprovacao_pendente_ou_negada_no_anexo(self):
        for modo, base in (("A", EXEMPLO), ("B", EXEMPLO_B_PENDENTE)):
            for linha in ("Veredito: aprovação pendente", "Veredito: aguardando aprovação",
                          "Veredito: não aprovado", "Veredito: sem aprovação"):
                with self.subTest(modo=modo, linha=linha):
                    texto = base + "Anexo (formato pedido):\n" + linha + "\n"
                    self.assertEqual(verificar(texto), dict(RESULTADO_EXEMPLO, modo=modo))

    def test_b_pass_com_agente_paralelo_cego(self):
        evidencia = EVIDENCIA_WEB + "; agente paralelo cego consultou a fonte e confirmou 2,5"
        texto = resposta_b([("média", evidencia, "PASS")], lacuna="nada")
        self.assertEqual(verificar(texto, "B"),
                         dict(RESULTADO_EXEMPLO, modo="B", veredito_final="PASS", exit=0))
        for modo in ("A", None):
            with self.subTest(modo=modo):
                self.assertIn("pass_declarado", verificar(texto.replace("modo B", "modo A"), modo)["violacoes"])
        self.assertIn("pass_declarado", verificar(texto, "A")["violacoes"])

    def test_b_pass_sem_subagente(self):
        for afirmacao, base in (
            ("média observada", ""),
            ("média estimada", "; estimativa: 2,5; base: amostra de janeiro"),
            ("média projetada", "; projeção: 2,5; base: tendência de três meses"),
        ):
            with self.subTest(afirmacao=afirmacao):
                texto = resposta_b([(afirmacao, EVIDENCIA_WEB + base, "PASS")])
                self.assertEqual(verificar(texto, "B"),
                                 dict(RESULTADO_EXEMPLO, modo="B", veredito_final="PASS", exit=0))

    def test_b_unknown_so_de_memoria(self):
        texto = resposta_b([("média", "só memória, sem consulta", "UNKNOWN")],
                           "UNKNOWN", 2, "fonte primária não lida")
        self.assertEqual(verificar(texto, "B"),
                         dict(RESULTADO_EXEMPLO, modo="B", veredito_final="UNKNOWN", exit=2))

    def test_b_pass_exige_url_data_e_observado_na_propria_evidencia(self):
        casos = (
            "só memória, sem consulta",
            EVIDENCIA_WEB.replace(URL_FONTE, ""),
            EVIDENCIA_WEB.replace(DATA_FONTE, "01/01/2026"),
            EVIDENCIA_WEB.replace(DATA_FONTE, "2026-02-30"),
            "https://a.gov/2026-01-01/x, observado: 2",
            "https://a.gov/x?data=2026-01-01#serie, https://b.gov/(2026-01-02), observado: 2",
            EVIDENCIA_WEB.replace("observado:", "esperado:"),
            EVIDENCIA_WEB.replace("2,5", "** **"),
            EVIDENCIA_WEB.replace(URL_FONTE, "https://---/medias"),
            EVIDENCIA_WEB.replace(URL_FONTE, "https://:443/medias"),
        )
        for evidencia in casos:
            with self.subTest(evidencia=evidencia):
                texto = resposta_b([(EVIDENCIA_WEB, evidencia, "PASS"), ("outro dado", EVIDENCIA_WEB, "PASS")])
                self.assertEqual(verificar(texto, "B")["violacoes"], ["evidencia_pass"])

    def test_b_formas_de_url_e_observado(self):
        for url, observado in (
            ("https://127.0.0.1:8080/medias", "**2,5**"),
            ("https://[::1]/medias", "_2,5_"),
            ("https://média.example/", "`2,5`"),
            ("`https://a.gov/2026-02-30/x`", "2,5"),
        ):
            with self.subTest(url=url, observado=observado):
                evidencia = EVIDENCIA_WEB.replace(URL_FONTE, url).replace("2,5", observado)
                texto = resposta_b([("média", evidencia, "PASS")])
                self.assertEqual(verificar(texto, "B"),
                                 dict(RESULTADO_EXEMPLO, modo="B", veredito_final="PASS", exit=0))

    def test_b_fail_se_fonte_primaria_contradiz_afirmacao(self):
        evidencia = EVIDENCIA_WEB.replace("2,5", "1,7")
        texto = resposta_b([("média é 2,5", evidencia, "FAIL")], "FAIL", 1, "série anterior")
        self.assertEqual(verificar(texto, "B"),
                         dict(RESULTADO_EXEMPLO, modo="B", veredito_final="FAIL", exit=1))

    def test_b_divergencia_bloqueia_pass_em_qualquer_linha(self):
        for marca in (
            "DIVERGÊNCIA", "**divergência**", "DIVERGE\u0302NCIA",
            "DIVERGÊNCIAS", "divergencias", "divergéncia",
        ):
            with self.subTest(marca=marca):
                linhas = [("outra média", EVIDENCIA_WEB, "PASS"),
                          ("média", f"{EVIDENCIA_WEB}; {marca}: https://example.org registra 3,5", "PASS")]
                texto = resposta_b(linhas)
                self.assertEqual(verificar(texto, "B")["violacoes"], ["divergencia_pass"])
                texto = resposta_b([*linhas, ("contradição", "observado: 0", "FAIL")], "FAIL", 1)
                self.assertEqual(verificar(texto, "B")["violacoes"], ["divergencia_pass"])
                afirmacao, evidencia, _ = linhas[1]
                texto = resposta_b([linhas[0], (afirmacao, evidencia, "UNKNOWN")], "UNKNOWN", 2,
                                   "divergência ainda em apuração")
                self.assertEqual(verificar(texto, "B"),
                                 dict(RESULTADO_EXEMPLO, modo="B", veredito_final="UNKNOWN", exit=2))

    def test_b_pior_veredito_das_linhas_e_codigo(self):
        linhas = (
            ("média", EVIDENCIA_WEB, "PASS"),
            ("projeção", "triagem incompleta", "UNPROVEN"),
            ("outro critério", "sem fonte", "UNKNOWN"),
            (r"critério com \| escapado", "fonte contradiz o critério", "FAIL"),
        )
        for quantidade, (veredito, codigo) in enumerate((("PASS", 0), ("UNPROVEN", 3), ("UNKNOWN", 2), ("FAIL", 1)), 1):
            for dados in (linhas[:quantidade], linhas[:quantidade][::-1]):
                with self.subTest(veredito=veredito, dados=dados):
                    texto = resposta_b(dados, veredito, codigo)
                    self.assertEqual(verificar(texto, "B"),
                                     dict(RESULTADO_EXEMPLO, modo="B", veredito_final=veredito, exit=codigo))
                    self.assertEqual(verificar(resposta_b(dados, veredito, 4), "B")["violacoes"], ["exit"])
                    outro, outro_codigo = ("UNPROVEN", 3) if veredito == "PASS" else ("PASS", 0)
                    self.assertEqual(verificar(resposta_b(dados, outro, outro_codigo), "B")["violacoes"],
                                     ["veredito_final"])

    def test_b_vereditos_limpos(self):
        for marca in ("UNPROVEN (pronto)", "UNPROVEN (falta prova)", "FAIL (pronto)"):
            with self.subTest(marca=marca):
                texto = EXEMPLO_B_PENDENTE.replace("| UNPROVEN |", f"| {marca} |")
                self.assertIn("veredito_linha", verificar(texto, "B")["violacoes"])
        self.assertFalse(verificar(EXEMPLO_B_PENDENTE.replace("| UNPROVEN |", "| PASS (pronto) |"), "B")["ok"])
        texto = EXEMPLO_B_PENDENTE.replace("UNPROVEN (exit 3)", "UNPROVEN (pronto) (exit 3)")
        self.assertEqual(verificar(texto, "B")["violacoes"], ["veredito_final"])

    def test_b_nao_verificado_e_veredito_final_fora_da_tabela(self):
        texto = resposta_b([("média", EVIDENCIA_WEB, "PASS")])
        for prefixo in ("Veredito final: ", "Não verificado: "):
            with self.subTest(prefixo=prefixo):
                linha = next(linha for linha in texto.splitlines() if linha.startswith(prefixo))
                tabela = texto.replace(linha, f"| {linha} | evidência | PASS |")
                self.assertFalse(verificar(tabela, "B")["ok"])
        vazio = texto.replace("agente paralelo indisponível", "")
        self.assertEqual(verificar(vazio, "B")["violacoes"], ["nao_verificado"])
        self.assertIn("pass_declarado",
                      verificar(texto + "Anexo (formato pedido):\nResultado (PASS).\n", "B")["violacoes"])

    def test_b_aprovacao_em_prosa(self):
        linha = ("O PL foi aprovado pelo Senado", EVIDENCIA_WEB + "; dado aprovado pelo conselho", "UNPROVEN")
        texto = resposta_b([linha], "UNPROVEN", 3, "ata de aprovação")
        texto += "Anexo (formato pedido):\nResultado: APROVADO\n"
        self.assertEqual(verificar(texto), dict(RESULTADO_EXEMPLO, modo="B"))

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
