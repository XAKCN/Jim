from hashlib import sha256
import json
from pathlib import Path
import re
from shutil import copytree, ignore_patterns
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from urllib.parse import urlsplit

from jim import _core

from tests.candidato import CONTRATO, contrato_bytes
from tests.diferencial import vigia
from tests.test_cli import chamar


RAIZ = Path(__file__).resolve().parents[1]
RAW = "https://raw.githubusercontent.com/XAKCN/Jim/main/"
LINK_RAW = re.compile(r'https://raw\.githubusercontent\.com/[^\s)>`\]"|]+')
SONDA_HTTP = r"curl -sS -m 5 -I -o /dev/null -w '%{http_code}\n' https://github.com"
SONDA_HTTP_ANTIGA = "curl -sS -m 5 -I https://github.com"
BLOCO = re.compile(rb"(?m)^[ \t]*```([^`\r\n]*)\r?\n(.*?)^[ \t]*```[ \t]*\r?$", re.S)
ARQUIVOS_MINIMOS = ("jim.json", "sonda.py", "valor.txt")


class DocumentacaoLLMTest(unittest.TestCase):
    def test_entrada_do_gauntlet(self):
        dados = (RAIZ / "llms.txt").read_bytes()
        self.assertLessEqual(len(dados), 8_950)
        texto = dados.decode("utf-8")
        for trecho in (
            "## Antes de enviar",
            "gauntlet armado: modo <A|B>; sem teto",
            "gauntlet armado: modo A; sem teto", "UNPROVEN",
            "Modo A (terminal)", "Modo B (só web)", "uvx --from git+https://github.com/XAKCN/Jim",
            SONDA_HTTP,
            "| 0 | PASS |", "| 1 | FAIL |", "| 2 | UNKNOWN |", "| 3 | UNPROVEN |",
            "| 4 | Erro sem veredito |",
            f"[contrato]: {RAW}CONTRATO.md",
        ):
            with self.subTest(trecho=trecho):
                self.assertIn(trecho, texto)
        linhas = texto.splitlines()
        self.assertEqual(linhas[0], "# Jim")
        self.assertIn("Verificador roda em outro ambiente.", texto)
        self.assertRegex(texto, r"(?m)^- \*\*Juiz paralelo\.\*\* Em A, .*\bNão aprova\.")
        self.assertIn("(ciclo, hash do contrato, hash do fecho)`. Se o fecho mudar, ambas caducam.", texto)
        for papel in ("Agente", "Juiz paralelo"):
            self.assertRegex(texto, rf"(?m)^- \*\*{papel}\.\*\*.*`jim loop`")
        resumo = next(linha for linha in linhas[1:] if linha.strip())
        self.assertTrue(resumo.startswith("> "))
        self.assertIn("você DEVE começar pela linha 1", resumo)
        self.assertIn("Anexo (formato pedido):", resumo)
        primeira_secao = next((linha for linha in linhas if linha.startswith("## ")), None)
        self.assertEqual(primeira_secao, "## Template de resposta obrigatório")
        self.assertRegex(texto, r"(?m)^\| 1 \| FAIL \| .*reprodução que cobre o fecho.*resultado ou controle negativo")
        self.assertRegex(texto, r"(?m)^\| 3 \| UNPROVEN \| .*incompleta ou sem cobrir o fecho \(J-P2/J-P3\)")
        self.assertRegex(texto, r"(?m)^\| 3 \| UNPROVEN \| .*duas aceitas no núcleo divergem \(J-N3\)")
        self.assertRegex(texto, r"(?m)^\| 3 \| UNPROVEN \| .*J-N2 sai sem JSON antes do gate se o hash externo do contrato diverge")

    def test_frase_canonica(self):
        frase = ("Um PASS só sai com reprodução fora do agente em Modo A. "
                 "Sem reprodução, o máximo em A é `UNPROVEN`.").encode()
        for nome in ("CONTRATO.md", "AGENTS.md", "llms.txt"):
            with self.subTest(nome=nome):
                linhas = (RAIZ / nome).read_bytes().splitlines(keepends=True)
                self.assertEqual([linha for linha in linhas if linha.startswith(b"Um PASS s")], [frase + b"\n"])

    def test_sonda_http_para_instalacao(self):
        texto = (RAIZ / "llms.txt").read_text(encoding="utf-8")
        self.assertNotIn(SONDA_HTTP_ANTIGA, texto, "Remova a sonda de cabeçalhos")
        self.assertRegex(texto, r"(?m)^Para instalar.*sonde uma vez:.*Qualquer código HTTP")

    def test_llms_explica_r34_e_rejeicao(self):
        texto = (RAIZ / "llms.txt").read_text(encoding="utf-8")
        regra = re.search(r"R-3\.4[^\n]*(?:\n(?!\s*\n)[^\n]*)*", texto)
        self.assertIsNotNone(regra, "Falta explicar R-3.4")
        trecho = regra[0]
        for requisito in (
            r"controles_negativos",
            r"lista não vazia de objetos não vazios",
            r"\bchaves?\b.*\bdepende_de\b",
            r"(?:sem|não|proibid).*\.py|\.py.*(?:proibid|vedad)",
            r"(?:texto|string)\s+(?:ou|e)\s+`?(?:nulo|null)",
            r"Texto ou nulo substitui ou remove o arquivo, respectivamente",
        ):
            with self.subTest(requisito=requisito):
                self.assertRegex(trecho, "(?is)" + requisito)
        self.assertRegex(texto, r"(?im)(?:critério[^.\n]*rejeit|viol[ae][^.\n]*propriedade)")
        self.assertRegex(texto, r"(?im)(?:não basta|insuficiente|não é suficiente)[^.\n]*(?:mudar|alterar|trocar)")

    def test_llms_modelo_r34_valido(self):
        dados = (RAIZ / "llms.txt").read_bytes()
        for bloco in BLOCO.finditer(dados):
            if bloco[1].split()[:1] != [b"json"] and not bloco[2].lstrip().startswith(b"{"):
                continue
            documento = _core.json_estrito(bloco[2])
            if not isinstance(documento, dict):
                continue
            modelo = dict(CONTRATO["criterios"]["dobro"], **documento)
            criterios = documento.get("criterios", {"modelo": modelo})
            if any("depende_de" in criterio and criterio.get("controles_negativos")
                   for criterio in criterios.values()):
                contrato = documento if "esquema" in documento else dict(CONTRATO, criterios=criterios)
                caminhos = {caminho for criterio in criterios.values()
                            for caminho in [criterio["comando"][0], *criterio.get("depende_de", [])]}
                _core.validar_contrato(contrato, sorted(caminhos))
                return
        self.fail("Falta um modelo JSON válido com depende_de e controles_negativos")

    def test_llms_demo_opcional_e_prova_obrigatoria(self):
        texto = (RAIZ / "llms.txt").read_text(encoding="utf-8")
        for requisito, padrao in (
            ("demo opcional", r"\bdemo\b[^.]*diagnóstico[^.]*opcional|\bdemo\b[^.]*opcional[^.]*diagnóstico"),
            ("prova obrigatória", r"\bjim provar\b[^.]*(?:obrigatóri|continua necessári)"),
        ):
            with self.subTest(requisito=requisito):
                self.assertIsNotNone(re.search(padrao, texto, re.I), f"Falta dizer que {requisito}")
        passos = texto.split("## Passos do modo A", 1)[-1].split("\n## ", 1)[0]
        self.assertNotRegex(passos, r"(?im)^.*\bREADME(?:\.md)?\b.*(?:instala|\bdemo\b)")
        self.assertNotRegex(passos, r"(?im)^.*(?:instala|\bdemo\b).*\bREADME(?:\.md)?\b")
        self.assertRegex(passos, r"(?:2|duas) reproduções idênticas em cópias e ambientes separados")
        minimo = texto.split("## Exemplo mínimo", 1)[-1].split("\n## ", 1)[0]
        self.assertRegex(minimo, r"demo/rodar\.py[^\n]*controle negativo[^\n]*rejeitar[^\n]*tautológico")

    def test_rotulos_do_template(self):
        texto = (RAIZ / "llms.txt").read_text(encoding="utf-8")
        trecho = texto.split("## Template de resposta obrigatório\n", 1)
        self.assertEqual(len(trecho), 2)
        template = trecho[1].split("\n## ", 1)[0]
        for rotulo in ("Afirmação:", "Veredito final:", "Não verificado:", "Anexo (formato pedido):"):
            self.assertIn(rotulo, template)
        self.assertRegex(template, r"(?m)^6\. `Não verificado:`.*Em B, .+`nada`")

    def test_exemplos_validados_pelo_checador(self):
        texto = (RAIZ / "llms.txt").read_text(encoding="utf-8")
        self.assertIn("Em B, não copie o exemplo de A", texto)
        for modo, veredito, codigo in (("A", "UNPROVEN", 3), ("B", "PASS", 0)):
            with self.subTest(modo=modo):
                bloco = texto.split(f"Exemplo só em {modo}\n\n```text\n", 1)[1]
                exemplo = bloco.split("\n```", 1)[0] + "\n"
                self.assertIn(f"\nVeredito final: {veredito} (exit {codigo})\nNão verificado:", exemplo)
                if modo == "B":
                    self.assertRegex(exemplo, r"\b[0-9]{4}-[0-9]{2}-[0-9]{2}\b")
                    for trecho in ("não guiada", "fonte primária", "observado:", "subagente cego"):
                        self.assertIn(trecho, exemplo)
                processo = subprocess.run(
                    [sys.executable, str(RAIZ / "tools/checar_formato.py"), "--modo", modo],
                    input=exemplo, capture_output=True, encoding="utf-8", timeout=30,
                )
                self.assertEqual(processo.returncode, 0, processo)
                self.assertEqual(json.loads(processo.stdout), {
                    "ok": True, "violacoes": [], "modo": modo, "veredito_final": veredito, "exit": codigo,
                })

    def test_sem_teto_e_sem_pass_do_agente(self):
        texto = (RAIZ / "llms.txt").read_text(encoding="utf-8")
        self.assertIn("`gauntlet armado: modo <A|B>; sem teto`. Sem limite de rodadas.", texto)
        self.assertIn("`jim provar` dá no máximo `UNPROVEN`.", texto)
        self.assertIn("Só inicie outra rodada se indicar qual teste inédito e viável", texto)
        self.assertNotIn("UNPROVEN (pronto)", texto)
        self.assertNotIn("UNPROVEN (falta prova)", texto)
        self.assertNotIn("Não há teto UNPROVEN", texto)
        self.assertIn("Em A, não declare aprovação nem escreva PASS (nem homóglifos) na resposta ou no anexo.", texto)
        self.assertIn("Saída 0 de `--help`, `--version` ou `jim cadeia verificar` nunca dá PASS.", texto)
        self.assertIn("Em Modo A, o agente não declara PASS, mesmo que veja saída 0.",
                      (RAIZ / "AGENTS.md").read_text(encoding="utf-8"))

    def test_veredito_sem_jim_em_modo_a(self):
        texto = (RAIZ / "llms.txt").read_text(encoding="utf-8")
        passos = texto.split("## Cinco passos em A/B\n", 1)[1].split("\n## ", 1)[0]
        self.assertRegex(passos, r"(?m)^4\. Em A, [^\n]*Sem `jim`, [^\n]*FAIL se contradiz, "
                         r"UNKNOWN se faltam dados, UNPROVEN sem reprodução\.")

    def test_regras_da_evidencia_web(self):
        texto = (RAIZ / "llms.txt").read_text(encoding="utf-8")
        regras = texto.split("## Evidência web em B\n", 1)[1].split("\n## ", 1)[0]
        for regra in (
            r"subagente cego[^\n]*sem ver a conclusão[^\n]*PASS",
            r"[Ss]em ferramenta de subagente[^\n]*PASS[^\n]*fonte primária lida na sessão",
            r"estimativa ou projeção[^\n]*fonte[^\n]*data ISO[^\n]*base",
            r"[Mm]emória[^\n]*UNKNOWN",
            r"fonte primária contradiz[^\n]*FAIL",
            r"DIVERGÊNCIA[^\n]*[Bb]loqueie PASS",
        ):
            with self.subTest(regra=regra):
                self.assertRegex(regras, regra)

    def test_modo_b_contexto_e_orcamento(self):
        dados = (RAIZ / "llms.txt").read_bytes()
        self.assertLessEqual(len(dados), 8_950)
        regras = dados.decode("utf-8").split("## Evidência web em B\n", 1)[1].split("\n## ", 1)[0]
        for regra in (
            r"Em B, basta `llms\.txt`\. Dispense `CONTRATO\.md`",
            r"extração limpa em Markdown[^\n]*Firecrawl[^\n]*quando disponível[^\n]*busca web nativa",
            r"resumos multi-assunto[^\n]*1–2 buscas de fonte primária por alegação",
            r"portal travar[^\n]*feche logo a triagem da linha com UNPROVEN",
            r"data de consulta ISO AAAA-MM-DD fora da URL",
        ):
            with self.subTest(regra=regra):
                self.assertRegex(regras, regra)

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
        self.assertIn("abra [llms.txt](llms.txt) e responda com o template dele", texto)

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
    def test_llms_embute_e_prova_exemplo_minimo(self):
        dados = (RAIZ / "llms.txt").read_bytes()
        blocos = {}
        for bloco in BLOCO.finditer(dados):
            anteriores = dados[:bloco.start()].rstrip().splitlines()
            titulo = anteriores[-1] if anteriores else b""
            for nome in ARQUIVOS_MINIMOS:
                arquivo = rb"(?<![\w./-])" + re.escape(nome.encode()) + rb"(?![\w./-])"
                if re.search(arquivo, bloco[1]) or re.search(arquivo, titulo):
                    self.assertNotIn(nome, blocos, f"Bloco duplicado para {nome}")
                    blocos[nome] = bloco[2]
        self.assertEqual(set(blocos), set(ARQUIVOS_MINIMOS), "Faltam blocos nomeados do exemplo mínimo")

        with TemporaryDirectory() as temporario:
            raiz = Path(temporario)
            for nome, conteudo in blocos.items():
                self.assertEqual(conteudo, (RAIZ / "exemplos/minimo" / nome).read_bytes(), nome)
                (raiz / nome).write_bytes(conteudo)
            # Só provar em subprocesso, sem pedir a reprodução coberta pela vigia.
            processo = chamar("provar", raiz=raiz)
            self.assertEqual(processo.returncode, 3, processo)
            self.assertEqual(_core.json_estrito(processo.stdout.encode("utf-8"))["veredito"], "UNPROVEN")
            fecho = _core.json_estrito((raiz / ".jim" / "fecho.json").read_bytes())
        self.assertEqual(fecho["gate"]["criterios"]["dobro"]["resultado"], "PASS")
        controle, = fecho["execucoes"][0]["controles_negativos"]
        self.assertIs(controle["alterado"], True)
        self.assertEqual(controle["exit_code"], 0)
        self.assertEqual(controle["saida"], {"dobro": 6})
        self.assertEqual(fecho["execucoes"][0]["saida"], {"dobro": 4})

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
