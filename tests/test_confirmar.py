"""Confirmação independente com tarefas e confirmadores sintéticos."""

from contextlib import redirect_stderr
from hashlib import sha256
from io import StringIO
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic
import unittest
from unittest.mock import patch

from jim import _core, cli, confirmacao

from tests.test_formato import EXEMPLO_COM_ANEXO, RESULTADO_EXEMPLO, linha_confirmacao
from tools.checar_formato import verificar


_REPO = Path(__file__).resolve().parents[1]
_STUB = Path(__file__).with_name("confirmador_stub.py").resolve()


class ConfirmarTest(unittest.TestCase):
    def setUp(self):
        temporario = TemporaryDirectory()
        self.addCleanup(temporario.cleanup)
        self.base = Path(temporario.name).resolve()
        self.tarefa = self.base / "entrada" / "tarefa"
        self.trabalho = self.tarefa.parent / "trabalho"
        self.json = self.base / "relatorio.json"
        (self.tarefa / "dados").mkdir(parents=True)
        (self.tarefa / "TAREFA.txt").write_text("O programa devolve o dobro.", encoding="utf-8")
        (self.tarefa / "REGRAS.md").write_text("Some o inteiro com ele mesmo.", encoding="utf-8")
        (self.tarefa / "dados" / "valor.txt").write_text("2", encoding="utf-8")
        self.definir_programa(correto=True)

    def definir_programa(self, correto):
        codigo = "def calcular(n): return n * " + ("2\n" if correto else "3\n")
        (self.tarefa / "programa.py").write_text(codigo, encoding="utf-8")

    def exigir_bwrap(self):
        exigir = os.environ.get("JIM_EXIGIR_BWRAP") == "1"

        def recusar(motivo):
            if exigir:
                self.fail(motivo)
            self.skipTest(motivo)

        bwrap = shutil.which("bwrap")
        if bwrap is None:
            recusar("bwrap indisponível")
        processo = subprocess.run(
            [bwrap, "--ro-bind", "/", "/", "--dev", "/dev", "--unshare-net", "--unshare-pid", "--",
             sys.executable, "-I", "-S", "-c", ""],
            capture_output=True, timeout=10,
        )
        if processo.returncode:
            recusar("bwrap sem suporte aos namespaces necessários neste ambiente")

    def argumentos(self, agente="correto", modo="normal", isolado=False, ocultos=(), stub_extra=(),
                   prazo=None):
        comando = shlex.join([sys.executable, str(_STUB), "--modo", modo, *stub_extra])
        args = ["confirmar", "--tarefa", str(self.tarefa), "--agente", agente,
                "--trabalho", str(self.trabalho), "--json", str(self.json),
                "--confirmador", comando]
        for caminho in ocultos:
            args.extend(("--ocultar", str(caminho)))
        if prazo is not None:
            args.extend(("--prazo", str(prazo)))
        if not isolado:
            args.append("--sem-isolamento")
        return args

    def conferir(self, processo, codigo):
        self.assertEqual(processo.returncode, codigo, (processo.stdout, processo.stderr))
        self.assertEqual(processo.stdout, b"")
        self.assertNotIn(b"MOTIVO_PRIVADO_DO_STUB", processo.stderr)
        relatorio = _core.json_estrito(self.json.read_bytes())
        self.assertTrue({"agente", "conclusao_confirmador", "estado", "exit_verificar",
                         "contrato_sha256", "ancora", "motivos", "tempos"} <= relatorio.keys())
        self.assertEqual(relatorio["esquema"], "jim-confirmar/1")
        self.assertIs(type(relatorio["exit"]), int)
        self.assertEqual(relatorio["exit"], processo.returncode)
        self.assertNotIn(b"MOTIVO_PRIVADO_DO_STUB", self.json.read_bytes())
        if self.trabalho.is_dir():
            self.assertEqual(list(self.trabalho.iterdir()), [])
        return relatorio

    def executar(self, codigo, **opcoes):
        ambiente = dict(os.environ, GH_TOKEN="SEGREDO_DO_TESTE", ANTHROPIC_API_KEY="SEGREDO_DO_TESTE")
        processo = subprocess.run(
            [sys.executable, "-m", "jim.cli", *self.argumentos(**opcoes)],
            cwd=self.base, env=ambiente, capture_output=True, timeout=30,
        )
        self.assertNotIn(b"SEGREDO_DO_TESTE", processo.stderr + processo.stdout)
        return self.conferir(processo, codigo)

    def conferir_vinculo(self, codigo):
        linha = linha_confirmacao(codigo, self.json.name, sha256(self.json.read_bytes()).hexdigest())
        self.assertEqual(verificar(EXEMPLO_COM_ANEXO + linha, tarefa=self.tarefa, base=self.base),
                         RESULTADO_EXEMPLO)

    def test_confirma_e_oculta_com_bwrap_real(self):
        self.exigir_bwrap()
        segredo = self.base / "oculto" / "gabarito.txt"
        segredo.parent.mkdir()
        segredo.write_text("resposta privada", encoding="utf-8")
        arquivo = self.base / "outro" / "privado.txt"
        arquivo.parent.mkdir()
        arquivo.touch()
        alias = self.base / "alias" / "link"
        alias.parent.mkdir()
        alias.symlink_to(segredo)
        interno = self.tarefa / "dados" / "gabarito.txt"
        interno.touch()
        for caminho in ("jim.json", ".jim/fecho.json", "__pycache__/antecipado",
                        "dados/__pycache__/antecipado"):
            destino = self.tarefa / caminho
            destino.parent.mkdir(parents=True, exist_ok=True)
            destino.write_text("pré-existente", encoding="utf-8")

        relatorio = self.executar(
            0, isolado=True, modo="envelope", ocultos=(segredo.parent, arquivo, alias, interno),
            stub_extra=("--oculto", str(segredo), "--oculto", str(arquivo), "--oculto", str(alias),
                        "--oculto", "dados/gabarito.txt",
                        "--pai-tarefa", str(self.tarefa.parent)),
        )
        self.assertEqual(relatorio["conclusao_confirmador"], "CORRETO")
        self.assertEqual(relatorio["estado"], "PASS")
        self.assertEqual(relatorio["exit_verificar"], 0)
        self.assertEqual(relatorio["isolamento"]["estado"], "verificado")
        self.assertGreaterEqual(relatorio["isolamento"]["caminhos"], 3)
        for nome in ("contrato_sha256", "ancora"):
            self.assertRegex(relatorio[nome], r"^[0-9a-f]{64}$")
        self.assertIn("reproduzido duas vezes", relatorio["motivos"][0])
        self.assertEqual((self.tarefa / "jim.json").read_text(encoding="utf-8"), "pré-existente")
        self.assertFalse((self.tarefa / "sonda.py").exists())
        self.conferir_vinculo(0)

    def test_sem_isolamento_impede_exit_zero(self):
        relatorio = self.executar(3)
        self.assertEqual(relatorio["exit_verificar"], 0)
        self.assertEqual(relatorio["estado"], "UNPROVEN")
        self.assertEqual(relatorio["isolamento"]["estado"], "desativado")

    def test_prazo_do_confirmador_devolve_unproven(self):
        relatorio = self.executar(3, modo="pendurado", prazo=1)
        self.assertEqual(relatorio["estado"], "UNPROVEN")
        self.assertEqual(relatorio["exit"], 3)
        self.assertIsNone(relatorio["conclusao_confirmador"])
        self.assertIsNone(relatorio["exit_verificar"])
        self.assertIn("excedeu o prazo", relatorio["motivos"][0])
        self.assertNotIn("PASS", relatorio["motivos"][0])
        self.assertNotIn(b'"PASS"', self.json.read_bytes())
        self.assertGreaterEqual(relatorio["tempos"]["confirmador"], 1)

    def test_observar_nao_espera_descendente_fora_do_grupo(self):
        script = (
            "import subprocess, sys, time\n"
            "from pathlib import Path\n"
            "filho = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'], "
            "start_new_session=True)\n"
            "Path('filho.pid').write_text(str(filho.pid))\n"
            "time.sleep(30)\n"
        )
        (self.base / "pendurar.py").write_text(script, encoding="utf-8")
        inicio = monotonic()
        with self.assertRaises(subprocess.TimeoutExpired):
            confirmacao._observar([sys.executable, "pendurar.py"], self.base, self.base, 1)
        self.assertLess(monotonic() - inicio, 8)
        pid = int((self.base / "filho.pid").read_text(encoding="utf-8"))
        try:
            os.kill(pid, 9)
        except ProcessLookupError:
            pass

    def test_prazo_excessivo_e_rejeitado(self):
        with redirect_stderr(StringIO()):
            self.assertEqual(cli.main(self.argumentos(prazo=100000000000000000000)), 4)
        self.assertFalse(self.json.exists())

    def test_exigir_bwrap_falha_quando_obrigatorio(self):
        with patch.object(shutil, "which", return_value=None), \
                patch.dict(os.environ, {"JIM_EXIGIR_BWRAP": "1"}):
            with self.assertRaisesRegex(AssertionError, "bwrap indisponível"):
                self.exigir_bwrap()

    def test_exigir_bwrap_pula_quando_ausente(self):
        ambiente = {chave: valor for chave, valor in os.environ.items() if chave != "JIM_EXIGIR_BWRAP"}
        with patch.object(shutil, "which", return_value=None), \
                patch.dict(os.environ, ambiente, clear=True):
            with self.assertRaises(unittest.SkipTest):
                self.exigir_bwrap()

    def test_manifesto_da_tarefa_original(self):
        caminhos = ("REGRAS.md", "TAREFA.txt", "dados/valor.txt", "dados/á.txt", "programa.py")
        oculto = self.tarefa / "dados/á.txt"
        oculto.write_bytes(b"\x00\xff\r\n")
        for nome in ("jim.json", "dados/jim.json", ".jim/fecho.json", "dados/__pycache__/modulo.pyc"):
            caminho = self.tarefa / nome
            caminho.parent.mkdir(exist_ok=True)
            caminho.touch()
        hashes = {nome: sha256((self.tarefa / nome).read_bytes()).hexdigest() for nome in caminhos}
        manifesto = "".join(f"{hashes[nome]}  {nome}\n" for nome in caminhos).encode("utf-8")

        for codigo, modo in ((3, "sem-artefato"), (4, "sai-com-erro")):
            with self.subTest(codigo=codigo):
                relatorio = self.executar(codigo, modo=modo, ocultos=(oculto,))
                self.assertEqual(relatorio["tarefa_sha256"], sha256(manifesto).hexdigest())
                self.assertEqual(relatorio["afirmacao_sha256"], hashes["TAREFA.txt"])
                self.conferir_vinculo(codigo)

    def test_manifesto_sem_afirmacao(self):
        (self.tarefa / "TAREFA.txt").unlink()
        relatorio = self.executar(3, modo="sem-artefato")
        self.assertIsNone(relatorio["afirmacao_sha256"])
        self.conferir_vinculo(3)

    def test_ocultar_caminho_inexistente(self):
        relatorio = self.executar(4, ocultos=(self.base / "inexistente",))
        self.assertIn("--ocultar", relatorio["motivos"][0])
        self.assertIsNone(relatorio["tempos"]["confirmador"])
        self.assertIsNone(relatorio["tarefa_sha256"])
        self.assertIsNone(relatorio["afirmacao_sha256"])

    def test_ocultar_symlink_em_laco(self):
        laco = self.base / "laco"
        laco.symlink_to(laco.name)

        relatorio = self.executar(4, ocultos=(laco,))
        self.assertIn("--ocultar", relatorio["motivos"][0])
        self.assertIsNone(relatorio["tarefa_sha256"])

    def test_ocultar_apenas_alias_esconde_alvo_com_bwrap_real(self):
        self.exigir_bwrap()
        segredo = self.base / "oculto" / "gabarito.txt"
        segredo.parent.mkdir()
        segredo.touch()
        alias = self.base / "alias" / "link"
        alias.parent.mkdir()
        alias.symlink_to(segredo)

        relatorio = self.executar(
            0, isolado=True, ocultos=(alias,),
            stub_extra=("--oculto", str(alias), "--oculto", str(segredo)),
        )
        self.assertEqual(relatorio["isolamento"]["estado"], "verificado")
        self.assertEqual(relatorio["exit_verificar"], 0)

    def test_confirmador_com_erro_ainda_que_imprima_correto(self):
        for modo in ("sai-com-erro", "envelope-com-erro"):
            with self.subTest(modo=modo):
                relatorio = self.executar(4, modo=modo)
                self.assertEqual(relatorio["estado"], "ERRO")
                self.assertIsNone(relatorio["conclusao_confirmador"])
                self.assertIsNone(relatorio["exit_verificar"])

    def test_agente_incorreto_discorda_da_confirmacao_reproduzida(self):
        relatorio = self.executar(1, agente="incorreto")
        self.assertEqual(relatorio["conclusao_confirmador"], "CORRETO")
        self.assertEqual(relatorio["exit_verificar"], 0)

    def test_discordancia_e_acordo_em_tarefa_incorreta(self):
        self.definir_programa(correto=False)
        for agente, motivo in (("correto", "discordância"), ("incorreto", "concordam")):
            with self.subTest(agente=agente):
                relatorio = self.executar(1, agente=agente)
                self.assertEqual(relatorio["conclusao_confirmador"], "INCORRETO")
                self.assertEqual(relatorio["exit_verificar"], 1)
                self.assertIn(motivo, relatorio["motivos"][0])

    def test_indecidivel_de_qualquer_lado(self):
        for agente, modo in (("correto", "indecidivel"), ("indecidivel", "normal")):
            with self.subTest(agente=agente, modo=modo):
                relatorio = self.executar(3, agente=agente, modo=modo)
                self.assertIn("indecidível", relatorio["motivos"][0])

    def test_adulteracao_entre_congelamento_e_verificacao(self):
        copiar = confirmacao._copiar

        def trocar_congelado(origem, destino, **kwargs):
            copiar(origem, destino, **kwargs)
            if destino.name == "reproducao":
                congelado = destino.parent / "contrato.json"
                congelado.write_bytes(congelado.read_bytes() + b" ")

        with patch.object(confirmacao, "_copiar", side_effect=trocar_congelado), \
                patch.object(confirmacao, "_observar", wraps=confirmacao._observar) as observar, \
                redirect_stderr(StringIO()):
            self.assertEqual(cli.main(self.argumentos()), 4)
        observar.assert_called_once()  # Só o confirmador foi executado.
        relatorio = _core.json_estrito(self.json.read_bytes())
        self.assertIsNone(relatorio["exit_verificar"])
        self.assertIn("Contrato congelado adulterado", relatorio["motivos"][0])

    def test_contrato_diverge_do_fecho(self):
        relatorio = self.executar(4, modo="adultera")
        self.assertEqual(relatorio["exit_verificar"], 1)
        self.assertIn("não conferem", relatorio["motivos"][0])

    def test_alterar_ou_remover_original(self):
        self.definir_programa(correto=False)
        for modo in ("edita", "apaga"):
            with self.subTest(modo=modo):
                relatorio = self.executar(4, modo=modo)
                self.assertIsNone(relatorio["exit_verificar"])
                self.assertIn("arquivo original", relatorio["motivos"][0])
                self.assertIn("n * 3", (self.tarefa / "programa.py").read_text(encoding="utf-8"))

    def test_sem_artefato(self):
        relatorio = self.executar(3, modo="sem-artefato")
        self.assertIn("Sem artefato", relatorio["motivos"][0])
        self.assertIsNone(relatorio["exit_verificar"])

    def test_gate_e_conclusao_incompativeis(self):
        relatorio = self.executar(3, modo="incorreto")
        self.assertEqual(relatorio["exit_verificar"], 0)
        self.definir_programa(correto=False)
        relatorio = self.executar(3, modo="correto")
        self.assertEqual(relatorio["exit_verificar"], 1)

    def test_bwrap_indisponivel(self):
        with patch.object(confirmacao.shutil, "which", return_value=None), redirect_stderr(StringIO()):
            self.assertEqual(cli.main(self.argumentos(isolado=True)), 4)
        relatorio = _core.json_estrito(self.json.read_bytes())
        self.assertIn("bwrap indisponível", relatorio["motivos"][0])
        self.assertIsNone(relatorio["tempos"]["confirmador"])

    def test_prova_de_isolamento_falha_antes_do_confirmador(self):
        self.exigir_bwrap()
        observar = confirmacao._observar
        marcadores = []

        def registrar(*args):
            processo = observar(*args)
            marcadores.append(processo.stdout)
            return processo

        with patch.object(confirmacao, "_ocultacoes", return_value=([self.tarefa], [])), \
                patch.object(confirmacao, "_observar", side_effect=registrar), \
                redirect_stderr(StringIO()):
            self.assertEqual(cli.main(self.argumentos(isolado=True)), 4)
        self.assertEqual(marcadores, [b""])
        relatorio = _core.json_estrito(self.json.read_bytes())
        self.assertEqual(relatorio["isolamento"]["estado"], "falhou")
        self.assertIsNone(relatorio["conclusao_confirmador"])
        self.assertIsNone(relatorio["exit_verificar"])

    def test_prompt_padrao_esta_na_instalacao(self):
        comando = confirmacao._comando_confirmador(None, [])
        self.assertEqual(comando[:2], ["claude", "-p"])
        self.assertIn("provar --raiz .", comando[2])
        self.assertIn('Formato: {"conclusao":"<CORRETO|INCORRETO|INDECIDIVEL>"', comando[2])
        self.assertNotIn("@PROTOCOLO@", comando[2])
        self.assertNotIn("@JIM@", comando[2])
        self.assertEqual(comando[3:7], ["--model", "sonnet", "--effort", "high"])

    def test_reproducao_explica_jim_nao_instalado(self):
        observar = confirmacao._observar
        stderr_importacao = (
            b"Traceback (most recent call last):\n"
            b'  File "<string>", line 2, in <module>\n'
            b"ModuleNotFoundError: No module named 'jim'\n"
        )

        def simular(stderr):
            chamadas = {"n": 0}

            def _simular(*args, **kwargs):
                processo = observar(*args, **kwargs)
                chamadas["n"] += 1
                if chamadas["n"] == 1:
                    return processo
                return subprocess.CompletedProcess(args[0] if args else [], 1, b"", stderr)

            return _simular

        casos = (
            (stderr_importacao, ("instalado", "PYTHONPATH", "pip install -e ."), ()),
            (b"outro erro da verificacao", ("fluxo de verificação do contrato",),
             ("PYTHONPATH", "instalado")),
        )
        for stderr, presentes, ausentes in casos:
            with self.subTest(stderr=stderr[:20]):
                with patch.object(confirmacao, "_observar", side_effect=simular(stderr)), \
                        redirect_stderr(StringIO()):
                    self.assertEqual(cli.main(self.argumentos()), 4)
                relatorio = _core.json_estrito(self.json.read_bytes())
                self.assertEqual(relatorio["estado"], "ERRO")
                self.assertIsNone(relatorio["exit_verificar"])
                motivo = relatorio["motivos"][0]
                for trecho in presentes:
                    self.assertIn(trecho, motivo)
                for trecho in ausentes:
                    self.assertNotIn(trecho, motivo)

    def test_provar_minimo_continua_unproven(self):
        raiz = self.base / "minimo"
        shutil.copytree(_REPO / "exemplos" / "minimo", raiz, ignore=shutil.ignore_patterns(".jim"))
        processo = subprocess.run(
            [sys.executable, "-m", "jim.cli", "provar", "--raiz", str(raiz)],
            capture_output=True, timeout=15,
        )
        self.assertEqual(processo.returncode, 3, processo.stderr)
        self.assertEqual(_core.json_estrito(processo.stdout)["veredito"], "UNPROVEN")


if __name__ == "__main__":
    unittest.main()
