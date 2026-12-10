import copy
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from jim import _core, cli

from tests.candidato import CONTRATO, preparar


def chamar(*args, raiz=None, relogio_fixo=False):
    if relogio_fixo:
        # A duração é informativa. Fixá-la estabiliza o hash do caso da vigia.
        inicio = [
            "-c",
            "import itertools, sys; from jim import executor, cli; "
            "executor.monotonic = itertools.count(step=1.0).__next__; sys.exit(cli.main())",
        ]
    else:
        inicio = ["-m", "jim.cli"]
    return subprocess.run(
        [sys.executable, "-B", *inicio, *args],
        cwd=raiz,
        env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"),
        capture_output=True,
        encoding="utf-8",
        timeout=15,
    )


def setUpModule():
    if _core.IMPLEMENTADO:
        from tests.diferencial import vigia

        vigia.instalar()


class CLITest(unittest.TestCase):
    def test_ajuda(self):
        for args, trechos in (
            ((), ("Registra evidências", "Executa os instrumentos", "Confere o fecho",
                  "Opera sobre a cadeia", "Mostra a versão")),
            (("provar",), ("Executa os instrumentos", "Diretório do candidato",
                           "Caminho do contrato", "Caminho do fecho", "Caminho da cadeia")),
            (("verificar",), ("Confere o fecho", "Diretório do candidato", "Caminho do contrato",
                              "Caminho do fecho", "SHA-256 esperado", "Reexecuta os instrumentos",
                              "--contrato-sha256")),
            (("cadeia",), ("Opera sobre a cadeia", "Confere a integridade")),
            (("cadeia", "verificar"), ("Confere a integridade", "Arquivo JSONL", "Número e hash")),
        ):
            with self.subTest(args=args):
                resultado = chamar(*args, "--help")
                self.assertEqual((resultado.returncode, resultado.stderr), (0, ""))
                texto = " ".join(resultado.stdout.split())
                self.assertIn("Mostra esta ajuda", texto)
                for trecho in trechos:
                    self.assertIn(trecho, texto)

    def test_versao(self):
        resultado = chamar("--version")
        self.assertEqual((resultado.returncode, resultado.stdout, resultado.stderr),
                         (0, "jim 0.1.0\n", ""))

    def test_uso(self):
        for args in ((), ("outro",), ("cadeia",), ("cadeia", "verificar", "arq", "--ancora", "x")):
            with self.subTest(args=args):
                resultado = chamar(*args)
                self.assertEqual(resultado.returncode, 4)
                self.assertEqual(resultado.stdout, "")
                self.assertTrue(resultado.stderr.startswith("J-CLI: "), resultado.stderr)

    def test_io(self):
        with TemporaryDirectory() as temporario:
            (Path(temporario) / "jim.json").touch()
            resultado = chamar("verificar", "--raiz", temporario)
        self.assertEqual((resultado.returncode, resultado.stdout), (4, ""))
        self.assertTrue(resultado.stderr.startswith("J-IO: "), resultado.stderr)

    def test_contrato_ausente(self):
        with TemporaryDirectory() as temporario:
            raiz = Path(temporario).resolve()
            for comando in ("provar", "verificar"):
                for nome in ("jim.json", "personalizado.json"):
                    with self.subTest(comando=comando, contrato=nome):
                        opcoes = () if nome == "jim.json" else ("--contrato", nome)
                        resultado = chamar(comando, *opcoes, raiz=raiz)
                        self.assertEqual((resultado.returncode, resultado.stdout), (4, ""))
                        self.assertEqual(resultado.stderr, (
                            f"J-CLI: contrato não encontrado: {str(raiz / nome)!r} "
                            "(crie um jim.json; exemplo pronto em exemplos/minimo/)\n"
                        ))

    def test_raiz_ausente(self):
        with TemporaryDirectory() as temporario:
            for comando in ("provar", "verificar"):
                with self.subTest(comando=comando):
                    raiz = Path(temporario) / "ausente"
                    resultado = chamar(comando, "--raiz", str(raiz))
                    self.assertEqual((resultado.returncode, resultado.stdout), (4, ""))
                    self.assertEqual(resultado.stderr,
                                     f"J-CLI: diretório de --raiz não encontrado: {str(raiz)!r}\n")

    def test_raiz_e_arquivo(self):
        with TemporaryDirectory() as temporario:
            diretorio = Path(temporario).resolve()
            arquivo = diretorio / "arquivo.txt"
            arquivo.touch()
            for comando in ("provar", "verificar"):
                with self.subTest(comando=comando):
                    resultado = chamar(comando, "--raiz", arquivo.name, raiz=diretorio)
                    self.assertEqual((resultado.returncode, resultado.stdout), (4, ""))
                    self.assertEqual(resultado.stderr,
                                     f"J-CLI: --raiz não é um diretório: {str(arquivo)!r}\n")

    def test_cadeia_ausente(self):
        with TemporaryDirectory() as temporario:
            cadeia = Path(temporario).resolve() / "ausente.jsonl"
            resultado = chamar("cadeia", "verificar", str(cadeia))
            self.assertEqual((resultado.returncode, resultado.stdout), (4, ""))
            self.assertEqual(resultado.stderr, f"J-CLI: cadeia não encontrada: {str(cadeia)!r}\n")

    def test_excecoes_do_nucleo(self):
        for excecao in (_core.EntradaInvalida("R-5.16: teste"), _core.NaoImplementado("J-0: teste")):
            with self.subTest(excecao=type(excecao).__name__):
                with patch.object(cli.fluxo, "provar", side_effect=excecao), \
                        patch.object(sys, "stdout") as stdout, patch.object(sys, "stderr") as stderr:
                    self.assertEqual(cli.main(["provar"]), 4)
                self.assertEqual(stdout.mock_calls, [])
                self.assertEqual(stderr.write.call_args_list[0].args, (str(excecao),))

    def test_a7_rejeita_pass_inesperado_do_nucleo(self):
        resultado_invalido = {"veredito": "PASS", "motivo": None, "reproducao": None}
        for args in (["provar"], ["verificar"], ["verificar", "--reproduzir"]):
            with self.subTest(args=args):
                retorno = resultado_invalido if args[0] == "provar" else (resultado_invalido, None)
                with patch.object(cli.fluxo, args[0], return_value=retorno), \
                        patch.object(sys, "stdout") as stdout, patch.object(sys, "stderr") as stderr:
                    self.assertEqual(cli.main(args), 4)
                self.assertEqual(stdout.mock_calls, [])
                self.assertTrue(stderr.write.call_args_list[0].args[0].startswith("J-0: "))


