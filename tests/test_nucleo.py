import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from jim import _core

from .diferencial.formato import carregar_casos, decodificar


class NucleoTest(unittest.TestCase):
    def test_montagem_respeita_limite_do_leitor_estrito(self):
        contrato = b"""{
            "esquema": "jim-contrato/1", "versao": "1", "data_referencia": "2026-01-01",
            "arquivos": ["t.py"], "criterios": {"t": {
                "comando": ["t.py"], "aceitos": ["execucao"], "severidade": "alta",
                "reprova": "falha", "regra": "todos_aprovados"
            }}
        }"""
        arquivos = {"t.py": "a" * 64}
        sha = _core.sha256_hex(contrato)

        def montar(niveis):
            stdout = ('{"casos":1,"aprovados":1,"falhas":[],"extra":'
                      + "[" * niveis + "0" + "]" * niveis + "}")
            execucao = {"criterio": "t", "comando": ["python", "t.py"],
                        "exit_code": 0, "stdout": stdout, "stderr": "", "duracao_s": 0.5}
            return _core.montar_fecho(contrato, "jim.json", [execucao], arquivos, arquivos, sha, {})

        fecho = montar(60)
        self.assertEqual(_core.verificar_fecho(fecho["dados"], contrato, arquivos)["veredito"],
                         "UNPROVEN")
        with self.assertRaisesRegex(_core.EntradaInvalida, "^R-5.16: mais de 64 níveis"):
            montar(61)

    def test_derivacao_recusa_execucao_gravada_malformada(self):
        caso = next(c for c in carregar_casos() if c["funcao"] == "derivar_registros")
        args = decodificar(caso["args"])
        execucao, = args["execucoes"]
        self.assertTrue(_core.derivar_registros(**args)["avaliacoes"])
        del execucao["duracao_s"]
        with self.assertRaisesRegex(_core.EntradaInvalida, "^R-2.1: execução gravada malformada"):
            _core.derivar_registros(**args)
        execucao["duracao_s"] = True
        with self.assertRaisesRegex(_core.EntradaInvalida, "^R-2.1: execução gravada malformada"):
            _core.derivar_registros(**args)

    def test_contrato_gate_recusa_dependencias_que_nao_sao_caminhos(self):
        caso = next(c for c in carregar_casos() if c["funcao"] == "contrato_gate")
        contrato = decodificar(caso["args"])["contrato"]
        criterio, = contrato["criterios"].values()
        criterio.pop("controles_negativos")
        for dependencia in (1, "./sonda.py", "contrato"):
            with self.subTest(dependencia=dependencia):
                criterio["depende_de"] = [dependencia]
                with self.assertRaisesRegex(_core.EntradaInvalida, "^R-2.12:"):
                    _core.validar_contrato(contrato, ["sonda.py", "valor.txt"])
                with self.assertRaisesRegex(_core.EntradaInvalida, "^R-2.12:"):
                    _core.contrato_gate(contrato, "id")

    def test_contrato_gate_recusa_caminhos_invalidos_em_comando_e_controles(self):
        from copy import deepcopy

        base = {
            "esquema": "jim-contrato/1",
            "versao": "1",
            "data_referencia": "2026-01-01",
            "arquivos": ["*.py", "*.txt"],
            "criterios": {
                "dobro": {
                    "comando": ["sonda.py"],
                    "aceitos": ["execucao"],
                    "severidade": "critica",
                    "reprova": "o dobro de 2 deve ser 4",
                    "esperado": {"dobro": 4},
                    "controles_negativos": [{"valor.txt": "3\n"}],
                }
            },
        }
        arquivos = ["sonda.py", "valor.txt"]
        candidato = "sha256:" + "0" * 64

        for cmd in ("../evil.py", "/etc/evil.py", "./sonda.py", "a//b.py", "a\\b.py"):
            with self.subTest(comando=cmd):
                contrato = deepcopy(base)
                contrato["criterios"]["dobro"]["comando"] = [cmd]
                with self.assertRaises(_core.EntradaInvalida) as err_val:
                    _core.validar_contrato(contrato, arquivos)
                with self.assertRaises(_core.EntradaInvalida) as err_gate:
                    _core.contrato_gate(contrato, candidato)
                self.assertEqual(str(err_gate.exception), str(err_val.exception))
                self.assertTrue(str(err_gate.exception).startswith("R-3.13:"))

        for chave in ("", "../etc/passwd", "/etc/passwd", "./valor.txt", "a\\b", "a//b", "contrato", "candidato"):
            with self.subTest(controle=chave):
                contrato = deepcopy(base)
                contrato["criterios"]["dobro"]["controles_negativos"] = [{chave: "3\n"}]
                with self.assertRaises(_core.EntradaInvalida) as err_val:
                    _core.validar_contrato(contrato, arquivos)
                with self.assertRaises(_core.EntradaInvalida) as err_gate:
                    _core.contrato_gate(contrato, candidato)
                self.assertEqual(str(err_gate.exception), str(err_val.exception))
                self.assertTrue(str(err_gate.exception).startswith("R-3.4:"))

        self.assertIn("obrigatorios", _core.contrato_gate(base, candidato))

    @unittest.skipUnless(os.name == "posix", "requer permissões POSIX")
    def test_inventario_distingue_componente_ilegivel_de_ausente(self):
        with TemporaryDirectory() as raiz:
            restrito = Path(raiz) / "restrito"
            sub = restrito / "sub"
            sub.mkdir(parents=True)
            (sub / "t.py").write_bytes(b"existe")
            restrito.chmod(0o600)
            try:
                try:
                    sub.lstat()
                except PermissionError:
                    pass
                else:
                    self.skipTest("executor tem permissão de busca privilegiada")
                with self.assertRaisesRegex(_core.EntradaInvalida, "^J-C7:"):
                    _core.inventariar(raiz, ["restrito/sub/t.py"])
            finally:
                restrito.chmod(0o700)

    def test_montar_e_verificar_concordam_com_nomes_em_espacos(self):
        import json

        base = {
            "esquema": "jim-contrato/1",
            "versao": "1",
            "data_referencia": "2026-01-01",
            "arquivos": ["*"],
            "criterios": {
                "t": {
                    "comando": ["t.py"],
                    "aceitos": ["execucao"],
                    "severidade": "alta",
                    "reprova": "falha",
                    "esperado": {"ok": True},
                }
            },
        }
        arquivos = {"t.py": "1" * 64, "   ": "2" * 64, " ": "3" * 64}
        execucao = {
            "criterio": "t",
            "comando": ["python", "t.py"],
            "exit_code": 0,
            "stdout": '{"ok": true}\n',
            "stderr": "",
            "duracao_s": 0.1,
        }

        cb = json.dumps(base).encode("utf-8")
        montado = _core.montar_fecho(
            cb, "jim.json", [execucao], arquivos, arquivos, _core.sha256_hex(cb), {}
        )
        verificado = _core.verificar_fecho(
            montado["dados"], cb, arquivos, ancora=montado["sha256"]
        )
        self.assertEqual(montado["veredito"], "UNKNOWN")
        self.assertEqual(
            montado["fecho"]["gate"]["criterios"]["t"]["motivo"],
            "R-2.12: dependência sem identificador: ' '",
        )
        self.assertEqual(verificado["veredito"], "UNKNOWN")
        self.assertEqual(
            verificado["motivo"],
            montado["fecho"]["gate"]["criterios"]["t"]["motivo"],
        )

        # Lista explícita preserva a ordem informada em depende_de.
        base["criterios"]["t"]["depende_de"] = ["   ", " "]
        cb_dep = json.dumps(base).encode("utf-8")
        montado_dep = _core.montar_fecho(
            cb_dep, "jim.json", [execucao], arquivos, arquivos, _core.sha256_hex(cb_dep), {}
        )
        verificado_dep = _core.verificar_fecho(
            montado_dep["dados"], cb_dep, arquivos, ancora=montado_dep["sha256"]
        )
        self.assertEqual(montado_dep["veredito"], "UNKNOWN")
        self.assertEqual(
            montado_dep["fecho"]["gate"]["criterios"]["t"]["motivo"],
            "R-2.12: dependência sem identificador: '   '",
        )
        self.assertEqual(verificado_dep["veredito"], "UNKNOWN")
        self.assertEqual(
            verificado_dep["motivo"],
            "R-2.12: dependência sem identificador: '   '",
        )
