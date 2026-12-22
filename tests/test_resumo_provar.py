import copy
from hashlib import sha256
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from jim import _core, cli

from tests.candidato import CONTRATO, preparar
from tests.test_cli import chamar


EXITS = {"FAIL": 1, "UNKNOWN": 2, "UNPROVEN": 3}
NOME_CRITERIO = re.compile(r"\bcriterio-t32-\d+\b")
LINHA_CONTROLE = re.compile(r"(?im)^.*\bcontrole\b.*\balterado\b.*$")
SONDA = """import json
from pathlib import Path
import sys

nome, tamanho, exit_normal = sys.argv[1:]
valor = Path("valor.txt").read_text(encoding="utf-8").strip()
if valor == "2":
    sys.stderr.write(f"aviso-{nome} " + "x" * int(tamanho))
print(json.dumps({"valor": f"{valor}-{nome}"}))
sys.exit(int(exit_normal) if valor == "2" else int(valor == "beta"))
"""
SONDA_TRACEBACK = """from pathlib import Path
import sys
import traceback

def fundo():
    raise RuntimeError("exceção no fim da sonda")

def meio():
    fundo()

def inicio():
    meio()

def instrumento():
    inicio()

def executar():
    instrumento()

if Path("valor.txt").read_text(encoding="utf-8").strip() == "2":
    try:
        executar()
    except RuntimeError:
        traceback.print_exc(file=getattr(sys, sys.argv[1]))
        sys.exit(1)
else:
    print('{"dobro": 6}')
"""