@unittest.skipUnless(_core.IMPLEMENTADO, "A7/A8 ponta a ponta dependem de jim._core")
class CLIPontaAPontaTest(unittest.TestCase):
    def setUp(self):
        temporario = TemporaryDirectory()
        self.addCleanup(temporario.cleanup)
        self.raiz = Path(temporario.name)

    def rodar(self, *args, codigo):
        processo = chamar(*args, raiz=self.raiz, relogio_fixo=True)
        saida = json.loads(processo.stdout) if processo.stdout else {}
        if saida.get("veredito") == "PASS" or (processo.returncode == 0 and args[0] in ("provar", "verificar")):
            from tests.diferencial import vigia

            digest = sha256((self.raiz / ".jim" / "fecho.json").read_bytes()).hexdigest()
            self.assertEqual(saida["fecho_sha256"], digest)
            vigia.registrar_fecho(digest)
        self.assertEqual(processo.returncode, codigo, (processo.stdout, processo.stderr))
        self.assertEqual(len(processo.stdout.splitlines()), 1)
        return saida

    def opcoes_reproducao(self):
        contrato = sha256((self.raiz / "jim.json").read_bytes()).hexdigest()
        fecho = sha256((self.raiz / ".jim" / "fecho.json").read_bytes()).hexdigest()
        return "--reproduzir", "--contrato-sha256", contrato, "--ancora", fecho

    def test_a7_a8_candidato_real_e_adulteracoes(self):
        preparar(self.raiz)
        prova = self.rodar("provar", codigo=3)
        self.assertEqual(prova["veredito"], "UNPROVEN")
        self.assertEqual(self.rodar("verificar", codigo=3)["veredito"], "UNPROVEN")
        self.assertEqual(self.rodar("verificar", *self.opcoes_reproducao(), codigo=0)["veredito"], "PASS")
        cadeia = ".jim/cadeia.jsonl"
        self.rodar("cadeia", "verificar", cadeia, codigo=3)
        ancora = prova["ancora_cadeia"]
        ancora_cli = f"{ancora['n']}:{ancora['cabeca']}"
        self.rodar("cadeia", "verificar", cadeia, "--ancora", ancora_cli, codigo=0)
        self.rodar("cadeia", "verificar", cadeia, "--ancora", f"2:{ancora['cabeca']}", codigo=1)

        valor = self.raiz / "valor.txt"
        valor.write_bytes(b"3\n")
        self.rodar("verificar", *self.opcoes_reproducao(), codigo=1)
        valor.write_bytes(b"2\n")
        fecho = self.raiz / ".jim" / "fecho.json"
        dados = fecho.read_bytes()
        sem_selo_novo = dados.replace(b'"duracao_s":1.0', b'"duracao_s":2.0', 1)
        self.assertNotEqual(sem_selo_novo, dados)
        fecho.write_bytes(sem_selo_novo)
        saida = self.rodar("verificar", *self.opcoes_reproducao(), codigo=1)
        self.assertTrue(saida["motivo"].startswith("J-V4b: "), saida)

        corrompido = dados.replace(b'"veredito":"UNPROVEN"', b'"veredito":"XNPROVEN"', 1)
        self.assertNotEqual(corrompido, dados)
        fecho.write_bytes(corrompido)
        saida = self.rodar("verificar", *self.opcoes_reproducao(), codigo=2)
        self.assertEqual(saida["veredito"], "UNKNOWN")

    def test_issue_25_mutacao_desfeita_entre_criterios_falha_prova_e_reproducao(self):
        (self.raiz / "estado.txt").write_text("ruim\n", encoding="utf-8")
        (self.raiz / "sonda_muta.py").write_text(
            'import json\n'
            'from pathlib import Path\n'
            'p = Path("estado.txt")\n'
            'ok = p.read_text(encoding="utf-8").strip() == "ruim"\n'
            'if ok:\n'
            '    p.write_text("bom\\n", encoding="utf-8")\n'
            'print(json.dumps({"ok": ok}))\n',
            encoding="utf-8",
        )
        (self.raiz / "sonda_checa.py").write_text(
            'import json\n'
            'from pathlib import Path\n'
            'print(json.dumps({"estado": Path("estado.txt").read_text(encoding="utf-8").strip()}))\n',
            encoding="utf-8",
        )
        (self.raiz / "sonda_restaura.py").write_text(
            'import json\n'
            'from pathlib import Path\n'
            'p = Path("estado.txt")\n'
            'ok = p.read_text(encoding="utf-8").strip() == "bom"\n'
            'if ok:\n'
            '    p.write_text("ruim\\n", encoding="utf-8")\n'
            'print(json.dumps({"ok": ok}))\n',
            encoding="utf-8",
        )
        contrato = {
            "esquema": "jim-contrato/1",
            "versao": "1",
            "data_referencia": "2026-01-01",
            "arquivos": ["*.py", "*.txt"],
            "criterios": {
                "a_muta": {
                    "comando": ["sonda_muta.py"],
                    "aceitos": ["execucao"],
                    "severidade": "critica",
                    "reprova": "mutacao",
                    "esperado": {"ok": True},
                    "controles_negativos": [{"estado.txt": "outro\n"}],
                },
                "b_checa": {
                    "comando": ["sonda_checa.py"],
                    "aceitos": ["execucao"],
                    "severidade": "critica",
                    "reprova": "estado deve ser bom",
                    "esperado": {"estado": "bom"},
                    "controles_negativos": [{"estado.txt": "outro\n"}],
                },
                "c_restaura": {
                    "comando": ["sonda_restaura.py"],
                    "aceitos": ["execucao"],
                    "severidade": "critica",
                    "reprova": "restauracao",
                    "esperado": {"ok": True},
                    "controles_negativos": [{"estado.txt": "outro\n"}],
                },
            },
        }
        (self.raiz / "jim.json").write_bytes(
            (json.dumps(contrato, ensure_ascii=False) + "\n").encode("utf-8")
        )
        prova = self.rodar("provar", codigo=1)
        self.assertEqual(prova["veredito"], "FAIL")
        verificacao = self.rodar("verificar", *self.opcoes_reproducao(), codigo=1)
        self.assertEqual(verificacao["veredito"], "FAIL")

    def test_provar_cria_cadeia_implicitamente(self):
        preparar(self.raiz)
        cadeia = self.raiz / ".jim" / "cadeia.jsonl"
        self.assertFalse(cadeia.exists())
        prova = self.rodar("provar", codigo=3)
        self.assertTrue(cadeia.is_file())
        ancora = prova["ancora_cadeia"]
        self.rodar("cadeia", "verificar", ".jim/cadeia.jsonl",
                   "--ancora", f"{ancora['n']}:{ancora['cabeca']}", codigo=0)

    def test_cadeia_vazia_existente(self):
        cadeia = self.raiz / "vazia.jsonl"
        cadeia.touch()
        saida = self.rodar("cadeia", "verificar", str(cadeia), codigo=3)
        self.assertTrue(saida["integra"])

    def test_a8_relogio_quebra_reproducao(self):
        contrato = copy.deepcopy(CONTRATO)
        criterio = contrato["criterios"]["dobro"]
        del criterio["esperado"], criterio["controles_negativos"]
        criterio.update(severidade="alta", regra="todos_aprovados")
        sonda = (
            "import json, time\n"
            "print(json.dumps(dict(casos=1, aprovados=1, falhas=[], instante=str(time.time_ns()))))\n"
        )
        preparar(self.raiz, contrato, sonda)
        self.rodar("provar", codigo=3)
        resultado = self.rodar("verificar", *self.opcoes_reproducao(), codigo=1)
        self.assertTrue(resultado["motivo"].startswith("J-P4: "), resultado)

    def test_reproducao_recusa_diretorio_nao_listavel_no_glob(self):
        if os.geteuid() == 0:
            self.skipTest("root pode listar diretórios sem permissão de leitura")
        preparar(self.raiz, {**CONTRATO, "arquivos": ["**/*.py", "*.txt"]})
        self.rodar("provar", codigo=3)
        oculto = self.raiz / "oculto"
        oculto.mkdir()
        (oculto / "extra.py").touch()
        self.rodar("verificar", *self.opcoes_reproducao(), codigo=1)

        oculto.chmod(0o111)
        try:
            resultado = chamar("verificar", *self.opcoes_reproducao(), raiz=self.raiz)
        finally:
            oculto.chmod(0o700)
        self.assertEqual((resultado.returncode, resultado.stdout), (4, ""), resultado)
        self.assertTrue(resultado.stderr.startswith("J-C7: "), resultado.stderr)

    def test_arquivo_nome_invalido_no_glob_e_deriva(self):
        preparar(self.raiz)
        self.rodar("provar", codigo=3)
        try:
            (self.raiz / "a\\b.txt").write_bytes(b"extra\n")
        except OSError as erro:
            self.skipTest(f"sistema de arquivos não aceita barra invertida: {erro}")

        sem_repro = self.rodar("verificar", codigo=1)
        self.assertEqual(sem_repro["veredito"], "FAIL")

        com_repro = self.rodar("verificar", *self.opcoes_reproducao(), codigo=1)
        self.assertEqual(com_repro["veredito"], "FAIL")

        contrato = sha256((self.raiz / "jim.json").read_bytes()).hexdigest()
        ancora_errada = self.rodar(
            "verificar", "--reproduzir", "--contrato-sha256", contrato, "--ancora", "0" * 64, codigo=1
        )
        self.assertEqual(ancora_errada["veredito"], "FAIL")

    def test_criterio_que_muta_raiz_antes_de_controle_negativo(self):
        criterio_muta = {
            "comando": ["sonda_muta.py"],
            "aceitos": ["execucao"],
            "severidade": "alta",
            "reprova": "falha a_muta",
            "esperado": {"ok": True},
        }
        criterio_dobro = {
            "comando": ["sonda_dobro.py"],
            "aceitos": ["execucao"],
            "severidade": "critica",
            "reprova": "falha b_dobro",
            "esperado": {"dobro": 4},
            "depende_de": ["sonda_dobro.py", "valor.txt"],
            "controles_negativos": [{"valor.txt": "3\n"}],
        }
        for ordem in (("a_muta", "b_dobro"), ("a_dobro", "b_muta")):
            with self.subTest(ordem=ordem), TemporaryDirectory() as temporario:
                raiz = Path(temporario)
                (raiz / "valor.txt").write_text("2\n", encoding="utf-8")
                (raiz / "outro.txt").write_text("x\n", encoding="utf-8")
                (raiz / "sonda_muta.py").write_text(
                    'from pathlib import Path\n'
                    'Path("outro.txt").write_text("MUTADO\\n", encoding="utf-8")\n'
                    'print(\'{"ok": true}\')\n',
                    encoding="utf-8",
                )
                (raiz / "sonda_dobro.py").write_text(
                    'import json\nfrom pathlib import Path\n'
                    'print(json.dumps({"dobro": int(Path("valor.txt").read_text(encoding="utf-8").strip()) * 2}))\n',
                    encoding="utf-8",
                )
                criterios = (
                    {"a_muta": criterio_muta, "b_dobro": criterio_dobro}
                    if ordem[0] == "a_muta"
                    else {"a_dobro": criterio_dobro, "b_muta": criterio_muta}
                )
                contrato = {
                    "esquema": "jim-contrato/1",
                    "versao": "1",
                    "data_referencia": "2026-01-01",
                    "arquivos": ["*.py", "*.txt"],
                    "criterios": criterios,
                }
                (raiz / "jim.json").write_text(json.dumps(contrato), encoding="utf-8")
                processo = chamar("provar", raiz=raiz)
                self.assertEqual(processo.returncode, 1, (processo.stdout, processo.stderr))
                self.assertTrue((raiz / ".jim" / "fecho.json").is_file())
                saida = json.loads(processo.stdout)
                self.assertEqual(saida["veredito"], "FAIL")

    def test_stderr_fechado_nao_polui_stdout(self):
        def chamar_sem_stderr(*args):
            return subprocess.run(
                [sys.executable, "-B", "-m", "jim.cli", *args],
                cwd=self.raiz,
                env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"),
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                preexec_fn=lambda: os.close(2),
                encoding="utf-8",
                timeout=15,
            )

        preparar(self.raiz)
        self.rodar("provar", codigo=3)

        unproven = chamar_sem_stderr("verificar")
        self.assertEqual(unproven.returncode, 3, unproven.stdout)
        linhas_unproven = unproven.stdout.splitlines()
        self.assertEqual(len(linhas_unproven), 1, unproven.stdout)
        self.assertEqual(json.loads(linhas_unproven[0])["veredito"], "UNPROVEN")

        aprovado = chamar_sem_stderr("verificar", *self.opcoes_reproducao())
        self.assertEqual(aprovado.returncode, 0, aprovado.stdout)
        linhas_pass = aprovado.stdout.splitlines()
        self.assertEqual(len(linhas_pass), 1, aprovado.stdout)
        saida_pass = json.loads(linhas_pass[0])
        self.assertEqual(saida_pass["veredito"], "PASS")
        from tests.diferencial import vigia

        vigia.registrar_fecho(saida_pass["fecho_sha256"])

        erro = chamar_sem_stderr("verificar", "--raiz", str(self.raiz / "inexistente"))
        self.assertEqual(erro.returncode, 4, erro.stdout)
        self.assertEqual(erro.stdout, "")

    def test_verificar_ancora_malformada_sempre_retorna_exit_4(self):
        preparar(self.raiz)
        self.rodar("provar", codigo=3)
        for opcoes in (
            ("--ancora", "INVALID", "--contrato-sha256", "0" * 64),
            ("--ancora", "INVALID", "--reproduzir"),
        ):
            with self.subTest(opcoes=opcoes):
                resultado = chamar("verificar", *opcoes, raiz=self.raiz)
                self.assertEqual((resultado.returncode, resultado.stdout), (4, ""), resultado)
                self.assertTrue(resultado.stderr.startswith("J-CLI: "), resultado.stderr)


