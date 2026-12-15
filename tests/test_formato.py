import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from tools.checar_formato import dominio_registravel, verificar, verificar_aprovador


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
                "**PASS**", "`PASS`", "## Veredito final: PASS", "> veredito: PASS",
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

    def test_marcas_unproven_no_protocolo_manual(self):
        base = EXEMPLO.replace("modo A", "modo B")
        for marca in ("UNPROVEN (pronto)", "UNPROVEN (falta prova)"):
            for modo in ("B", "C"):
                with self.subTest(marca=marca, modo=modo):
                    texto = base.replace("modo B", f"modo {modo}").replace("| UNPROVEN |", f"| {marca} |")
                    self.assertEqual(verificar(texto, modo), dict(RESULTADO_EXEMPLO, modo=modo))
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
        with self.subTest(caso="final marcado"):
            texto = base.replace("Veredito final: UNPROVEN (exit 3)", "Veredito final: UNPROVEN (pronto) (exit 3)")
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


class AprovadorModoBTest(unittest.TestCase):
    FIFA_PT = "Checagem 1 (guiada): https://www.fifa.com/pt/tournaments/mens/worldcup/2002korea-japan; observado: Brasil 2 x 0 Alemanha"
    FIFA_EN = "Checagem 2 (não guiada): https://www.fifa.com/tournaments/mens/worldcup/2002korea-japan; observado: Brazil beat Germany"
    CBF = "Checagem 2 (não guiada): https://www.cbf.com.br/selecao-brasileira/noticias; observado: quinto título mundial"
    PASS_COM_MOTIVO = "Aprovador (modo B): PASS; afirmação: O Brasil venceu a Copa de 2002; motivo: FIFA e CBF registram 2 a 0"

    def checar(self, *linhas):
        return verificar_aprovador("\n".join(linhas) + "\n")

    def test_caso_real_duas_paginas_fifa_sem_motivo(self):
        saida = self.checar("Aprovador (modo B): PASS; afirmação: O Brasil venceu a Copa de 2002",
                            self.FIFA_PT, self.FIFA_EN)
        self.assertFalse(saida["ok"])
        self.assertEqual(saida["violacoes"], ["motivo", "pass_sem_dominios_independentes"])

    def test_fifa_e_cbf_com_motivo_e_nao_guiada(self):
        saida = self.checar(self.PASS_COM_MOTIVO, self.FIFA_PT, self.CBF)
        self.assertTrue(saida["ok"], saida)
        self.assertEqual(saida["vereditos"], ["PASS"])

    def test_subdominio_do_mesmo_site(self):
        saida = self.checar(self.PASS_COM_MOTIVO, self.FIFA_PT,
                            "Checagem 2 (não guiada): https://ru.qa.fifa.com/tournaments; observado: Brazil won")
        self.assertEqual(saida["violacoes"], ["pass_sem_dominios_independentes"])

    def test_sem_nao_guiada(self):
        saida = self.checar(self.PASS_COM_MOTIVO, self.FIFA_PT,
                            "Checagem 2 (guiada): https://www.cbf.com.br/selecao; observado: quinto título")
        self.assertEqual(saida["violacoes"], ["pass_sem_nao_guiada"])

    def test_nao_guiada_sem_dominio_registravel(self):
        for url in ("", "https://localhost", "mailto:a@fifa.com", "data:a@cbf.com.br"):
            with self.subTest(url=url):
                saida = self.checar(self.PASS_COM_MOTIVO, self.FIFA_PT,
                                    self.CBF.replace("não guiada", "guiada"),
                                    f"Checagem 3 (não guiada): {url}; observado: x")
                self.assertFalse(saida["ok"])
                self.assertEqual(saida["violacoes"], ["pass_sem_nao_guiada"])

    def test_pass_com_uma_checagem(self):
        self.assertIn("pass_sem_dominios_independentes", self.checar(self.PASS_COM_MOTIVO, self.CBF)["violacoes"])

    def test_fail_e_unproven_so_precisam_de_motivo(self):
        for veredito in ("FAIL", "UNPROVEN"):
            with self.subTest(veredito=veredito):
                self.assertTrue(self.checar(f"Aprovador (modo B): {veredito}; afirmação: x; motivo: fonte única")["ok"])
                self.assertEqual(self.checar(f"Aprovador (modo B): {veredito}; afirmação: x; motivo: ")["violacoes"],
                                 ["motivo"])
                self.assertEqual(self.checar(f"Aprovador (modo B): {veredito}; afirmação: x")["violacoes"], ["motivo"])

    def test_motivo_vazio_no_pass(self):
        for motivo in ("", "   ", "\u200b", "\u3164", "\ufeff", "\u00ad"):
            with self.subTest(motivo=motivo):
                saida = self.checar(f"Aprovador (modo B): PASS; afirmação: x; motivo:{motivo}",
                                    self.FIFA_PT, self.CBF)
                self.assertFalse(saida["ok"])
                self.assertEqual(saida["violacoes"], ["motivo"])

    def test_afirmacao_vazia_no_pass(self):
        for afirmacao in ("", "   ", "\u200b", "\u3164"):
            with self.subTest(afirmacao=afirmacao):
                saida = self.checar(f"Aprovador (modo B): PASS; afirmação:{afirmacao}; motivo: m",
                                    self.FIFA_PT, self.CBF)
                self.assertEqual(saida["violacoes"], ["afirmacao"])

    def test_observado_vazio_no_pass(self):
        for observado in ("", "   ", "\u200b", "\u3164"):
            with self.subTest(observado=observado):
                saida = self.checar(self.PASS_COM_MOTIVO, self.FIFA_PT,
                                    f"Checagem 2 (não guiada): cbf.com.br; observado: {observado}")
                self.assertFalse(saida["ok"])
                self.assertEqual(saida["violacoes"], ["observado"])

    def test_independencia_pelo_dominio_registravel(self):
        casos = (
            ("exemplo.com.br", "outro.com.br", []),
            ("a.exemplo.com.br", "b.exemplo.com.br", ["pass_sem_dominios_independentes"]),
            ("a.foo.ck", "b.bar.ck", []),  # Com *.ck, foo.ck e bar.ck são sufixos públicos.
            ("foo.ck", "bar.ck", ["pass_sem_dominios_independentes", "pass_sem_nao_guiada"]),
            ("fußball.de", "xn--fuball-cta.de", ["pass_sem_dominios_independentes"]),
        )
        for primeiro, segundo, violacoes in casos:
            with self.subTest(primeiro=primeiro, segundo=segundo):
                saida = self.checar(self.PASS_COM_MOTIVO,
                                    f"Checagem 1 (guiada): {primeiro}; observado: x",
                                    f"Checagem 2 (não guiada): {segundo}; observado: x")
                self.assertEqual(saida["violacoes"], violacoes)
                self.assertEqual(saida["ok"], not violacoes)

    def test_uma_linha_por_afirmacao(self):
        saida = self.checar(self.PASS_COM_MOTIVO, self.FIFA_PT, self.CBF,
                            "Aprovador (modo B): UNPROVEN; afirmação: campanha invicta", self.FIFA_EN)
        self.assertEqual(saida["violacoes"], ["motivo"])
        self.assertEqual(saida["vereditos"], ["PASS", "UNPROVEN"])

    def test_checagens_valem_para_o_veredito_acima(self):
        saida = self.checar("Aprovador (modo B): UNPROVEN; afirmação: a; motivo: m", self.FIFA_PT, self.CBF,
                            self.PASS_COM_MOTIVO.replace("2002", "2002 de novo"))
        self.assertIn("pass_sem_dominios_independentes", saida["violacoes"])

    def test_linhas_em_lista_e_cerca(self):
        linhas = [f"- \u0060{linha}\u0060" for linha in (self.PASS_COM_MOTIVO, self.FIFA_PT, self.CBF)]
        self.assertTrue(self.checar(*linhas)["ok"])

    def test_formato_invalido(self):
        for texto, violacao in (
            ("", "aprovador"),
            ("gauntlet armado: modo B; sem teto", "linha_aprovador"),
            (self.FIFA_PT, "checagem_sem_veredito"),
            ("Aprovador (modo B): UNKNOWN; afirmação: x; motivo: m", "veredito_aprovador"),
            ("Aprovador (modo B): PASS; motivo: m", "afirmacao"),
        ):
            with self.subTest(texto=texto):
                self.assertIn(violacao, verificar_aprovador(texto)["violacoes"])

    def test_dominio_registravel(self):
        casos = (
            ("https://www.fifa.com/pt", "fifa.com"),
            ("fifa.com", "fifa.com"),
            ("https://ru.qa.fifa.com/x", "fifa.com"),
            ("https://www.cbf.com.br/a", "cbf.com.br"),
            ("https://x.gov.br", "x.gov.br"),
            ("http://news.bbc.co.uk/sport", "bbc.co.uk"),
            ("WWW.FIFA.COM.:443/pt", "fifa.com"),
            ("//www.cbf.com.br/a", "cbf.com.br"),
            ("https://www.exemplo.co.kr/", "exemplo.co.kr"),
            ("a.foo.ck", "a.foo.ck"),
            ("a.www.ck", "www.ck"),  # !www.ck tem precedência sobre *.ck.
            ("www.ck", "www.ck"),
            ("www.exemplo.blogspot.com", "exemplo.blogspot.com"),
            ("www.exemplo.公司.cn", "exemplo.xn--55qx5d.cn"),
            ("www.exemplo.xn--55qx5d.cn", "exemplo.xn--55qx5d.cn"),
            ("fußball.de", None),
            ("xn--fuball-cta.de", "xn--fuball-cta.de"),
            ("mailto:a@fifa.com", None),
            ("data:a@cbf.com.br", None),
            ("ftp://fifa.com", None),
            ("https:a@fifa.com", None),
            ("foo.ck", None),
            ("com.br", None),
            ("https://127.0.0.1:443", None),
            ("https://[2001:db8::1]", None),
            ("https://[2001:db8::1", None),
            ("localhost", None),
            ("a..com", None),
            ("a.invalid", None),
        )
        for url, esperado in casos:
            with self.subTest(url=url):
                self.assertEqual(dominio_registravel(url), esperado)

    def test_cli_aprovador(self):
        checador = RAIZ / "tools" / "checar_formato.py"
        casos = (
            ("\n".join((self.PASS_COM_MOTIVO, self.FIFA_PT, self.CBF)), 0),
            ("\n".join(("Aprovador (modo B): PASS; afirmação: x", self.FIFA_PT, self.FIFA_EN)), 1),
        )
        for texto, codigo in casos:
            with self.subTest(codigo=codigo):
                processo = subprocess.run([sys.executable, str(checador), "--aprovador"], input=texto,
                                          capture_output=True, encoding="utf-8", check=False)
                self.assertEqual(processo.returncode, codigo, processo.stdout)
        processo = subprocess.run([sys.executable, str(checador), "--aprovador", "--modo", "B"], input="",
                                  capture_output=True, encoding="utf-8", check=False)
        self.assertEqual(processo.returncode, 4)