class ResumoProvarTest(unittest.TestCase):
    def provar(self, falhas, *, aprovados=0, tamanho=0, fecho_personalizado=False,
               controle_inalterado=False):
        # A CLI em subprocesso não instala a vigia no núcleo do candidato sintético.
        # Conferimos o teto de provar pelo exit e pelo veredito, sem pedir reprodução.
        with TemporaryDirectory() as temporario:
            raiz = Path(temporario)
            contrato = copy.deepcopy(CONTRATO)
            modelo = contrato["criterios"].pop("dobro")
            for indice in range(falhas + aprovados):
                nome = f"criterio-t32-{indice:02d}"
                aprovado = falhas // 2 <= indice < falhas // 2 + aprovados
                exit_normal = 7 if not aprovado and indice == 0 else 0
                segundo_controle = "2\n" if controle_inalterado and indice == 0 else "beta"
                contrato["criterios"][nome] = dict(
                    modelo,
                    comando=["sonda.py", nome, str(tamanho), str(exit_normal)],
                    depende_de=["valor.txt"],
                    esperado={"valor": f"{'2' if aprovado else 'esperado'}-{nome}"},
                    controles_negativos=[{"valor.txt": "alfa"}, {"valor.txt": segundo_controle}],
                )
            preparar(raiz, contrato, SONDA)
            caminho = raiz / ".jim" / "fecho.json"
            opcoes = ()
            if fecho_personalizado:
                caminho = caminho.with_name("outra-prova.json")
                opcoes = ("--fecho", str(caminho))
            processo = chamar("provar", *opcoes, raiz=raiz)
            veredito = "FAIL" if falhas else "UNKNOWN" if controle_inalterado else "UNPROVEN"
            self.assertEqual(processo.returncode, EXITS[veredito], (processo.stdout, processo.stderr[:300]))
            dados = caminho.read_bytes()

        fecho = _core.json_estrito(dados)
        saida = _core.json_estrito(processo.stdout.encode("utf-8"))
        self.assertEqual(set(saida), {"ancora_cadeia", "candidato", "fecho_sha256", "veredito"})
        self.assertEqual(saida["veredito"], veredito)
        self.assertEqual(saida["veredito"], fecho["veredito"])
        self.assertEqual(processo.returncode, EXITS[fecho["veredito"]])
        self.assertEqual(saida["fecho_sha256"], sha256(dados).hexdigest())
        self.assertEqual(saida["candidato"], fecho["candidato"])
        self.assertEqual(processo.stdout.encode("utf-8"), _core.json_canonico(saida) + b"\n")
        self.assertNotRegex(processo.stderr, r"(?i)\bPASS\b")
        return processo.stderr, caminho, fecho, contrato["criterios"]

    def entradas(self, resumo):
        """Identifica linhas de gate e inclui as linhas de detalhe de cada entrada."""
        linhas = cli.expandir_resumo(resumo).splitlines()
        inicios = []
        for indice, linha in enumerate(linhas):
            nome = NOME_CRITERIO.search(linha)
            gate = re.search(r"\b(PASS|FAIL|UNKNOWN|aprovado|reprovado)\b", linha, re.I)
            if nome and gate:
                resultado = gate[0].upper()
                resultado = {"APROVADO": "PASS", "REPROVADO": "FAIL"}.get(resultado, resultado)
                inicios.append((indice, nome[0], resultado))
        fins = [indice for indice, _, _ in inicios[1:]] + [len(linhas)]
        return [(nome, gate, "\n".join(linhas[inicio:fim]))
                for (inicio, nome, gate), fim in zip(inicios, fins)]

    def conferir_entradas(self, resumo, fecho, criterios, falhas):
        entradas = self.entradas(resumo)
        gates = fecho["gate"]["criterios"]
        reprovados = {nome for nome, gate in gates.items() if gate["resultado"] != "PASS"}
        citados = [nome for nome, gate, _ in entradas if gate != "PASS"]
        self.assertEqual(len(reprovados), falhas)
        self.assertEqual(len(citados), len(reprovados), f"Critérios reprovados no resumo: {citados}")
        self.assertEqual(set(citados), reprovados)
        self.assertCountEqual([nome for nome, _, _ in entradas], gates.keys())
        execucoes = {execucao["criterio"]: execucao for execucao in fecho["execucoes"]}
        for nome, gate, entrada in entradas:
            with self.subTest(criterio=nome):
                entrada, *_ = LINHA_CONTROLE.split(entrada, maxsplit=1)
                self.assertEqual(gate, gates[nome]["resultado"])
                if gates[nome]["motivo"]:
                    self.assertIn(gates[nome]["motivo"], entrada)
                esperado = criterios[nome]["esperado"]["valor"]
                observado = execucoes[nome]["saida"]["valor"]
                self.assertRegex(entrada, rf"(?im)\besperad[oa]\b[^\n]*{re.escape(esperado)}")
                self.assertRegex(entrada, rf"(?im)\bobservad[oa]\b[^\n]*{re.escape(observado)}")
                self.assertRegex(entrada, rf"(?i)\bexit(?:_code)?\s*[:=]?\s*{execucoes[nome]['exit_code']}\b")
                self.assertIn(execucoes[nome]["stderr"], entrada)

    def test_saida_e_exit_preservados(self):
        for falhas, aprovados in ((1, 0), (3, 0), (12, 0), (3, 1), (0, 2)):
            with self.subTest(falhas=falhas, aprovados=aprovados):
                _, _, fecho, _ = self.provar(falhas, aprovados=aprovados)
                gates = fecho["gate"]["criterios"].values()
                self.assertEqual(sum(gate["resultado"] != "PASS" for gate in gates), falhas)

    def test_resumo_lista_todas_as_falhas(self):
        for falhas in (1, 3, 12):
            with self.subTest(falhas=falhas):
                resumo, caminho, fecho, criterios = self.provar(falhas)
                self.conferir_entradas(resumo, fecho, criterios, falhas)
                self.assertRegex(resumo, r"(?im)\bFAIL\b[^\n]*\bexit\s*[:=]?\s*1\b")
                self.assertIn(str(caminho), resumo)

    def test_resumo_nao_conta_aprovado_como_falha(self):
        resumo, _, fecho, criterios = self.provar(3, aprovados=1)
        self.conferir_entradas(resumo, fecho, criterios, 3)

    def test_resumo_unproven_lista_aprovados_e_fecho(self):
        resumo, caminho, fecho, criterios = self.provar(0, aprovados=2, fecho_personalizado=True)
        self.assertRegex(resumo, r"(?im)\bUNPROVEN\b[^\n]*\bexit\s*[:=]?\s*3\b")
        self.assertIn(str(caminho), resumo)
        self.conferir_entradas(resumo, fecho, criterios, 0)

    def test_resumo_associa_todos_os_controles_ao_criterio(self):
        resumo, _, fecho, _ = self.provar(0, aprovados=2, controle_inalterado=True)
        entradas = {nome: entrada for nome, _, entrada in self.entradas(resumo)}
        for execucao in fecho["execucoes"]:
            nome = execucao["criterio"]
            with self.subTest(criterio=nome):
                self.assertIn(nome, entradas, "Critério ausente do resumo")
                controles = LINHA_CONTROLE.findall(entradas[nome])
                self.assertEqual(len(controles), 2)
                for controle in execucao["controles_negativos"]:
                    observado = controle["saida"]["valor"]
                    linhas = [linha for linha in controles if observado in linha]
                    self.assertEqual(len(linhas), 1, f"Controle para {observado}: {linhas}")
                    linha = linhas[0]
                    alterado = "true|sim" if controle["alterado"] else "false|não"
                    self.assertRegex(linha, rf"(?i)\balterado\s*[:=]?\s*(?:{alterado})\b")
                    self.assertRegex(linha, rf"(?i)\bexit(?:_code)?\s*[:=]?\s*{controle['exit_code']}\b")

    def test_resumo_abrange_falha_com_stderr_truncado(self):
        resumo, _, fecho, _ = self.provar(1, tamanho=2**18)
        original = fecho["execucoes"][0]["stderr"]
        self.assertTrue(original == "aviso-criterio-t32-00 " + "x" * 2**18, "Stream incompleto no fecho")
        with self.subTest(requisito="linha da falha"):
            self.assertRegex(resumo, r"(?im)\bcriterio-t32-00\b[^\n]*\b(?:FAIL|reprovado)\b")
        total = len(original.encode("utf-8"))
        self.assertRegex(resumo, rf"(?im)trunc\w*[^\n]*\b{total}\b")
        self.assertIn("aviso-criterio-t32-00", resumo)
        self.assertTrue(original not in resumo, "O resumo contém todo o stderr longo")

    def test_resumo_explica_contrato_com_premissas_invalidas(self):
        with TemporaryDirectory() as temporario:
            raiz = Path(temporario)
            preparar(raiz, dict(CONTRATO, premissas=[]))
            processo = chamar("provar", raiz=raiz)
            fecho = _core.json_estrito((raiz / ".jim" / "fecho.json").read_bytes())
        self.assertEqual(processo.returncode, 2)
        self.assertEqual(fecho["gate"]["criterios"]["dobro"]["resultado"], "PASS")
        self.assertRegex(processo.stderr, r"(?im)^contrato: UNKNOWN[^\n]*R-2\.17: premissas deve ser dict por critério")
        self.assertNotRegex(processo.stderr, r"(?i)\bPASS\b")

    def test_resumo_explica_integracao_reprovada(self):
        motivo = "R-2.22: integração de outro candidato"
        aprovado = {"resultado": "PASS", "motivo": None}
        fecho = {
            "veredito": "FAIL",
            "gate": {
                "contrato": aprovado,
                "integracao": {"resultado": "FAIL", "motivo": motivo},
                "criterios": {"dobro": aprovado},
            },
            "execucoes": [{"criterio": "dobro", "saida": {"dobro": 4}, "exit_code": 0, "stderr": ""}],
        }
        resumo = "\n".join(cli.linhas_resumo(Path(".jim/fecho.json"), fecho, CONTRATO["criterios"]))
        self.assertRegex(resumo, rf"(?im)^integração: FAIL[^\n]*{re.escape(motivo)}")
        self.assertIn("Critério 'dobro': aprovado no gate.", resumo)
        self.assertNotRegex(resumo, r"(?i)\bPASS\b")

    def test_stderr_indisponivel_preserva_exit_e_stdout(self):
        # A duração entra no hash do fecho. Fixe o relógio e use cadeias vazias
        # para comparar a linha JSON byte a byte com a da execução de referência.
        inicio = [
            sys.executable, "-B", "-c",
            "import itertools, sys; from jim import executor, cli; "
            "executor.monotonic = itertools.count(step=1.0).__next__; sys.exit(cli.main())",
            "provar",
        ]
        for veredito, esperado in (("FAIL", 5), ("UNPROVEN", 4)):
            with TemporaryDirectory() as temporario:
                raiz = Path(temporario)
                contrato = copy.deepcopy(CONTRATO)
                contrato["criterios"]["dobro"]["esperado"]["dobro"] = esperado
                preparar(raiz, contrato)

                def executar(stderr, cadeia):
                    return subprocess.run(
                        [*inicio, "--cadeia", f".jim/{cadeia}.jsonl"],
                        cwd=raiz, stdout=subprocess.PIPE, stderr=stderr, timeout=15,
                    )

                normal = executar(subprocess.PIPE, "normal")
                self.assertEqual(normal.returncode, EXITS[veredito])
                if Path("/dev/full").exists():
                    with self.subTest(veredito=veredito, stderr="/dev/full"):
                        with open("/dev/full", "wb") as cheio:
                            processo = executar(cheio, "cheio")
                        self.assertEqual(processo.stdout, normal.stdout)
                        self.assertEqual(processo.returncode, normal.returncode)
                with self.subTest(veredito=veredito, stderr="pipe fechado"):
                    leitor, escritor = os.pipe()
                    os.close(leitor)
                    try:
                        fechado = executar(escritor, "fechado")
                    finally:
                        os.close(escritor)
                    self.assertEqual(fechado.stdout, normal.stdout)
                    self.assertEqual(fechado.returncode, normal.returncode)
                with self.subTest(veredito=veredito, stderr="normal"):
                    self.assertNotRegex(normal.stderr, rb"(?i)\bPASS\b")

    def test_resumo_conserva_pontas_do_traceback(self):
        for stream in ("stderr", "stdout"):
            with self.subTest(stream=stream), TemporaryDirectory() as temporario:
                raiz = Path(temporario)
                contrato = copy.deepcopy(CONTRATO)
                contrato["criterios"]["dobro"]["comando"].append(stream)
                preparar(raiz, contrato, SONDA_TRACEBACK)
                processo = chamar("provar", raiz=raiz)
                fecho = _core.json_estrito((raiz / ".jim" / "fecho.json").read_bytes())
                execucao, = fecho["execucoes"]
                self.assertIsNone(execucao["saida"])
                total = len(execucao[stream].encode("utf-8"))
                self.assertGreater(total, 512)
                campo = "stderr" if stream == "stderr" else r"Observado \(stdout\)"
                self.assertRegex(processo.stderr, rf"{campo}: [^\n]*Traceback \(most recent call last\)")
                self.assertRegex(processo.stderr, rf"truncado no meio, {total} bytes no total[^\n]*RuntimeError: exceção no fim da sonda")
                self.assertNotRegex(processo.stderr, r"(?i)\bPASS\b")

    def test_resumo_usa_rotulo_de_aprovacao(self):
        resumo, _, _, _ = self.provar(0, aprovados=1)
        self.assertIn("Critério 'criterio-t32-00': aprovado no gate.", resumo)
        self.assertNotRegex(resumo, r"(?i)\bPASS\b")

    def test_resumo_completo_em_pipe_nao_bloqueante_lento(self):
        import fcntl
        import threading
        import time

        if not hasattr(fcntl, "F_SETPIPE_SZ"):
            self.skipTest("sem F_SETPIPE_SZ nesta plataforma")
        falhas = 40
        with TemporaryDirectory() as temporario:
            raiz = Path(temporario)
            contrato = copy.deepcopy(CONTRATO)
            modelo = contrato["criterios"].pop("dobro")
            for indice in range(falhas):
                contrato["criterios"][f"nb-{indice:02d}"] = dict(modelo, esperado={"dobro": 5})
            preparar(raiz, contrato)
            leitor, escritor = os.pipe()
            fcntl.fcntl(escritor, fcntl.F_SETPIPE_SZ, 4096)
            os.set_blocking(escritor, False)
            recebido = bytearray()

            def ler():
                time.sleep(1.5)  # o processo termina de escrever antes de haver leitor
                with os.fdopen(leitor, "rb") as arquivo:
                    while pedaco := arquivo.read(1024):
                        recebido.extend(pedaco)
                        time.sleep(0.001)

            fio = threading.Thread(target=ler)
            fio.start()
            try:
                processo = subprocess.run(
                    [sys.executable, "-B", "-m", "jim.cli", "provar"],
                    cwd=raiz, stdout=subprocess.PIPE, stderr=escritor, timeout=120,
                )
            finally:
                os.close(escritor)
            fio.join(30)
        self.assertEqual(processo.returncode, EXITS["FAIL"])
        texto = cli.expandir_resumo(recebido.decode("utf-8"))
        for indice in range(falhas):
            with self.subTest(criterio=indice):
                self.assertIn(f"Critério 'nb-{indice:02d}'", texto)

    def test_resumo_avisa_quando_a_diferenca_esta_no_trecho_omitido(self):
        sonda = (
            "import json\n"
            "print(json.dumps({'texto': 'a' * 400 + 'Y' + 'b' * 400}))\n"
        )
        with TemporaryDirectory() as temporario:
            raiz = Path(temporario)
            contrato = copy.deepcopy(CONTRATO)
            contrato["criterios"]["dobro"]["esperado"] = {"texto": "a" * 400 + "X" + "b" * 400}
            preparar(raiz, contrato, sonda)
            processo = chamar("provar", raiz=raiz)
        self.assertEqual(processo.returncode, EXITS["FAIL"], processo.stderr)
        self.assertRegex(processo.stderr, r"ATENÇÃO: esperado e observado diferem no trecho omitido")

    def test_resumo_avisa_quando_diferenca_no_trecho_omitido_e_so_de_tipo(self):
        sonda = (
            "import json\n"
            "print(json.dumps({'a': 'x' * 300, 'v1': True, 'v2': 1, 'z': 'y' * 300}))\n"
        )
        with TemporaryDirectory() as temporario:
            raiz = Path(temporario)
            contrato = copy.deepcopy(CONTRATO)
            contrato["criterios"]["dobro"]["esperado"] = {
                "a": "x" * 300, "v1": 1, "v2": True, "z": "y" * 300,
            }
            preparar(raiz, contrato, sonda)
            processo = chamar("provar", raiz=raiz)
        self.assertEqual(processo.returncode, EXITS["FAIL"], processo.stderr)
        self.assertIn("ATENÇÃO", processo.stderr)