class ControleNegativoCLITest(unittest.TestCase):
    MENSAGEM_NUCLEO = "R-3.4: controles negativos exigem alterações de artefatos do critério: dobro"

    def provar(self, controles):
        with TemporaryDirectory() as temporario:
            raiz = Path(temporario)
            contrato = copy.deepcopy(CONTRATO)
            contrato["criterios"]["dobro"].update(
                depende_de=["sonda.py", "valor.txt"],
                controles_negativos=controles,
            )
            preparar(raiz, contrato)
            (raiz / "outro.txt").write_text("entrada fora do critério\n", encoding="utf-8")
            return chamar("provar", raiz=raiz)

    def conferir_erro(self, processo):
        self.assertEqual((processo.returncode, processo.stdout), (4, ""), processo)
        primeira, *detalhes = processo.stderr.splitlines()
        self.assertEqual(primeira, self.MENSAGEM_NUCLEO)
        return detalhes

    def test_r34_preserva_exit_e_mensagem_do_nucleo(self):
        for controles in ([{"sonda.py": ""}], [{"outro.txt": "3"}], [{"valor.txt": 3}], [{}], []):
            with self.subTest(controles=controles):
                self.conferir_erro(self.provar(controles))

    def test_r34_detalha_cada_chave_invalida(self):
        controles = [{"sonda.py": "", "outro.txt": "3", "valor.txt": 3}]
        detalhes = self.conferir_erro(self.provar(controles))
        encontradas = set()
        for chave, motivo in (
            ("sonda.py", r"(?=.*(?:instrumento|código))(?=.*(?:não pod|proibid|vedad))(?=.*alter)"),
            ("outro.txt", r"(?=.*depende_de)(?=.*(?:fora|ausente|não))"),
            ("valor.txt", r"(?=.*(?:texto|string))(?=.*(?:nulo|null))"),
        ):
            with self.subTest(chave=chave):
                linhas = [linha for linha in detalhes if chave in linha and re.search(motivo, linha, re.I)]
                self.assertTrue(linhas, f"Motivo ausente para {chave}: {detalhes}")
                self.assertNotIn(linhas[0], encontradas, "Cada chave precisa de uma linha própria")
                encontradas.add(linhas[0])
        self.assertRegex("\n".join(detalhes), r"(?im)\b(?:use|liste|inclua|escolha|informe|declare)\b[^\n]*depende_de")

    def test_r34_distingue_controle_e_lista_vazios(self):
        for controles, motivo in (
            ([{}], r"controle\b.*vazio|controle\b.*(?:sem|ao menos uma)\s+alteraç"),
            ([], r"lista\b.*vazia|lista\b.*ao menos um\s+controle"),
        ):
            with self.subTest(controles=controles):
                detalhes = self.conferir_erro(self.provar(controles))
                self.assertRegex("\n".join(detalhes), "(?im)" + motivo)
                self.assertRegex("\n".join(detalhes), r"(?i)\b(?:use|adicione|inclua|informe|declare|forneça)\b")

    def test_controle_valido_sem_diagnostico_r34(self):
        processo = self.provar([{"valor.txt": "3\n"}])
        self.assertEqual(processo.returncode, 3, processo)
        self.assertNotIn("R-3.4", processo.stderr)
        self.assertNotRegex(processo.stderr, r"(?im)^.*\b(?:chave inválida|lista vazia|controle vazio)\b")
