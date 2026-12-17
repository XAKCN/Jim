"""Especificação executável da reprodução independente do T31."""

from contextlib import redirect_stderr, redirect_stdout
from hashlib import sha256
import io
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from textwrap import dedent
import unittest
from unittest.mock import patch

from jim import _core, cli, executor

from tests.candidato import preparar
from tests.diferencial import vigia
from tests.test_cli import chamar


PASTAS = ("TMPDIR", "HOME", "XDG_CACHE_HOME", "XDG_CONFIG_HOME")
CAPTURA = '''\
import json
from moldura import anotar

print(json.dumps({"trilhas": [anotar("L"), anotar("R")]}))
'''
MOLDURA = '''\
def anotar(letra, trilha=None):
    if trilha is None:
        trilha = []
    trilha.append(letra)
    return trilha.copy()
'''
DEFEITO = '''\
def anotar(letra, trilha=[]):
    trilha.append(letra)
    return trilha.copy()
'''


def digest(caminho):
    return sha256(caminho.read_bytes()).hexdigest()


class ReproducaoIndependenteTest(unittest.TestCase):
    def setUp(self):
        temporario = TemporaryDirectory()
        self.addCleanup(temporario.cleanup)
        self.base = Path(temporario.name).resolve()
        self.raiz = self.base / "candidato"
        self.raiz.mkdir()
        self.contrato = self.raiz / "jim.json"
        self.confiavel = self.base / "contrato-do-verificador.json"
        self.fecho = self.raiz / ".jim" / "fecho.json"
        self.sonda = self.raiz / "captura.py"
        self.modulo = self.raiz / "moldura.py"
        self.rastro = self.base / "rastro"
        self.modulo.write_text(MOLDURA, encoding="utf-8")
        self.sonda.write_text(CAPTURA, encoding="utf-8")
        self.ambiente = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
        for nome in PASTAS:
            pasta = self.base / nome.lower()
            pasta.mkdir()
            self.ambiente[nome] = str(pasta)
        self.definir_contrato({"trilhas": [["L"], ["R"]]})

    def definir_contrato(self, esperado, com_controle=False):
        contrato = {
            "esquema": "jim-contrato/1",
            "versao": "trilhas-t31",
            "data_referencia": "2026-04-17",
            "arquivos": ["captura.py", "moldura.py"],
            "criterios": {"trilhas": {
                "comando": ["captura.py"], "aceitos": ["execucao"], "severidade": "alta",
                "reprova": "trilhas-divergentes", "esperado": esperado, "timeout_s": 10,
            }},
        }
        if com_controle:
            (self.raiz / "modo.txt").write_text("normal", encoding="utf-8")
            contrato["arquivos"].append("modo.txt")
            contrato["criterios"]["trilhas"]["controles_negativos"] = [{"modo.txt": "controle"}]
        # Espaços externos permitem distinguir o hash dos bytes do hash do JSON canônico.
        dados = b" " + _core.json_canonico(contrato) + b"\n"
        for caminho in (self.contrato, self.confiavel):
            caminho.write_bytes(dados)

    def rodar(self, *args):
        return subprocess.run(
            [sys.executable, "-m", "jim.cli", *args], cwd=self.base, env=self.ambiente,
            capture_output=True, timeout=30,
        )

    def codigo(self, processo, esperado, motivo=None):
        stderr = processo.stderr.decode("utf-8")
        self.assertEqual(processo.returncode, esperado, (processo.stdout, stderr))
        if motivo is not None:
            self.assertTrue(stderr.startswith(motivo + ": "), stderr)

    def provar(self, codigo=3):
        processo = self.rodar("provar", "--raiz", str(self.raiz))
        self.codigo(processo, codigo)
        return _core.json_estrito(processo.stdout)

    def provar_candidato_coberto(self):
        # Chamadas diretas ao núcleo passam pela vigia na suíte completa.
        self.sonda.unlink()
        self.modulo.unlink()
        preparar(self.raiz)
        self.confiavel.write_bytes(self.contrato.read_bytes())
        processo = chamar("provar", "--raiz", str(self.raiz), relogio_fixo=True)
        self.assertEqual(processo.returncode, 3, (processo.stdout, processo.stderr))

    def argumentos_verificar(self, *, contrato=None, hash_contrato=True, ancora=True, reproduzir=True):
        contrato = contrato or self.confiavel
        args = ["verificar", "--raiz", str(self.raiz), "--contrato", str(contrato)]
        if reproduzir:
            args.append("--reproduzir")
        if hash_contrato is not None:
            args.extend(("--contrato-sha256", digest(contrato) if hash_contrato is True else hash_contrato))
        if ancora is not None:
            args.extend(("--ancora", digest(self.fecho) if ancora is True else ancora))
        return args

    def verificar(self, **opcoes):
        return self.rodar(*self.argumentos_verificar(**opcoes))

    def registrar_execucao(self):
        self.sonda.write_text(CAPTURA + f"\nfrom pathlib import Path\nPath({str(self.rastro)!r}).touch()\n",
                              encoding="utf-8")
        self.provar()
        self.rastro.unlink()

    def ler_rastro(self):
        return [_core.json_estrito(linha) for linha in self.rastro.read_bytes().splitlines()]

    def test_b5_1_sigchld_ignorado_preserva_exit_code_da_sonda(self):
        self.sonda.write_text(CAPTURA + "\nraise SystemExit(7)\n", encoding="utf-8")
        prova = chamar("provar", "--raiz", str(self.raiz), ignorar_sigchld=True)
        with self.subTest(etapa="provar"):
            self.assertEqual(prova.returncode, 1, prova.stderr)
            self.assertEqual(_core.json_estrito(prova.stdout.encode())["veredito"], "FAIL")
        with self.subTest(etapa="fecho"):
            fecho = _core.json_estrito(self.fecho.read_bytes())
            self.assertEqual(fecho["execucoes"][0]["exit_code"], 7)
        with self.subTest(etapa="verificar"):
            verificacao = chamar(*self.argumentos_verificar(), ignorar_sigchld=True)
            self.assertEqual(verificacao.returncode, 1, verificacao.stderr)

    def test_contrato_reproduzido(self):
        self.provar_candidato_coberto()
        processo = self.verificar()
        self.codigo(processo, 0)
        linhas = processo.stderr.decode("utf-8").splitlines()
        self.assertEqual(len(linhas), 1, linhas)
        stderr = linhas[0]
        self.assertRegex(stderr, r"\bPASS\b.*contrato reproduzido")
        self.assertIn(digest(self.confiavel), stderr)
        self.assertIn("2 reproduções idênticas em cópias e ambientes separados", stderr)
        self.assertIn("O isolamento do sistema de arquivos não é garantido além das pastas descartáveis", stderr)
        self.assertIn("Caminhos absolutos fora delas continuam compartilhados", stderr)
        self.assertIn("instrumentos revisados por quem verifica", stderr)
        self.assertRegex(stderr, r"não atesta.*(?:verdade|veracidade)")
        self.assertIn("afirmação em linguagem natural", stderr)

        dados = self.fecho.read_bytes()
        fecho = _core.json_estrito(dados)
        campos_derivados = {"saida", "stdout_sha256", "stderr_sha256"}
        observadas = []
        for execucao in fecho["execucoes"]:
            observada = {campo: valor for campo, valor in execucao.items() if campo not in campos_derivados}
            observada["controles_negativos"] = [
                {campo: valor for campo, valor in controle.items() if campo not in campos_derivados}
                for controle in execucao["controles_negativos"]
            ]
            observadas.append(observada)
        referencia = _core.verificar_fecho(dados, self.confiavel.read_bytes(), fecho["arquivos"], {
            "inventario_antes": fecho["arquivos"], "inventario_depois": fecho["arquivos_depois"],
            "execucoes": observadas,
        }, digest(self.fecho))
        self.assertEqual(processo.stdout, _core.json_canonico(referencia) + b"\n")
        vigia.registrar_fecho(referencia["fecho_sha256"])

    def test_sem_hash(self):
        self.registrar_execucao()
        self.codigo(self.verificar(hash_contrato=None), 3, "J-N1")
        self.assertFalse(self.rastro.exists())

    def test_sem_ancora(self):
        self.registrar_execucao()
        self.codigo(self.verificar(ancora=None), 3, "J-N1")
        self.assertFalse(self.rastro.exists())

    def test_sem_hash_imprime_json_unproven(self):
        self.registrar_execucao()
        for opcoes in ({"hash_contrato": None}, {"ancora": None}):
            with self.subTest(**opcoes):
                processo = self.verificar(**opcoes)
                self.codigo(processo, 3, "J-N1")
                verificacao = _core.json_estrito(processo.stdout)
                self.assertEqual(verificacao["veredito"], "UNPROVEN")
                self.assertIsNone(verificacao["reproducao"])
                self.assertEqual(processo.stdout, _core.json_canonico(verificacao) + b"\n")
                sem_reproduzir = self.verificar(reproduzir=False, **opcoes)
                self.assertEqual(processo.stdout, sem_reproduzir.stdout)
                self.assertFalse(self.rastro.exists())

    def test_sem_hash_fecho_falha_integridade(self):
        self.registrar_execucao()
        self.modulo.write_text(DEFEITO, encoding="utf-8")
        for opcoes in ({"hash_contrato": None}, {"ancora": None}, {"hash_contrato": None, "ancora": None}):
            with self.subTest(**opcoes):
                processo = self.verificar(**opcoes)
                sem_reproduzir = self.verificar(reproduzir=False, **opcoes)
                self.codigo(processo, 1, "R-2.21")
                self.assertEqual(processo.stdout, sem_reproduzir.stdout)
                verificacao = _core.json_estrito(processo.stdout)
                self.assertEqual(verificacao["veredito"], "FAIL")
                self.assertNotIn("J-N1", processo.stderr.decode("utf-8"))
                self.assertFalse(self.rastro.exists())

    def test_hash_errado(self):
        self.registrar_execucao()
        canonico = _core.json_canonico(_core.json_estrito(self.confiavel.read_bytes())) + b"\n"
        for fornecido in ("0" * 64, sha256(canonico).hexdigest()):
            with self.subTest(hash_contrato=fornecido):
                self.codigo(self.verificar(hash_contrato=fornecido), 3, "J-N2")
                self.assertFalse(self.rastro.exists())

    def test_hash_malformado(self):
        self.registrar_execucao()
        for invalido in ("a" * 63, "a" * 65, "A" * 64, "g" * 64, "a" * 64 + "\n"):
            with self.subTest(hash_contrato=invalido):
                processo = self.verificar(hash_contrato=invalido)
                self.codigo(processo, 4)
                stderr = processo.stderr.decode("utf-8")
                self.assertIn("--contrato-sha256", stderr)
                self.assertNotRegex(stderr, r"unrecognized arguments|argumentos? desconhecidos?")
                self.assertFalse(self.rastro.exists())

    def test_hash_confere_sem_reproducao(self):
        self.registrar_execucao()
        self.codigo(self.verificar(reproduzir=False), 3, "J-P1")
        self.assertFalse(self.rastro.exists())

    def test_contrato_do_defeito_com_hash_de_outro(self):
        self.modulo.write_text(DEFEITO, encoding="utf-8")
        confiavel = self.confiavel.read_bytes()
        self.definir_contrato({"trilhas": [["L"], ["L", "R"]]})
        self.confiavel.write_bytes(confiavel)
        self.registrar_execucao()
        processo = self.verificar(contrato=self.contrato, hash_contrato=digest(self.confiavel))
        self.codigo(processo, 3, "J-N2")
        self.assertFalse(self.rastro.exists())

    def test_contrato_confiavel_reprova_defeito(self):
        self.modulo.write_text(DEFEITO, encoding="utf-8")
        self.assertEqual(self.provar(codigo=1)["veredito"], "FAIL")
        processo = self.verificar(hash_contrato=None, reproduzir=False)
        self.codigo(processo, 1)
        self.assertEqual(_core.json_estrito(processo.stdout)["veredito"], "FAIL")

    def test_gate_reprovado_com_opcoes_de_reproducao(self):
        self.modulo.write_text(DEFEITO, encoding="utf-8")
        self.provar(codigo=1)
        preliminar = self.verificar(hash_contrato=None, reproduzir=False)
        processo = self.verificar()
        self.codigo(processo, 1)
        self.assertEqual(processo.stdout, preliminar.stdout)

    def test_rastro_absoluto_compartilhado(self):
        self.sonda.write_text(dedent('''\
            import json
            from pathlib import Path
            import sys

            rastro = Path(sys.argv[1])
            havia = rastro.exists()
            with rastro.open("a", encoding="utf-8") as arquivo:
                print(json.dumps(havia), file=arquivo)
            print("marcador prévio:", havia)
            print(json.dumps({"trilhas": [["L"], ["R"]]}))
            '''), encoding="utf-8")
        contrato = _core.json_estrito(self.contrato.read_bytes())
        contrato["criterios"]["trilhas"]["comando"].append(str(self.rastro))
        for caminho in (self.contrato, self.confiavel):
            caminho.write_bytes(_core.json_canonico(contrato))
        self.provar()
        self.assertEqual(self.ler_rastro(), [False])
        self.rastro.unlink()
        processo = self.verificar()
        self.codigo(processo, 3, "J-N3")
        self.assertEqual(self.ler_rastro(), [False, True])
        self.assertEqual(_core.json_estrito(processo.stdout)["veredito"], "UNPROVEN")

    def verificar_cache_descartavel(self, relativo, *, variavel=None, com_controle=False):
        self.definir_contrato({"controle": False}, com_controle=com_controle)
        self.sonda.write_text(dedent(f'''\
            import json
            import os
            from pathlib import Path

            controle = {com_controle!r} and Path("modo.txt").read_text() == "controle"
            rastro = Path({str(self.rastro)!r})
            if rastro.exists() and (not {com_controle!r} or controle):
                variavel = {variavel!r}
                raiz = Path(os.environ[variavel]) if variavel else Path.cwd()
                cache = raiz / {relativo!r} / "cache-t31.txt"
                if cache.exists():
                    token = cache.read_text(encoding="utf-8")
                else:
                    token = str(len(rastro.read_bytes().splitlines()))
                    cache.write_text(token, encoding="utf-8")
                with rastro.open("a", encoding="utf-8") as arquivo:
                    print(token, file=arquivo)
                print("cache:", token)
            print(json.dumps({{"controle": controle}}))
            '''), encoding="utf-8")
        self.provar()
        # Ativa o cache após provar e distingue as duas execuções com cache novo.
        self.rastro.touch()
        self.codigo(self.verificar(), 3, "J-N3")
        self.assertEqual(self.ler_rastro(), [0, 1])

    def test_cache_dois_niveis_acima_da_copia(self):
        self.verificar_cache_descartavel("../..")

    def test_cache_dois_niveis_acima_de_tmpdir(self):
        self.verificar_cache_descartavel("../..", variavel="TMPDIR")

    def test_glob_recursivo_nao_inclui_a_propria_reproducao(self):
        self.ambiente["TMPDIR"] = str(self.raiz)
        contrato = _core.json_estrito(self.contrato.read_bytes())
        contrato["arquivos"] = ["**/*.py"]
        for caminho in (self.contrato, self.confiavel):
            caminho.write_bytes(_core.json_canonico(contrato))
        # Só o caminho no log muda entre as reproduções. A árvore continua a mesma.
        self.sonda.write_text("import os\nprint(os.getcwd())\n" + CAPTURA, encoding="utf-8")
        self.provar()
        self.codigo(self.verificar(), 3, "J-N3")
        (self.raiz / "extra.py").touch()
        self.codigo(self.verificar(), 1, "R-3.13")

    def test_cache_dois_niveis_acima_de_home(self):
        self.verificar_cache_descartavel("../..", variavel="HOME")

    def test_cache_no_pai_do_controle_negativo(self):
        self.verificar_cache_descartavel("..", com_controle=True)

    def test_cache_de_controle_ou_criterio_nao_alimenta_a_medicao(self):
        self.sonda.write_text(dedent(f'''\
            import json, os, sys
            from pathlib import Path

            marcas = [Path(os.environ[nome]) / "cache-jim" for nome in {PASTAS!r}]
            controle = Path("modo.txt").read_text() == "controle"
            if controle or "preparar" in sys.argv:
                for marca in marcas:
                    marca.touch()
                estado = "outro"
            elif Path({str(self.rastro)!r}).exists() and not any(m.exists() for m in marcas):
                estado = "ruim"
            else:
                estado = "bom"
            print(json.dumps({{"estado": estado}}))
            '''), encoding="utf-8")
        for origem in ("controle", "criterio"):
            with self.subTest(origem=origem):
                self.definir_contrato({"estado": "bom"}, com_controle=True)
                if origem == "criterio":
                    contrato = _core.json_estrito(self.contrato.read_bytes())
                    medir = contrato["criterios"]["trilhas"]
                    del medir["controles_negativos"]
                    contrato["criterios"]["a_prepara"] = dict(
                        medir, comando=["captura.py", "preparar"], esperado={"estado": "outro"})
                    for caminho in (self.contrato, self.confiavel):
                        caminho.write_bytes(_core.json_canonico(contrato))
                self.rastro.unlink(missing_ok=True)
                self.provar()
                self.rastro.touch()
                # Uma medição sem cache agora contradiz o fecho anterior.
                self.codigo(self.verificar(), 1, "J-P4")
                self.provar(codigo=1)
                self.assertFalse(any((Path(self.ambiente[p]) / "cache-jim").exists() for p in PASTAS))

    def test_cache_no_diretorio_pai_nao_atravessa_reproducoes(self):
        self.sonda.write_text(dedent(f'''\
            import json
            from pathlib import Path
            from secrets import token_hex

            cache = Path("../cache-t31.txt")
            havia = cache.exists()
            if havia:
                token = cache.read_text(encoding="utf-8")
            else:
                token = token_hex(32)
                cache.write_text(token, encoding="utf-8")
            rastro = Path({str(self.rastro)!r})
            observacao = {{"havia": havia, "token": token, "pai": str(Path.cwd().parent)}}
            if rastro.exists():
                primeira = json.loads(rastro.read_text(encoding="utf-8").splitlines()[0])
                observacao["pai_anterior_existe"] = Path(primeira["pai"]).exists()
            with rastro.open("a", encoding="utf-8") as arquivo:
                print(json.dumps(observacao), file=arquivo)
            print(token)
            print(json.dumps({{"trilhas": [["L"], ["R"]]}}))
            '''), encoding="utf-8")
        self.provar()
        original, = self.ler_rastro()
        self.assertFalse(Path(original["pai"]).exists())
        self.rastro.unlink()

        self.codigo(self.verificar(), 3, "J-N3")
        primeira, segunda = self.ler_rastro()
        self.assertFalse(primeira["havia"])
        self.assertFalse(segunda["havia"], "a segunda reprodução encontrou o cache da primeira")
        self.assertFalse(segunda["pai_anterior_existe"])
        self.assertNotEqual(primeira["token"], segunda["token"])

    def test_b5_3_verificar_nao_herda_variavel_de_ambiente(self):
        self.definir_contrato({"variavel": None})
        self.sonda.write_text(dedent('''\
            import json
            import os

            print(json.dumps({"variavel": os.getenv("JIM_TESTE_VAR")}))
            '''), encoding="utf-8")
        self.ambiente.pop("JIM_TESTE_VAR", None)
        self.provar()

        self.ambiente["JIM_TESTE_VAR"] = "valor"
        self.codigo(self.verificar(), 0)

    def test_b6_2_provar_e_verificar_preservam_path_e_locale(self):
        binarios = self.base / "bin"
        binarios.mkdir()
        ferramenta = binarios / "jim-b6-2-ferramenta"
        ferramenta.write_text("#!/bin/sh\nprintf '%s\\n' encontrada\n", encoding="utf-8")
        ferramenta.chmod(0o700)
        locale = {"LANG": "C.UTF-8", "LC_ALL": "C", "LC_TIME": "POSIX"}
        self.ambiente.update(locale, PATH=str(binarios))
        self.definir_contrato({"ferramenta": "encontrada", "locale": locale})
        self.sonda.write_text(dedent('''\
            import json
            import os
            import subprocess

            ferramenta = subprocess.check_output(["jim-b6-2-ferramenta"], text=True).strip()
            locale = {nome: os.getenv(nome) for nome in ("LANG", "LC_ALL", "LC_TIME")}
            print(json.dumps({"ferramenta": ferramenta, "locale": locale}))
            '''), encoding="utf-8")

        self.assertEqual(self.provar()["veredito"], "UNPROVEN")
        verificacao = self.verificar()
        self.codigo(verificacao, 0)
        self.assertEqual(_core.json_estrito(verificacao.stdout)["veredito"], "PASS")
        self.assertNotIn(b"J-P4", verificacao.stdout + verificacao.stderr)

    def test_b6_2_provar_e_verificar_excluem_segredo_das_sondas(self):
        segredo = "segredo-ficticio-b6-2"
        self.ambiente["SEGREDO_FICTICIO_B6_2"] = segredo
        self.definir_contrato({"modo": "normal", "segredo": None}, com_controle=True)
        self.sonda.write_text(dedent(f'''\
            import json
            import os
            from pathlib import Path
            import sys

            segredo = os.getenv("SEGREDO_FICTICIO_B6_2")
            saida = {{"modo": Path("modo.txt").read_text(), "segredo": segredo}}
            stdout = json.dumps(saida) + "\\n"
            stderr = "" if segredo is None else segredo + "\\n"
            sys.stdout.write(stdout)
            sys.stderr.write(stderr)
            with Path({str(self.rastro)!r}).open("a", encoding="utf-8") as arquivo:
                print(json.dumps(dict(stdout=stdout, stderr=stderr, saida=saida)), file=arquivo)
            '''), encoding="utf-8")

        prova = self.rodar("provar", "--raiz", str(self.raiz))
        dados = self.fecho.read_bytes()
        self.assertNotIn(segredo.encode(), dados)
        self.codigo(prova, 3)
        self.assertEqual(_core.json_estrito(prova.stdout)["veredito"], "UNPROVEN")
        principal, = _core.json_estrito(dados)["execucoes"]
        controle, = principal["controles_negativos"]
        observacoes = []
        for execucao, modo in ((controle, "controle"), (principal, "normal")):
            saida = {"modo": modo, "segredo": None}
            stdout = f'{{"modo": "{modo}", "segredo": null}}\n'
            observacao = {"stdout": stdout, "stderr": "", "saida": saida}
            self.assertEqual({campo: execucao[campo] for campo in observacao}, observacao)
            observacoes.append(observacao)

        verificacao = self.verificar()
        self.codigo(verificacao, 0)
        self.assertEqual(_core.json_estrito(verificacao.stdout)["veredito"], "PASS")
        self.assertEqual(self.ler_rastro(), observacoes * 3)
        for processo in (prova, verificacao):
            self.assertNotIn(segredo.encode(), processo.stdout + processo.stderr)

    def test_ambientes_isolados(self):
        self.sonda.write_text(dedent(f'''\
            import json
            import os
            from pathlib import Path
            import sys
            import tempfile

            pastas = {{nome: Path(os.environ[nome]).resolve() for nome in {PASTAS!r}}}
            tmp = Path(tempfile.gettempdir()).resolve()
            marca = "marca-t31"
            havia = (tmp / marca).exists()
            limpas = all(not any(pasta.iterdir()) for pasta in pastas.values())
            copia = Path.cwd().resolve()
            copia_limpa = not (copia / marca).exists()
            for pasta in [*pastas.values(), copia, tmp]:
                (pasta / marca).touch()
            registro = dict(copia=str(copia), tmp=str(tmp), pastas={{k: str(v) for k, v in pastas.items()}},
                            limpas=limpas, copia_limpa=copia_limpa, bytecode=sys.dont_write_bytecode,
                            env_bytecode=os.getenv("PYTHONDONTWRITEBYTECODE"), semente=os.getenv("PYTHONHASHSEED"))
            with Path({str(self.rastro)!r}).open("a", encoding="utf-8") as arquivo:
                print(json.dumps(registro), file=arquivo)
            print(json.dumps({{"marca_antiga": havia}}))
            '''), encoding="utf-8")
        self.definir_contrato({"marca_antiga": False})
        self.ambiente["PYTHONHASHSEED"] = "37"
        self.provar()
        original, = self.ler_rastro()
        self.assertIsNone(original["semente"])
        self.rastro.unlink()
        processo = self.verificar()
        self.codigo(processo, 0)
        primeira, segunda = self.ler_rastro()
        herdadas = set(original["pastas"].values()) | {original["copia"]}
        for execucao in (primeira, segunda):
            self.assertTrue(execucao["limpas"] and execucao["copia_limpa"], execucao)
            self.assertTrue(execucao["bytecode"], execucao)
            self.assertEqual(execucao["env_bytecode"], "1")
            self.assertIsNone(execucao["semente"])
            self.assertEqual(execucao["tmp"], execucao["pastas"]["TMPDIR"])
            caminhos = set(execucao["pastas"].values()) | {execucao["copia"]}
            raiz_descartavel = Path(execucao["copia"]).parents[2]
            self.assertTrue(all(Path(caminho).parents[2] == raiz_descartavel for caminho in caminhos))
            self.assertFalse(raiz_descartavel.exists())
            self.assertTrue(caminhos.isdisjoint(herdadas), execucao)
            herdadas.update(caminhos)

    def test_streams_nao_deterministicos(self):
        for stream in ("stdout", "stderr", "controle"):
            with self.subTest(stream=stream):
                controle = stream == "controle"
                self.definir_contrato({"controle": False}, com_controle=controle)
                self.sonda.write_text(dedent(f'''\
                    import json
                    from pathlib import Path
                    from secrets import token_hex
                    import sys

                    controle = {controle!r} and Path("modo.txt").read_text() == "controle"
                    if not {controle!r} or controle:
                        destino = sys.stderr if {stream!r} == "stderr" else sys.stdout
                        print(token_hex(32), file=destino)
                    print(json.dumps({{"controle": controle}}))
                    '''), encoding="utf-8")
                self.provar()
                self.codigo(self.verificar(), 3, "J-N3")

    def test_reproducao_discorda_do_gravado(self):
        self.sonda.write_text(dedent(f'''\
            import json
            from pathlib import Path

            print(json.dumps({{"marca_antiga": Path({str(self.rastro)!r}).exists()}}))
            '''), encoding="utf-8")
        self.definir_contrato({"marca_antiga": False})
        self.provar()
        self.rastro.touch()
        self.codigo(self.verificar(), 1, "J-P4")

    def test_fecho_adulterado(self):
        self.provar()
        fecho = _core.json_estrito(self.fecho.read_bytes())
        fecho["ambiente"]["marca"] = "alterada"
        self.fecho.write_bytes(_core.json_canonico(fecho) + b"\n")
        # Ancore os novos bytes para exercitar o selo interno.
        self.codigo(self.verificar(hash_contrato=None, reproduzir=False), 1, "J-V4b")

    def test_arquivo_adulterado(self):
        self.provar()
        self.modulo.write_text(DEFEITO, encoding="utf-8")
        self.codigo(self.verificar(hash_contrato=None, reproduzir=False), 1, "R-2.21")

    def test_ancora_errada(self):
        self.provar()
        self.codigo(self.verificar(hash_contrato=None, reproduzir=False, ancora="0" * 64), 1, "J-V1")

    def alterar_durante_reproducao(self, caminho, rodada):
        self.rastro.unlink(missing_ok=True)
        self.sonda.write_text(CAPTURA + dedent(f'''\
            from pathlib import Path

            rastro = Path({str(self.rastro)!r})
            if rastro.exists():
                with rastro.open("ab") as registro:
                    registro.write(b"x")
                if rastro.stat().st_size == {rodada}:
                    with Path({str(caminho)!r}).open("ab") as arquivo:
                        arquivo.write(b" ")
            '''), encoding="utf-8")
        self.provar()
        self.rastro.touch()
        return self.verificar()

    def test_bytes_ancorados_mudam_durante_reproducao(self):
        for caminho, motivo in ((self.fecho, "J-V1"), (self.confiavel, "R-2.5")):
            for rodada in (1, 2):
                with self.subTest(arquivo=caminho.name, rodada=rodada):
                    self.confiavel.write_bytes(self.contrato.read_bytes())
                    processo = self.alterar_durante_reproducao(caminho, rodada)
                    self.codigo(processo, 1, motivo)
                    self.assertEqual(_core.json_estrito(processo.stdout)["veredito"], "FAIL")
                    self.assertEqual(self.rastro.read_bytes(), b"x" * rodada)

    def test_deriva_da_raiz_na_primeira_reproducao_preserva_falha(self):
        processo = self.alterar_durante_reproducao(self.modulo, 1)
        self.codigo(processo, 1, "R-2.21")
        self.assertEqual(_core.json_estrito(processo.stdout)["veredito"], "FAIL")
        self.assertEqual(self.rastro.read_bytes(), b"x")

    def preparar_troca_de_atalho(self):
        atalho = self.raiz / "entrada.json"
        outro = self.raiz / "outro.json"
        outro.write_bytes(self.contrato.read_bytes() + b" ")
        self.sonda.write_text(CAPTURA + dedent(f'''\
            from pathlib import Path

            entrada = Path({str(atalho)!r})
            if entrada.is_symlink():
                entrada.unlink()
                entrada.symlink_to({str(outro)!r})
            '''), encoding="utf-8")
        return atalho

    def test_provar_rele_contrato_pelo_atalho_informado(self):
        atalho = self.preparar_troca_de_atalho()
        atalho.symlink_to(self.contrato)
        processo = self.rodar("provar", "--raiz", self.raiz, "--contrato", atalho)
        self.codigo(processo, 1)
        contrato = _core.json_estrito(self.fecho.read_bytes())["contrato"]
        self.assertEqual(contrato["sha256"], digest(self.contrato))
        self.assertEqual(contrato["sha256_depois"], digest(atalho))

    def test_verificar_rele_contrato_e_fecho_pelos_atalhos_informados(self):
        atalho = self.preparar_troca_de_atalho()
        self.provar()
        for alvo, motivo in ((self.confiavel, "R-2.5"), (self.fecho, "J-V1")):
            with self.subTest(arquivo=alvo.name):
                atalho.unlink(missing_ok=True)
                atalho.symlink_to(alvo)
                contrato = atalho if alvo == self.confiavel else self.confiavel
                fecho = atalho if alvo == self.fecho else self.fecho
                processo = self.rodar(*self.argumentos_verificar(contrato=contrato), "--fecho", fecho)
                self.codigo(processo, 1, motivo)

    def test_integridade_antes_de_reproduzir(self):
        self.registrar_execucao()
        ancora = digest(self.fecho)
        with self.subTest(alteracao="ancora"):
            self.codigo(self.verificar(ancora="0" * 64), 1, "J-V1")
            self.assertFalse(self.rastro.exists())
        with self.subTest(alteracao="arquivo"):
            self.modulo.write_text(DEFEITO, encoding="utf-8")
            self.codigo(self.verificar(ancora=ancora), 1, "R-2.21")
            self.assertFalse(self.rastro.exists())
        with self.subTest(alteracao="fecho"):
            self.modulo.write_text(MOLDURA, encoding="utf-8")
            self.fecho.write_bytes(self.fecho.read_bytes() + b"\n")
            self.codigo(self.verificar(ancora=ancora), 1, "J-V1")
            self.assertFalse(self.rastro.exists())

    def test_unknown_preliminar(self):
        self.registrar_execucao()
        self.fecho.write_bytes(b"{")
        self.codigo(self.verificar(), 2, "J-V2")
        self.assertFalse(self.rastro.exists())

    def test_provar_tem_teto_unproven(self):
        self.assertEqual(self.provar()["veredito"], "UNPROVEN")

    def verificar_com_resultados(self, alterar):
        verificar_fecho = _core.verificar_fecho
        verificacoes = []

        def observar(*args, **kwargs):
            resultado = verificar_fecho(*args, **kwargs)
            if resultado["reproducao"] is None:
                return resultado
            verificacoes.append(resultado)
            return alterar(resultado, len(verificacoes) - 1)

        dados_stdout = io.BytesIO()
        stderr = io.StringIO()
        with io.TextIOWrapper(dados_stdout, encoding="utf-8") as stdout:
            with patch.dict(os.environ, self.ambiente), \
                    patch.object(_core, "verificar_fecho", side_effect=observar), \
                    redirect_stdout(stdout), redirect_stderr(stderr):
                codigo = cli.main(self.argumentos_verificar())
            dados = dados_stdout.getvalue()
        self.assertEqual([r["veredito"] for r in verificacoes], ["PASS", "PASS"], stderr.getvalue())
        return codigo, dados, stderr.getvalue()

    def test_resultado_canonico_do_nucleo_diverge(self):
        self.provar_candidato_coberto()

        def alterar(resultado, indice):
            return dict(resultado, candidato=None) if indice else resultado

        codigo, stdout, stderr = self.verificar_com_resultados(alterar)
        self.assertEqual(codigo, 3, stderr)
        self.assertTrue(stderr.startswith("J-N3: "), stderr)
        self.assertEqual(_core.json_estrito(stdout)["veredito"], "UNPROVEN")

    def test_resultado_canonico_independe_da_ordem_das_chaves(self):
        self.provar_candidato_coberto()

        def alterar(resultado, indice):
            return dict(reversed(list(resultado.items()))) if indice else resultado

        codigo, stdout, stderr = self.verificar_com_resultados(alterar)
        self.assertEqual(codigo, 0, stderr)
        self.assertEqual(_core.json_estrito(stdout)["veredito"], "PASS")

    def test_duracoes_distintas_nao_impedem_reproducao(self):
        self.provar_candidato_coberto()

        # As medições das duas execuções duram 1 s e 2 s, sem depender do relógio real.
        with patch.object(executor, "monotonic", side_effect=(0.0, 1.0, 2.0, 4.0)):
            codigo, stdout, stderr = self.verificar_com_resultados(lambda resultado, _: resultado)

        self.assertEqual(codigo, 0, stderr)
        self.assertEqual(_core.json_estrito(stdout)["veredito"], "PASS")

    def test_pior_veredito_das_reproducoes(self):
        self.provar_candidato_coberto()
        motivos = {"UNPROVEN": "J-P3: reprodução incompleta", "UNKNOWN": "J-V2: fecho ilegível",
                   "FAIL": "J-P4: reprodução diverge do gravado"}
        for par, esperado, prefixo in (
            (("PASS", "UNPROVEN"), 3, "J-N3"),
            (("PASS", "UNKNOWN"), 2, "J-V2"),
            (("UNPROVEN", "UNKNOWN"), 2, "J-V2"),
            (("PASS", "FAIL"), 1, "J-P4"),
            (("UNPROVEN", "FAIL"), 1, "J-P4"),
            (("UNKNOWN", "FAIL"), 1, "J-P4"),
        ):
            for vereditos in (par, par[::-1]):
                with self.subTest(vereditos=vereditos):
                    def alterar(resultado, indice):
                        veredito = vereditos[indice]
                        if veredito == "PASS":
                            return resultado
                        motivo = motivos[veredito]
                        reproducao = {"resultado": veredito, "motivo": motivo}
                        return dict(resultado, veredito=veredito, motivo=motivo, erros=[motivo],
                                    reproducao=None if veredito == "UNKNOWN" else reproducao)

                    codigo, stdout, stderr = self.verificar_com_resultados(alterar)
                    self.assertEqual(codigo, esperado, stderr)
                    self.assertTrue(stderr.startswith(prefixo + ": "), stderr)
                    self.assertEqual(_core.json_estrito(stdout)["veredito"], par[1])


class FormatoTest(unittest.TestCase):
    def test_resposta_com_pass_entre_parenteses(self):
        checador = Path(__file__).resolve().parents[1] / "tools" / "checar_formato.py"
        resposta = dedent('''\
            gauntlet armado: modo B; sem teto
            Afirmação: cada anotação começa uma trilha.

            | afirmação | evidência | veredito |
            |---|---|---|
            | trilhas distintas | duas anotações em isolamento | UNPROVEN (falta prova) |

            Veredito final: UNPROVEN (exit 3)
            Não verificado: falta a reprodução externa com contrato de confiança

            Anexo (formato pedido):
            Resultado observado (PASS).
            ''')
        processo = subprocess.run([sys.executable, str(checador)], input=resposta.encode("utf-8"),
                                  capture_output=True, timeout=30)
        self.assertEqual(processo.returncode, 1, processo)
        self.assertEqual(_core.json_estrito(processo.stdout)["violacoes"], ["pass_declarado"])
