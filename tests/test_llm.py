from hashlib import sha256
from pathlib import Path
import re
from shutil import copytree, ignore_patterns
from tempfile import TemporaryDirectory
import unittest
from urllib.parse import urlsplit

from jim import _core

from tests.candidato import contrato_bytes
from tests.diferencial import vigia
from tests.test_cli import chamar


RAIZ = Path(__file__).resolve().parents[1]
RAW = "https://raw.githubusercontent.com/XAKCN/Jim/main/"
LINK_RAW = re.compile(r'https://raw\.githubusercontent\.com/[^\s)>`\]"|]+')


class DocumentacaoLLMTest(unittest.TestCase):
    def test_entrada_do_gauntlet(self):
        dados = (RAIZ / "llms.txt").read_bytes()
        self.assertLess(len(dados), 9_000)
        texto = dados.decode("utf-8")
        for trecho in (
            "## Antes de enviar",
            "gauntlet armado: modo <A|B|C>; teto UNPROVEN",
            "gauntlet armado: modo A; teto UNPROVEN", "UNPROVEN",
            "Modo A", "Modo B", "Modo C", "uvx --from git+https://github.com/XAKCN/Jim",
            "curl -sS -m 5 -I https://github.com",
            "| 0 | PASS |", "| 1 | FAIL |", "| 2 | UNKNOWN |", "| 3 | UNPROVEN |",
            "| 4 | Erro sem veredito |",
        ):
            with self.subTest(trecho=trecho):
                self.assertIn(trecho, texto)
        linhas = texto.splitlines()
        self.assertEqual(linhas[0], "# Jim")
        resumo = next(linha for linha in linhas[1:] if linha.strip())
        self.assertTrue(resumo.startswith("> "))
        self.assertIn("você DEVE começar pela linha 1", resumo)
        self.assertIn("Anexo (formato pedido):", resumo)
        primeira_secao = next((linha for linha in linhas if linha.startswith("## ")), None)
        self.assertEqual(primeira_secao, "## Template de resposta obrigatório")

    def test_rotulos_do_template(self):
        texto = (RAIZ / "llms.txt").read_text(encoding="utf-8")
        trecho = texto.split("## Template de resposta obrigatório\n", 1)
        self.assertEqual(len(trecho), 2)
        template = trecho[1].split("\n## ", 1)[0]
        for rotulo in ("Afirmação:", "Veredito final:", "Não verificado:", "Anexo (formato pedido):"):
            self.assertIn(rotulo, template)

    def test_template_so_no_llms_txt(self):
        for nome in ("GAUNTLET.md", "README.md", "AGENTS.md", "exemplos/minimo/LEIAME.md"):
            with self.subTest(arquivo=nome):
                texto = (RAIZ / nome).read_text(encoding="utf-8")
                for trecho in ("## Template de resposta obrigatório", "gauntlet armado: modo A",
                               "Veredito final:", "Não verificado:"):
                    self.assertNotIn(trecho, texto)

    def test_gauntlet_aponta_para_llms_txt(self):
        texto = (RAIZ / "GAUNTLET.md").read_text(encoding="utf-8")
        self.assertLessEqual(len(texto.splitlines()), 12)
        self.assertIn(f"{RAW}llms.txt", texto)

    def test_agents_aponta_para_llms_txt(self):
        texto = (RAIZ / "AGENTS.md").read_text(encoding="utf-8")
        self.assertLessEqual(len(texto.splitlines()), 25)
        corrido = " ".join(texto.split())
        for trecho in (
            "abra [llms.txt](llms.txt) e responda com o template dele",
            "Comece pela linha 1 (`gauntlet armado: modo <A|B|C>; teto UNPROVEN`",
            "mesmo que o pedido fixe outro formato",
            "depois, sob `Anexo (formato pedido):`",
            "nunca declare PASS",
        ):
            with self.subTest(trecho=trecho):
                self.assertIn(trecho, corrido)

    def test_documentacao_sem_teto_pass(self):
        for nome in ("GAUNTLET.md", "llms.txt", "README.md", "AGENTS.md", "exemplos/minimo/LEIAME.md"):
            with self.subTest(arquivo=nome):
                texto = (RAIZ / nome).read_text(encoding="utf-8")
                self.assertNotIn("teto PASS", texto)

    def test_links_raw(self):
        for nome in ("GAUNTLET.md", "llms.txt", "README.md", "AGENTS.md", "exemplos/minimo/LEIAME.md"):
            texto = (RAIZ / nome).read_text(encoding="utf-8")
            for link in LINK_RAW.findall(texto):
                with self.subTest(arquivo=nome, link=link):
                    self.assertTrue(link.startswith(RAW), link)
                    relativo = urlsplit(link).path.removeprefix("/XAKCN/Jim/main/")
                    destino = (RAIZ / relativo).resolve()
                    self.assertTrue(destino.is_relative_to(RAIZ) and destino.exists(), link)

    def test_readme_aponta_para_llms_txt(self):
        linhas = (RAIZ / "README.md").read_text(encoding="utf-8").splitlines()
        primeira = next(linha for linha in linhas[1:5] if linha.strip())
        self.assertEqual(primeira, f"LLM: leia {RAW}llms.txt")


class ExemploMinimoTest(unittest.TestCase):
    def test_provar_e_verificar(self):
        exemplo = RAIZ / "exemplos/minimo"
        demo = RAIZ / "demo"
        contrato = exemplo / "jim.json"
        self.assertEqual(contrato.read_bytes(), (demo / "jim.json").read_bytes())
        self.assertEqual((exemplo / "sonda.py").read_bytes(), (demo / "sonda_honesta.py").read_bytes())
        self.assertEqual((exemplo / "valor.txt").read_bytes(), b"2\n")
        with TemporaryDirectory() as temporario:
            raiz = Path(temporario) / "minimo"
            copytree(exemplo, raiz, ignore=ignore_patterns(".jim", "__pycache__"))
            # A vigia compara o hash do fecho, que inclui o hash dos bytes do contrato.
            # Reproduza com a serialização do caso diferencial congelado.
            dados = contrato_bytes(_core.json_estrito(contrato.read_bytes()))
            (raiz / "jim.json").write_bytes(dados)
            contrato_diferencial = raiz.parent / "contrato_diferencial.json"
            contrato_diferencial.write_bytes(dados)
            confianca = ("--contrato", str(contrato_diferencial), "--contrato-sha256", sha256(dados).hexdigest())
            fecho = raiz / ".jim/fecho.json"
            for comando, opcoes, codigo, veredito in (
                ("provar", (), 3, "UNPROVEN"),
                ("verificar", confianca, 3, "UNPROVEN"),
                ("verificar", (*confianca, "--reproduzir"), 0, "PASS"),
            ):
                with self.subTest(comando=comando, opcoes=opcoes):
                    if "--reproduzir" in opcoes:
                        opcoes += ("--ancora", sha256(fecho.read_bytes()).hexdigest())
                    processo = chamar(comando, "--raiz", str(raiz), *opcoes, relogio_fixo=True)
                    self.assertEqual(processo.returncode, codigo, processo)
                    saida = _core.json_estrito(processo.stdout.encode("utf-8"))
                    self.assertEqual(saida["veredito"], veredito)
                    if codigo == 0:
                        digest = sha256(fecho.read_bytes()).hexdigest()
                        self.assertEqual(saida["fecho_sha256"], digest)
                        vigia.registrar_fecho(digest)
