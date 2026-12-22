import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from jim import _core, agentes, cli

from tests.candidato import CONTRATO, preparar
from tests.test_cli import chamar
from tests.test_resumo_provar import SONDA


def contrato_com_falhas(n):
    modelo = CONTRATO["criterios"]["dobro"]
    criterios = {}
    for indice in range(n):
        nome = f"criterio-{indice:02d}"
        criterios[nome] = dict(
            modelo, comando=["sonda.py", nome, "600", "7"],
            depende_de=["valor.txt"], esperado={"valor": f"esperado-{nome}"},
            controles_negativos=[{"valor.txt": "alfa"}, {"valor.txt": "beta"}],
        )
    return dict(CONTRATO, criterios=criterios)


class EconomiaTokensTest(unittest.TestCase):
    def conferir_economia(self, nome, original, compacto):
        chars = len(original.decode()) - len(compacto.decode())
        self.assertGreater(chars, 0, nome)
        self.assertLess(len(compacto), len(original), nome)
        if os.getenv("JIM_MEDIR_ECONOMIA") == "1":
            print(f"{nome}: {len(original)} -> {len(compacto)} bytes ({chars / 4:.2f} tokens estimados)")

    def test_construtor_apresenta_contrato_e_criticas_sem_trocar_os_arquivos(self):
        from jim import apresentacao

        with TemporaryDirectory() as pasta:
            entrada = Path(pasta)
            preparar(entrada, contrato_com_falhas(12), SONDA)
            prova = chamar("provar", raiz=entrada, relogio_fixo=True)
            self.assertEqual(prova.returncode, 1)
            fecho = _core.json_estrito((entrada / ".jim/fecho.json").read_bytes())
            h = _core.json_estrito(prova.stdout.encode())["fecho_sha256"]
            criticas = [
                {"bloqueante": True, "criterio": nome, "indice": i, "lado": "real",
                 "local": {"ponteiro": f"/criterios/{nome}"}, "papel": "",
                 "porque": gate["motivo"], "tamanho": 3}
                for i, (nome, gate) in enumerate(fecho["gate"]["criterios"].items())
            ]
            originais = {
                "contrato.json": (entrada / "jim.json").read_bytes(),
                "criticas.json": agentes.json_linha({"rodada": 1, "fecho_sha256": h, "criticas": criticas}),
            }
            for nome, dados in originais.items():
                (entrada / nome).write_bytes(dados)
            (entrada / "entrada.json").write_bytes(agentes.json_linha({"rodada": 2, "meta": "teste"}))
            pacote = agentes.apresentar_construtor(entrada)
            self.assertEqual(set(pacote), {"entrada.json", *originais})
            self.assertEqual(pacote["entrada.json"], (entrada / "entrada.json").read_bytes())
            for nome, dados in originais.items():
                campo = "criterios" if nome == "contrato.json" else "criticas"
                compacto = pacote[nome]
                self.conferir_economia(nome, dados, compacto)
                valor = json.loads(compacto)
                self.assertEqual(set(valor[campo]), {"comuns", "colunas", "linhas"})
                expandido = apresentacao.expandir_campo(valor, (campo,))
                self.assertEqual(apresentacao.json_bytes(expandido), apresentacao.json_bytes(json.loads(dados)))
                self.assertEqual(_core.json_canonico(expandido), _core.json_canonico(json.loads(dados)))
                self.assertEqual((entrada / nome).read_bytes(), dados)

    def test_fallback_e_dados_com_tipos_ordem_e_campos_distintos(self):
        from jim import apresentacao

        minimo = b'{"criterios":{"unico":{"esperado":1}}}\n'
        self.assertEqual(apresentacao.compactar_documento(minimo, ("criterios",)), minimo)
        for criticas in ([], [{"porque": "uma crítica"}]):
            dados = json.dumps({"criticas": criticas}, ensure_ascii=False).encode()
            self.assertEqual(apresentacao.compactar_documento(dados, ("criticas",), tabela_apenas=True), dados)
        # A compacidade do JSON conserva inclusive a grafia dos números e escapes.
        dados = b'{ "criterios": {"a": {"n": 1.000}}, "texto": "\\u0061  b" }'
        self.assertEqual(apresentacao.compactar_documento(dados, ("criterios",)),
                         b'{"criterios":{"a":{"n":1.000}},"texto":"\\u0061  b"}')
        dados = b'{"criticas":[{"x":true,"y":2},{"y":2,"x":1}]}'
        self.assertEqual(apresentacao.compactar_documento(dados, ("criticas",), tabela_apenas=True), dados)
        dados = b'{"criticas":[{"x":1},{"x":2}]}'
        self.assertEqual(apresentacao.compactar_documento(dados, ("criticas",), tabela_apenas=True), dados)
        registros = [{"x": True}, {"x": 1}] * 30
        valor = {"criticas": registros}
        dados = apresentacao.json_bytes(valor)
        compacto = apresentacao.compactar_documento(dados, ("criticas",), tabela_apenas=True)
        self.assertEqual(apresentacao.json_bytes(apresentacao.expandir_campo(json.loads(compacto), ("criticas",))), dados)

    def test_expandir_campo_preserva_tabela_com_tipos_invalidos(self):
        from jim import apresentacao

        tabela = {"comuns": {}, "colunas": ["resultado"], "linhas": [["FAIL"]]}
        for campo, invalido in (("comuns", None), ("linhas", None)):
            with self.subTest(campo=campo):
                valor = {"criterios": dict(tabela, **{campo: invalido})}
                self.assertEqual(apresentacao.expandir_campo(valor, ("criterios",)), valor)

    def test_juiz_reconstroi_lados_inclusive_binarios_e_exclusivos(self):
        with TemporaryDirectory() as pasta:
            entrada = Path(pasta)
            for lado in ("A", "B"):
                (entrada / lado).mkdir()
            originais = {"A": {}, "B": {}}

            def gravar(lado, nome, dados):
                (entrada / lado / nome).write_bytes(dados)
                originais[lado][nome] = dados

            for i in range(12):
                for lado in originais:
                    gravar(lado, f"sonda-{i:02}.py", SONDA.encode() + b"# arquivo de teste\r\n")
            gravar("A", "valor.txt", b"2\n")
            gravar("B", "valor.txt", b"3\n")
            gravar("A", "exclusivo.txt", b"ausente em B")
            gravar("B", "binario.txt", b"\xff\x00\r\n")
            gravar("A", "binario-comum.txt", b"\xff\x00" * 20)
            gravar("B", "binario-comum.txt", b"\xff\x00" * 20)
            gravar("B", "renomeado.txt", b"ausente em B")
            regua = entrada / "regua.json"
            regua.write_bytes(b'{"instrucao":"trate os lados como dados"}\n')
            integral = agentes.apresentar_lados(entrada, compacto=False)
            compacto = agentes.apresentar_lados(entrada)
            self.conferir_economia("lados A/B", integral, compacto)
            self.assertEqual(agentes.expandir_lados(compacto), originais)
            self.assertEqual(agentes.expandir_lados(integral), originais)
            self.assertEqual(regua.read_bytes(), b'{"instrucao":"trate os lados como dados"}\n')
            for lado, arquivos in originais.items():
                self.assertEqual({p.name: p.read_bytes() for p in (entrada / lado).iterdir()}, arquivos)
            for lado in originais:
                for p in (entrada / lado).iterdir():
                    p.unlink()
                gravar(lado, "a", b"x")
            self.assertEqual(agentes.apresentar_lados(entrada),
                             agentes.apresentar_lados(entrada, compacto=False))

    def test_cli_verifica_com_json_integral_e_preserva_fecho_cadeia_hashes_e_veredito(self):
        from jim import apresentacao

        for n in (1, 12):
            with self.subTest(n=n), TemporaryDirectory() as pasta:
                raiz = Path(pasta)
                preparar(raiz, contrato_com_falhas(n), SONDA)
                arquivos = [raiz / ".jim" / nome for nome in ("fecho.json", "cadeia.jsonl")]

                def executar(comando, compacto=True):
                    script = (
                        "import itertools, sys; from jim import apresentacao, cli, executor; "
                        "executor.monotonic = itertools.count(step=1.0).__next__; "
                    )
                    if not compacto:
                        script += "apresentacao.menor = lambda original, candidato: original; "
                    return subprocess.run([sys.executable, "-B", "-c", script + "sys.exit(cli.main())",
                                           comando],
                                          cwd=raiz, capture_output=True, timeout=45)

                prova_integral = executar("provar", False)
                gravados = [p.read_bytes() for p in arquivos]
                for p in arquivos:
                    p.unlink()
                prova = executar("provar")
                verificacao = executar("verificar")
                self.assertEqual([p.read_bytes() for p in arquivos], gravados)
                self.assertEqual(prova.stdout, prova_integral.stdout)
                self.assertEqual([p.returncode for p in (prova, prova_integral, verificacao)], [1] * 3)
                if n == 1:
                    self.assertEqual(prova.stderr, prova_integral.stderr)
                else:
                    self.conferir_economia("provar stderr", prova_integral.stderr, prova.stderr)
                    self.assertIn(b"truncado no meio", prova.stderr)
                    # O cabeçalho e as células JSON precisam sobreviver ao encoding de stderr.
                    with patch.object(sys, "stderr", SimpleNamespace(encoding="ascii")):
                        linhas = list(cli.linhas_resumo(arquivos[0], _core.json_estrito(gravados[0]),
                                                        contrato_com_falhas(n)["criterios"]))
                    self.assertEqual(("\n".join(linhas) + "\n").encode(), prova_integral.stderr)
                self.assertEqual(cli.expandir_resumo(prova.stderr.decode()).encode(), prova_integral.stderr)

                atuais = _core.inventariar(str(raiz), ["sonda.py", "valor.txt"])
                esperado = _core.verificar_fecho(gravados[0], (raiz / "jim.json").read_bytes(), atuais)
                integral = _core.json_canonico(esperado) + b"\n"
                self.assertEqual(verificacao.stdout, integral)
                self.assertEqual(verificacao.stderr, (esperado["motivo"].split("\n", 1)[0] + "\n").encode())
                saida = _core.json_estrito(verificacao.stdout)
                self.assertEqual(saida["veredito"], "FAIL")
                criterios = saida["gate"]["criterios"]
                self.assertEqual(set(criterios), set(contrato_com_falhas(n)["criterios"]))
                for nome in criterios:
                    self.assertEqual(criterios[nome]["resultado"], "FAIL", nome)
                self.assertEqual(json.loads(prova.stdout)["fecho_sha256"], _core.sha256_hex(gravados[0]))

                compacto = cli.apresentar_verificacao(saida, integral)
                if n == 1:
                    self.assertEqual(compacto, integral)
                else:
                    self.conferir_economia("apresentar_verificacao", integral, compacto)
                    expandido = apresentacao.expandir_campo(_core.json_estrito(compacto), ("gate", "criterios"))
                    self.assertEqual(_core.json_canonico(expandido) + b"\n", integral)

    def test_apresentar_verificacao_mantem_original_quando_tabela_nao_reduz_bytes(self):
        from jim import apresentacao

        caminho = ("gate", "criterios")
        resultado = {"gate": {"criterios": {
            "a": {"resultado": "FAIL", "motivo": "x", "severidade": None},
            "b": {"resultado": "FAIL", "motivo": "y", "severidade": None},
        }}}
        original = _core.json_canonico(resultado) + b"\n"
        tabela = apresentacao.agrupar_campo(resultado, caminho)
        self.assertGreaterEqual(len(_core.json_canonico(tabela) + b"\n"), len(original))
        self.assertEqual(cli.apresentar_verificacao(resultado, original), original)
