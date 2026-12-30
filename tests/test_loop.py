from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from copy import deepcopy
from functools import partial
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
from time import monotonic, sleep
from tempfile import TemporaryDirectory
from textwrap import dedent
from threading import Barrier, Event, get_native_id
import unittest
from unittest.mock import patch

from jim import _core, agentes, apresentacao
from tests.candidato import CONTRATO, SONDA, preparar
from tests.test_cli import chamar


INICIAR_COM_SINAIS_PADRAO = (
    "import os, signal, sys\n"
    "signal.signal(signal.SIGTERM, signal.SIG_DFL)\n"
    "signal.signal(signal.SIGHUP, signal.SIG_DFL)\n"
    "os.execv(sys.executable, [sys.executable, '-B', '-m', 'jim.cli', *sys.argv[1:]])"
)


class LoopTest(unittest.TestCase):
    def rodar(self, construtor="normal", juiz="normal", n=1, orcamento=4, controles=None, controle=None,
              *, env=(), env_juiz=(), codigo=None, globs=(), campo_perfil=None, saida=".jim/saida", prazo=1, transformer=None, auxiliares=None, contrato_extra=None, contrato_ordem_original=False):
        pasta = TemporaryDirectory()
        self.addCleanup(pasta.cleanup)
        raiz = Path(pasta.name)
        contrato = deepcopy(CONTRATO)
        contrato["arquivos"].extend(globs)
        if controles is not None:
            contrato["criterios"]["dobro"]["controles_negativos"] = controles
        if contrato_extra is not None:
            contrato["criterios"].update(contrato_extra)
        preparar(raiz, contrato)
        if contrato_ordem_original:
            (raiz / "jim.json").write_text(json.dumps(contrato, ensure_ascii=False) + "\n", encoding="utf-8")
        (raiz / "meta.txt").write_text("Dobrar a entrada.")
        stub = str(Path(__file__).with_name("agente_stub.py"))
        perfil = {"argv": [sys.executable, stub, "{entrada}"], "prazo_s": prazo}
        config = {"esquema": "jim-agentes/1",
                  "construtor": {**perfil, "perfil": "autor", "env": ["JIM_MODO", *env]},
                  "juizes": [{**perfil, "argv": [*perfil["argv"], "{saida}"], "perfil": f"juiz{i}",
                              "papel": f"papel{i}", "env": ["JIM_MODO_JUIZ", *env_juiz]}
                             for i in range(n)]}
        if campo_perfil is not None:
            funcao, campo, valor = campo_perfil
            agente = config["construtor"] if funcao == "construtor" else config["juizes"][0]
            agente[campo] = valor
        (raiz / "agentes.json").write_bytes(agentes.json_linha(config))
        hc = _core.sha256_hex((raiz / "jim.json").read_bytes())
        opcoes = ("--controle", controle) if controle else ()
        if transformer is not None:
            opcoes += ("--transformer", str(transformer))
        if auxiliares is not None:
            specs = []
            for i, (script, spec) in enumerate(auxiliares):
                nome = f"auxiliar-{i}.sonda"
                (raiz / nome).write_text(script, encoding="utf-8")
                specs.append({"id": f"aux{i}", "criterio": "dobro", "indice": 1,
                              "script": nome, "esperado": {"valor": 4}, "timeout_s": 2, **spec})
            (raiz / "auxiliares.json").write_bytes(agentes.json_linha({"esquema": "jim-sondas/1", "sondas": specs}))
            opcoes += ("--sondas-auxiliares", "auxiliares.json")
        with patch.dict(os.environ, {"JIM_MODO": construtor, "JIM_MODO_JUIZ": juiz,
                                     "FAKE_SECRET": "segredo-de-teste", "HOME": "/home/stub",
                                     "JIM_SAIDA": str(raiz / saida)}):
            processo = chamar("loop", "--agentes", "agentes.json", "--meta", "meta.txt", "--contrato",
                              "jim.json", "--contrato-sha256", hc, "--orcamento-rodadas", str(orcamento),
                              "--saida", saida, *opcoes, raiz=raiz)
        if codigo == 4:
            self.assertEqual(processo.returncode, 4, processo.stderr)
            return processo
        self.assertIn(processo.returncode, (1, 2, 3), processo.stderr)
        if codigo is not None:
            self.assertEqual(processo.returncode, codigo, processo)
        resultado = _core.json_estrito(processo.stdout.encode())
        dados = (raiz / saida / "cadeia.jsonl").read_bytes()
        self.assertNotIn(b"STREAM_DESCARTADO", dados)
        self.assertNotIn(b"segredo-de-teste", dados)
        self.assertNotIn(b"/home/stub", dados)
        eventos = _core.eventos_cadeia(dados, resultado["ancora_cadeia"])
        return resultado, eventos, dados

    def conferir_feedback(self, fim, revisao, fecho, criticas):
        pasta = Path(fim["saida"])
        rodada = fecho["loop"]["rodada"]
        recebido = (pasta / f"criticas-{rodada}.json").read_bytes()
        pacote = _core.json_estrito((pasta / f"pacote-{rodada}.json").read_bytes())
        apresentado = apresentacao.expandir_campo(
            _core.json_estrito(pacote["criticas.json"].encode()), ("criticas",))
        esperado = {"rodada": rodada - 1, "fecho_sha256": revisao["fecho_sha256"], "criticas": criticas}
        self.assertEqual(recebido, agentes.json_linha(esperado))
        self.assertEqual(apresentado, esperado)
        self.assertEqual(fecho["loop"]["construtor"]["criticas_recebidas_sha256"], _core.sha256_hex(recebido))
        completa = dict(esperado, criticas=revisao["criticas"])
        self.assertEqual(revisao["devolucao_sha256"], _core.sha256_hex(agentes.json_linha(completa)))
        self.assertNotEqual(revisao["devolucao_sha256"], _core.sha256_hex(recebido))
        return recebido, pacote

    def test_b5_1_sigchld_ignorado_preserva_falha_do_construtor(self):
        with patch(f"{__name__}.chamar", partial(chamar, ignorar_sigchld=True)):
            processo = self.rodar("exit_1", codigo=4)
        self.assertIn("J-L3: falha ao executar o construtor", processo.stderr)

    def test_falha_devolve_e_reprova_com_contrato_fixado(self):
        fim, (inicio, falha, revisao, fecho, ultima), _ = self.rodar("falha", n=3, env=("JIM_SAIDA",), codigo=3)
        self.assertEqual((falha["veredito"], revisao["juizes"], revisao["progresso"]["saldo"]), ("FAIL", [], 3))
        self.conferir_feedback(fim, revisao, fecho, [
            {k: v for k, v in critica.items() if k != "papel"} for critica in revisao["criticas"]
        ])
        self.assertEqual((fim["rodada"], fim["motivo"], ultima["progresso"]["ganho"]), (2, "sem_bloqueio", 3))
        self.assertEqual(len({j["id"] for j in ultima["juizes"]}), 3)
        rodada = Path(fim["saida"]) / "rodadas"
        for juiz in ultima["juizes"]:
            real = juiz["gabarito"]
            controle = "B" if real == "A" else "A"
            esperado = {f"{lado}/{p}": digest for p, digest in fecho["loop"]["arquivos"].items()
                        for lado in ("A", "B")}
            esperado[f"{controle}/valor.txt"] = _core.sha256_hex(b"3\n")
            esperado["regua.json"] = _core.sha256_hex(_core.regua_revisao(inicio, juiz["papel"]))
            self.assertEqual(juiz["entrada"], esperado)
            self.assertEqual(juiz["entrada_sha256"], _core.sha256_hex(_core.json_canonico(esperado)))
        fecho = _core.json_estrito((rodada / "1/fecho.json").read_bytes())
        critica, = revisao["criticas"]
        self.assertEqual(critica["porque"], fecho["gate"]["criterios"]["dobro"]["motivo"])
        self.assertEqual(critica["local"], {"ponteiro": "/criterios/dobro"})
        fim, _, _ = self.rodar("env", env=("HOME", "FAKE_SECRET"), codigo=3)
        artefato = Path(fim["saida"]) / "rodadas/1/artefato"
        self.assertFalse((artefato / "jim.json").exists())
        self.assertEqual((artefato / ".jim/contrato.json").read_bytes(),
                         (Path(fim["saida"]).parents[1] / "jim.json").read_bytes())

    def test_controle_alterado_sem_rejeicao_devolve_unknown(self):
        fim, (inicio, prova, revisao, segunda, ultima), _ = self.rodar(
            "gate_unknown", controles=[{"valor.txt": "02\n"}], env=("JIM_SAIDA",), codigo=2)
        fecho = _core.json_estrito((Path(fim["saida"]) / "rodadas/1/fecho.json").read_bytes())
        controle, = fecho["execucoes"][0]["controles_negativos"]
        self.assertTrue(controle["alterado"])
        self.assertEqual(controle["saida"], {"dobro": 4})
        self.assertEqual((prova["veredito"], revisao["juizes"], ultima["juizes"]), ("UNKNOWN", [], []))
        critica, = revisao["criticas"]
        self.assertEqual(critica["porque"], fecho["gate"]["criterios"]["dobro"]["motivo"])
        self.assertEqual((critica["criterio"], critica["bloqueante"], critica["tamanho"]), ("dobro", True, 3))
        self.conferir_feedback(fim, revisao, segunda, [{k: v for k, v in critica.items() if k != "papel"}])
        self.assertEqual((fim["rodada"], fim["motivo"]), (2, "sem_ganho"))

    def test_cadeia_v1_historica_permanece_verificavel(self):
        fim, eventos, _ = self.rodar("falha", codigo=3)
        self.assertEqual(eventos[0]["esquema"], "jim-loop/1.1")
        eventos = deepcopy(eventos)
        inicio, primeiro, revisao, segundo, ultima = eventos
        inicio["esquema"] = "jim-loop/1"
        completo = revisao["devolucao_sha256"]
        autor = segundo["loop"]["construtor"]
        autor["criticas_recebidas_sha256"] = completo
        manifesto = {
            "entrada.json": _core.sha256_hex(agentes.json_linha({"meta": inicio["meta"], "rodada": 2})),
            "contrato.json": inicio["contrato_sha256"],
            "criticas.json": completo,
            **{f"artefato/{p}": h for p, h in primeiro["loop"]["arquivos"].items()},
        }
        autor["entrada_sha256"] = _core.sha256_hex(_core.json_canonico(manifesto))
        dados = b""
        ancora = {"n": 0, "cabeca": _core.GENESE}
        for evento in eventos:
            linha = _core.proxima_linha(dados, evento, ancora)
            dados += linha["linha"]
            ancora = linha["ancora"]
        self.assertTrue(_core.verificar_cadeia(dados, ancora, loop=True)["integra"])

    def test_feedback_enxuto_ignora_identidade_e_texto_cortado(self):
        limite = "🐍" * 200
        longa = "é" * 200
        combinada = "e\u0301" * 100
        motivos_a = ["Z  detalhe \nmais\nlinhas", limite, "C  motivo \t\r\nsegunda", "Mesmo\ntexto A", "fim\n"]
        motivos_b = ["A início\noutra linha", longa + "🔍", "D \nsegunda", "Mesmo\ntexto B", combinada + "\r\nde novo"]
        esperados = [
            ("A início…", "Z  detalhe …"), (longa + "…", limite), ("C  motivo \t…", "D …"),
            ("Mesmo…", "Mesmo…"), (combinada + "…", "fim…"),
        ]
        criticas = [
            {"lado": "real", "criterio": "dobro", "local": {"arquivo": "sonda.py", "linha": 1},
             "bloqueante": True, "tamanho": 3, "indice": indice, "porque": porque}
            for indice, par in enumerate(esperados, 1) for porque in par
        ]
        motivos_novos = [motivo.split("\n", 1)[0] + "\nredação diferente" if "\n" in motivo else motivo
                         for motivo in motivos_a]
        motivos_b_novos = motivos_b.copy()
        motivos_b_novos[1] = longa + "a"
        anterior = None
        for variante, motivos, campo_perfil in (
            ("original", {"papel0": motivos_a, "papel1": motivos_b}, None),
            ("redação", {"papel0": motivos_novos, "papel1": motivos_b_novos}, None),
            ("papel", {"z-papel": motivos_a, "papel1": motivos_b}, ("juiz", "papel", "z-papel")),
            ("perfil", {"papel0": motivos_a, "papel1": motivos_b}, ("juiz", "perfil", "outro-perfil")),
        ):
            with self.subTest(variante=variante):
                with patch.dict(os.environ, {"JIM_MOTIVOS": agentes.json_linha(motivos).decode()}), \
                        patch(f"{__name__}.chamar", partial(chamar, relogio_fixo=True)):
                    fim, (_, _, revisao, fecho, ultima), _ = self.rodar(
                        "feedback", "feedback", n=2, env=("JIM_SAIDA",), env_juiz=("JIM_MOTIVOS",), codigo=3,
                        campo_perfil=campo_perfil,
                    )
                self.assertEqual((fim["rodada"], fim["motivo"], fim["veredito"]), (2, "sem_bloqueio", "UNPROVEN"))
                self.assertEqual((revisao["progresso"]["saldo"], ultima["progresso"]["ganho"]), (3, 3))
                self.assertEqual([(c["papel"], c["porque"]) for c in revisao["criticas"]],
                                 [(p, m) for p in sorted(motivos) for m in motivos[p]])
                recebido, pacote = self.conferir_feedback(fim, revisao, fecho, criticas)
                for juiz in revisao["juizes"]:
                    for k in ("id", "papel", "perfil"):
                        self.assertNotIn(juiz[k].encode(), recebido)
                        self.assertTrue(all(juiz[k] not in documento for documento in pacote.values()))
                if anterior is not None:
                    self.assertEqual((recebido, pacote), anterior)
                anterior = (recebido, pacote)

        pasta = Path(fim["saida"])
        ancora = fim["ancora_cadeia"]
        proc = chamar("cadeia", "verificar", str(pasta / "cadeia.jsonl"), "--loop", "--ancora",
                      f"{ancora['n']}:{ancora['cabeca']}")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        rodada = pasta / "rodadas/2"
        proc = chamar("verificar", "--fecho", str(rodada / "fecho.json"), "--contrato", ".jim/contrato.json",
                      "--contrato-sha256", revisao["contrato_sha256"], "--ancora", fim["fecho_sha256"],
                      raiz=rodada / "artefato")
        self.assertEqual(proc.returncode, 3, proc.stderr)
        self.assertEqual(_core.json_estrito(proc.stdout.encode())["veredito"], "UNPROVEN")

    def test_prova_usa_bytes_fixados_apos_sonda_trocar_contrato(self):
        fim, eventos, _ = self.rodar("troca_contrato", env=("JIM_SAIDA",), codigo=3)
        pasta = Path(fim["saida"]) / "rodadas/1"
        self.assertEqual((pasta / "artefato/.jim/contrato.json").read_bytes(), b"{}")
        contrato = _core.json_estrito((pasta / "fecho.json").read_bytes())["contrato"]
        self.assertEqual(contrato["sha256"], eventos[0]["contrato_sha256"])
        self.assertEqual(contrato["sha256_depois"], contrato["sha256"])

    @unittest.skipUnless(sys.platform == "linux" and Path("/proc/self/environ").is_file(), "exige /proc no Linux")
    def test_agente_nao_le_segredo_no_environ_do_jim(self):
        _, eventos, _ = self.rodar("proc_env", "proc_env", codigo=3)
        self.assertIsNone(eventos[-1]["juizes"][0]["erro"])

    @unittest.skipUnless(sys.platform == "linux" and Path("/proc/self/cmdline").is_file(),
                         "exige /proc no Linux")
    def test_b5_4_julgamento_oculta_argumentos_e_limita_copias_temporarias(self):
        with TemporaryDirectory(dir="/tmp") as pasta:
            temporarios = Path(pasta) / "temporarios"
            temporarios.mkdir()
            sinal = Path(pasta) / "juiz.pronto"

            def observar(*args, raiz):
                args = list(args)
                caminhos = []
                for opcao in ("--contrato", "--agentes", "--meta"):
                    i = args.index(opcao) + 1
                    args[i] = str(raiz / args[i])
                    caminhos.append(args[i])
                with subprocess.Popen([sys.executable, "-B", "-m", "jim.cli", *args], cwd=raiz,
                                      stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                      encoding="utf-8") as processo:
                    try:
                        limite = monotonic() + 5
                        while not sinal.exists() and processo.poll() is None and monotonic() < limite:
                            sleep(0.01)
                        self.assertTrue(sinal.exists(), "stub do juiz não iniciou")
                        pid, entrada = sinal.read_text().splitlines()
                        self.assertEqual(int(pid), processo.pid)
                        entrada = Path(entrada)
                        cmdline = Path(f"/proc/{pid}/cmdline").read_bytes()
                        self.assertTrue(cmdline)
                        with self.subTest(exposicao="argumentos"):
                            self.assertFalse(any(os.fsencode(caminho) in cmdline for caminho in caminhos))
                        diretorios = list(temporarios.glob("jim-*"))
                        self.assertIn(entrada.parent, diretorios)
                        copias = {p for d in diretorios for p in d.rglob("valor.txt")
                                  if p.is_file() and p.read_bytes() in (b"2\n", b"3\n")}
                        with self.subTest(exposicao="cópias"):
                            self.assertEqual(copias, {entrada / lado / "valor.txt" for lado in "AB"})
                        with self.subTest(exposicao="permissões"):
                            for diretorio in diretorios:
                                for caminho in [diretorio, *diretorio.rglob("*")]:
                                    if caminho.is_dir():
                                        self.assertEqual(caminho.stat().st_mode & 0o777, 0o700, caminho)
                    finally:
                        sinal.with_suffix(".liberado").touch()
                        stdout, stderr = processo.communicate(timeout=15)
                return subprocess.CompletedProcess(processo.args, processo.returncode, stdout, stderr)

            with patch.dict(os.environ, {"JIM_SINAL": str(sinal), "TMPDIR": str(temporarios)}), \
                    patch(f"{__name__}.chamar", observar):
                _, eventos, _ = self.rodar(juiz="observado", codigo=3, prazo=10,
                                          campo_perfil=("juiz", "env", ["JIM_MODO_JUIZ", "JIM_SINAL"]))
            self.assertIsNone(eventos[-1]["juizes"][0]["erro"])

    def test_sonda_e_controle_nao_herdam_segredo(self):
        fim, eventos, dados = self.rodar("sonda_env", "sonda_env", codigo=3)
        pasta = Path(fim["saida"]) / "rodadas/1"
        fecho = (pasta / "fecho.json").read_bytes()
        principal, = _core.json_estrito(fecho)["execucoes"]
        controle, = principal["controles_negativos"]
        for execucao in (principal, controle):
            self.assertIn("FAKE_SECRET=ausente\n", execucao["stdout"])
        artefato = (p.read_bytes() for p in (pasta / "artefato").rglob("*") if p.is_file())
        for conteudo in (fecho, dados, *artefato):
            self.assertNotIn(b"segredo-de-teste", conteudo)
        self.assertIsNone(eventos[-1]["juizes"][0]["erro"])

    def test_globs_recusam_contrato_e_config(self):
        for glob, opcao in (("jim.json", "--contrato"), ("agentes.*", "--agentes")):
            with self.subTest(glob=glob):
                processo = self.rodar(globs=(glob,), codigo=4)
                self.assertIn(f"globs do contrato incluem o arquivo de {opcao}", processo.stderr)

    def test_perfis_e_papeis_com_espaco(self):
        for campo in (("construtor", "perfil", " autor"), ("juiz", "perfil", "juiz "),
                      ("juiz", "papel", "papel\t")):
            with self.subTest(campo=campo):
                self.assertIn("J-L3", self.rodar(campo_perfil=campo, codigo=4).stderr)

    def test_perfis_e_papeis_duplicados_com_caixa_diferente(self):
        for campo in (("juiz", "perfil", "AUTOR"), ("juiz", "perfil", "JUIZ1"), ("juiz", "papel", "PAPEL1")):
            with self.subTest(campo=campo):
                self.assertIn("J-L3", self.rodar(n=2, campo_perfil=campo, codigo=4).stderr)

    def test_saida_na_raiz_so_em_jim(self):
        for saida in ("saida", ".jim/../saida"):
            with self.subTest(saida=saida):
                self.assertIn("J-L4: --saida dentro da raiz", self.rodar(saida=saida, codigo=4).stderr)
        with TemporaryDirectory() as pasta:
            externa = str(Path(pasta) / "saida")
            fim, _, _ = self.rodar(saida=externa, codigo=3)
            self.assertEqual(fim["saida"], externa)

    def test_argv_exige_entrada_e_saida(self):
        for funcao, argv in (("construtor", ["/stub"]), ("juiz", ["/stub", "{entrada}"]),
                             ("juiz", ["/stub", "{saida}"])):
            with self.subTest(funcao=funcao, argv=argv):
                self.assertIn("J-L3: perfil, papel, argv",
                              self.rodar(campo_perfil=(funcao, "argv", argv), codigo=4).stderr)

    def test_ultimo_juiz_nao_adultera_publicados(self):
        for alvo, erro in (("fecho", "J-L2: fecho publicado"), ("artefato", "J-L4: artefato publicado"),
                           ("extra", "J-L4: artefato publicado")):
            with self.subTest(alvo=alvo):
                processo = self.rodar(juiz=f"adultera_{alvo}", codigo=4,
                                      campo_perfil=("juiz", "env", ["JIM_MODO_JUIZ", "JIM_SAIDA"]))
                self.assertIn(erro, processo.stderr)
                self.assertEqual(processo.stdout, "")

    def test_regua_severa_trata_texto_dos_lados_como_dado(self):
        _, eventos, _ = self.rodar(juiz="regua", codigo=3)
        self.assertIsNone(eventos[-1]["juizes"][0]["erro"])

    def test_critica_de_arquivo_binario_invalida_o_juiz(self):
        for modo in ("nao_utf8", "binario"):
            with self.subTest(modo=modo):
                fim, eventos, _ = self.rodar(modo, "critica_binario", codigo=2)
                self.assertEqual(fim["motivo"], "revisao_inconclusiva")
                self.assertEqual(eventos[-1]["juizes"][0]["erro"], "protocolo")

    def test_critica_precisa_apontar_para_inventario_ou_regua(self):
        for modo in ("arquivo_reservado", "arquivo_travessia", "ponteiro_ausente"):
            with self.subTest(modo=modo):
                fim, eventos, _ = self.rodar(juiz=modo, codigo=2)
                self.assertEqual(fim["motivo"], "revisao_inconclusiva")
                self.assertEqual(eventos[-1]["juizes"][0]["erro"], "protocolo")
        _, eventos, _ = self.rodar(juiz="ponteiro", codigo=3)
        self.assertEqual(eventos[-1]["criticas"][0]["local"], {"ponteiro": "/criterios/dobro/esperado/dobro"})

    def test_parada_e_criticas_ordenadas(self):
        for construtor, juiz, orcamento, rodadas, motivo, veredito, saldo, ganho in (
            ("normal", "bloqueio", 1, 1, "orcamento", "UNKNOWN", 3, None),
            ("normal", "bloqueio", 4, 2, "sem_ganho", "UNKNOWN", 3, 0),
            ("inédito", "bloqueio", 4, 2, "sem_ganho", "UNKNOWN", 3, 0),
            ("melhora", "melhora", 4, 2, "sem_bloqueio", "UNPROVEN", 0, 3),
            ("normal", "veto", 1, 1, "orcamento", "UNKNOWN", 3, None),
            ("normal", "misto", 1, 1, "orcamento", "UNKNOWN", 3, None),
            ("normal", "misto", 4, 1, "revisao_inconclusiva", "UNKNOWN", 3, None),
        ):
            with self.subTest(construtor=construtor, juiz=juiz, motivo=motivo):
                n = {"misto": 2, "melhora": 3}.get(juiz, 1)
                fim, eventos, _ = self.rodar(construtor, juiz, n=n, orcamento=orcamento)
                p = eventos[-1]["progresso"]
                self.assertEqual((fim["rodada"], fim["motivo"], fim["veredito"], p["saldo"], p["ganho"]),
                                 (rodadas, motivo, veredito, saldo, ganho))

    def test_recusas_e_controle_identico(self):
        for modo in ("pass", "duplicado", "resumo", "timeout", "grande"):
            with self.subTest(modo=modo):
                fim, eventos, _ = self.rodar(juiz=modo, codigo=2)
                self.assertEqual(fim["motivo"], "revisao_inconclusiva")
                self.assertIsNotNone(eventos[-1]["juizes"][0]["erro"])
        fim, eventos, _ = self.rodar(controles=[{"valor.txt": "2\n"}], codigo=2)
        self.assertEqual(fim["motivo"], "sem_ganho")
        self.assertEqual(eventos[-1]["juizes"], [])
        self.assertEqual(eventos[-1]["veredito_combinado"], "UNKNOWN")
        _, eventos, _ = self.rodar(controles=[{"valor.txt": "3\n"}, {"valor.txt": "4\n"}], controle="dobro:2", codigo=3)
        self.assertEqual(len(eventos[-1]["juizes"]), 1)
        juiz, = eventos[-1]["juizes"]
        self.assertIsNone(juiz["erro"])
        variante = "B" if juiz["gabarito"] == "A" else "A"
        self.assertEqual(juiz["entrada"][f"{variante}/valor.txt"], _core.sha256_hex(b"4\n"))
        self.assertIn("J-L4", self.rodar("link", codigo=4).stderr)

    def test_controle_identico_pula_lote(self):
        fim, eventos, _ = self.rodar(n=3, controles=[{"valor.txt": "2\n"}], codigo=2)
        self.assertEqual([evento["tipo"] for evento in eventos],
                         ["loop", "fecho", "revisao", "fecho", "revisao"])
        self.assertEqual(fim["motivo"], "sem_ganho")
        for evento in eventos[2::2]:
            self.assertEqual((evento["juizes"], evento["veredito_combinado"]), ([], "UNKNOWN"))

        # O gate normalmente detecta este caso antes de chegar ao lote.
        with TemporaryDirectory() as pasta, patch("jim.agentes.ThreadPoolExecutor") as pool:
            artefato = Path(pasta)
            (artefato / "valor.txt").write_bytes(b"2\n")
            inventario = agentes.medir(artefato, ["valor.txt"])
            self.assertEqual(agentes.julgar_lote([{}, {}, {}], {}, artefato, inventario,
                                                {"valor.txt": "2\n"}), [])
            pool.assert_not_called()

    @unittest.skipUnless(sys.platform == "linux" and Path("/proc/thread-self/children").is_file(),
                         "exige lista de filhos do /proc no Linux")
    def test_juizes_paralelos_preservam_ordem_isolamento_e_erros(self):
        codigo = dedent("""
            import json, os, sys
            from pathlib import Path
            from time import monotonic, sleep
            from jim import _core, agentes, cli
            pasta = Path(os.environ["JIM_SINAL"])
            preparar = _core.preparar_revisao
            recolher = agentes.recolher_descendentes

            def recolher_com_escrita():
                try:
                    if os.environ["JIM_MODO_JUIZ"] == "paralelo" and not (pasta / "gravar").exists():
                        dados = [json.loads(m.read_text()) for m in pasta.glob("papel*.json")]
                        if dados:
                            assert len(dados) == 3
                            for juiz in dados:
                                assert not Path("/proc", str(juiz["pid"])).exists()
                                assert Path(juiz["entrada"]).is_dir()
                                assert Path(juiz["tmpdir"]).is_dir()
                            (pasta / "gravar").touch()
                            limite = monotonic() + 3
                            while not all((Path(j["tmpdir"]) / "apos-saida-0").is_file() for j in dados):
                                assert monotonic() < limite, "descendente não escreveu após a saída do juiz"
                                sleep(0.01)
                finally:
                    recolher()

            def conferir(*args):
                marcadores = pasta.glob("papel*.json")
                for marcador in marcadores:
                    dados = json.loads(marcador.read_text())
                    assert not Path("/proc", str(dados["filho"])).exists()
                return preparar(*args)

            _core.preparar_revisao = conferir
            agentes.recolher_descendentes = recolher_com_escrita
            sys.exit(cli.main())
        """)

        def chamar_com_inspecao(*args, raiz):
            return subprocess.run([sys.executable, "-B", "-c", codigo, *args], cwd=raiz,
                                  capture_output=True, encoding="utf-8", timeout=15)

        for erro in (None, "timeout", "exit", "protocolo"):
            with self.subTest(erro=erro), TemporaryDirectory() as pasta, \
                    patch.dict(os.environ, {"JIM_SINAL": pasta}), \
                    patch(f"{__name__}.chamar", chamar_com_inspecao):
                try:
                    _, eventos, _ = self.rodar(juiz=f"paralelo_{erro}" if erro else "paralelo",
                                               n=3, codigo=2 if erro else 3, prazo=5, env_juiz=("JIM_SINAL",),
                                               campo_perfil=("juiz", "prazo_s", 2) if erro == "timeout" else None)
                    self.assertEqual([(j["papel"], j["erro"]) for j in eventos[-1]["juizes"]],
                                     [("papel0", erro), ("papel1", None), ("papel2", None)])
                finally:
                    marcadores = [_core.json_estrito(p.read_bytes()) for p in Path(pasta).glob("papel*.json")]
                    self.conferir_recolhimento([m["filho"] for m in marcadores])
                for chave, prefixo in (("entrada", "jim-juiz-"), ("home", "jim-env-")):
                    diretorios = {Path(m[chave]).parent for m in marcadores}
                    self.assertEqual(len(diretorios), 3)
                    self.assertTrue(all(d.name.startswith(prefixo) for d in diretorios))
                    self.assertTrue(all(not d.exists() for d in diretorios))

    def test_excecao_de_juiz_propaga_apos_encerrar_irmao(self):
        for falha in range(3):
            with self.subTest(falha=falha):
                iniciados = Barrier(3, timeout=3)
                encerrados = [Event() for _ in range(3)]
                erro = RuntimeError("falha do juiz")

                def julgar(perfil, *_args, cancelar, **_kwargs):
                    iniciados.wait()
                    if perfil == falha:
                        raise erro
                    limite = monotonic() + 2
                    while monotonic() < limite:
                        if cancelar():
                            encerrados[perfil].set()
                            return
                        sleep(0.01)

                def recolher():
                    self.assertTrue(all(e.is_set() for i, e in enumerate(encerrados) if i != falha))

                alteracoes = {"valor.txt": "3\n"}
                with patch.object(agentes, "julgar", julgar), \
                        patch.object(agentes, "recolher_descendentes", side_effect=recolher) as coleta:
                    with self.assertRaises(RuntimeError) as capturado:
                        agentes.julgar_lote(range(3), {}, None, {}, alteracoes)
                coleta.assert_called_once_with()
                self.assertIs(capturado.exception, erro)

    @unittest.skipUnless(sys.platform == "linux" and Path("/proc/thread-self/children").is_file(),
                         "exige lista de filhos do /proc no Linux")
    def test_excecao_cancela_juiz_em_execucao_e_recolhe_descendente(self):
        juiz = dedent("""
            import os, subprocess, sys
            from pathlib import Path
            from time import sleep

            filho = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"],
                                     start_new_session=True)
            marcador = Path(sys.argv[1])
            temporario = marcador.with_suffix(".tmp")
            temporario.write_text(f"{os.getpid()} {filho.pid}")
            temporario.replace(marcador)
            sleep(30)
        """)
        lote = dedent("""
            import sys
            from pathlib import Path
            from time import monotonic, sleep
            from jim import agentes

            agentes.proteger_loop()
            marcador = Path(sys.argv[1])
            perfil = {"argv": [sys.executable, "-c", sys.argv[2], str(marcador)], "prazo_s": 20, "env": []}
            falha = RuntimeError("falha no outro juiz")

            def julgar(numero, *_args, cancelar, pasta_lote):
                if numero == 1:
                    return agentes.lancar(perfil, marcador.parent, marcador.parent,
                                          cancelar=cancelar, pasta_lote=pasta_lote)
                limite = monotonic() + 5
                while not marcador.exists():
                    assert monotonic() < limite, "irmão não iniciou"
                    sleep(0.01)
                raise falha

            agentes.julgar = julgar
            try:
                agentes.julgar_lote([0, 1], {}, None, {}, {"dados": "novo"})
            except RuntimeError as erro:
                assert erro is falha
                for pid in marcador.read_text().split():
                    assert not Path("/proc", pid).exists(), f"processo {pid} ainda existe"
            else:
                raise AssertionError("a falha não propagou")
        """)
        with TemporaryDirectory() as pasta:
            marcador = Path(pasta) / "pids"
            processo = subprocess.run([sys.executable, "-B", "-c", lote, str(marcador), juiz],
                                       capture_output=True, encoding="utf-8", timeout=10)
        self.assertEqual(processo.returncode, 0, processo.stderr)

    @unittest.skipUnless(sys.platform == "linux" and Path("/proc/thread-self/children").is_file(),
                         "exige lista de filhos do /proc no Linux")
    def test_sinais_interrompem_lote_e_recolhem_descendentes(self):
        for sinal in (signal.SIGTERM, signal.SIGHUP):
            with self.subTest(sinal=sinal.name), TemporaryDirectory() as pasta:
                def interromper(*args, raiz):
                    with subprocess.Popen([sys.executable, "-B", "-c", INICIAR_COM_SINAIS_PADRAO, *args],
                                          cwd=raiz, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                          encoding="utf-8") as processo:
                        try:
                            limite = monotonic() + 5
                            while processo.poll() is None and monotonic() < limite:
                                if len(list(Path(pasta).glob("papel*.json"))) == 3:
                                    break
                                sleep(0.01)
                            self.assertEqual(len(list(Path(pasta).glob("papel*.json"))), 3)
                            processo.send_signal(sinal)
                            stdout, stderr = processo.communicate(timeout=5)
                        finally:
                            if processo.poll() is None:
                                processo.kill()
                        return subprocess.CompletedProcess(processo.args, processo.returncode, stdout, stderr)

                with patch.dict(os.environ, {"JIM_SINAL": pasta}), patch(f"{__name__}.chamar", interromper):
                    try:
                        processo = self.rodar(juiz="paralelo_sinal", n=3, prazo=30,
                                              env_juiz=("JIM_SINAL",), codigo=4)
                    finally:
                        marcadores = [_core.json_estrito(p.read_bytes()) for p in Path(pasta).glob("papel*.json")]
                        self.conferir_recolhimento([m[chave] for m in marcadores for chave in ("pid", "filho")])
                self.assertEqual(processo.stderr, f"J-L3: jim loop interrompido por {sinal.name}\n")
                for juiz in marcadores:
                    self.assertFalse(Path(juiz["entrada"]).parent.exists())
                    self.assertFalse(Path(juiz["home"]).parent.exists())

    def test_ajuda_loop_com_stdout_falhando(self):
        self.assertEqual(chamar("loop", "--help").returncode, 4)
        with open("/dev/full", "wb") as cheio:
            processo = subprocess.run([sys.executable, "-B", "-m", "jim.cli", "loop", "--help"],
                                      stdout=cheio, stderr=subprocess.PIPE, timeout=15)
        self.assertEqual(processo.returncode, 4, processo.stderr)

    def test_prazo_recolhe_descendente_do_construtor(self):
        with TemporaryDirectory() as pasta:
            sinal = Path(pasta) / "descendente"
            with patch.dict(os.environ, {"JIM_SINAL": str(sinal)}):
                self.assertIn("J-L3", self.rodar("descendente", env=("JIM_SINAL",), codigo=4).stderr)
            sleep(0.6)
            self.assertFalse(sinal.exists())

    @unittest.skipUnless(sys.platform == "linux" and Path("/proc/thread-self/children").is_file(),
                         "exige lista de filhos do /proc no Linux")
    def test_recolhe_descendentes_de_outra_sessao_ao_sair_ou_expirar(self):
        for modo in ("setsid", "setsid_timeout"):
            with self.subTest(modo=modo), TemporaryDirectory() as pasta:
                sinal = Path(pasta) / "escreveu"
                with patch.dict(os.environ, {"JIM_SINAL": str(sinal)}):
                    if modo == "setsid":
                        # A crítica bloqueante preservada limita o veredito a UNKNOWN.
                        fim, eventos, _ = self.rodar(modo, "bloqueio", env=("JIM_SINAL",), orcamento=1, codigo=2)
                        self.assertEqual((fim["motivo"], eventos[-1]["progresso"]["saldo"]), ("orcamento", 3))
                        self.assertIsNone(eventos[-1]["juizes"][0]["erro"])
                    else:
                        self.assertIn("J-L3", self.rodar(modo, env=("JIM_SINAL",), codigo=4).stderr)
                pid = sinal.with_suffix(".pid").read_text()
                self.assertFalse(Path("/proc", pid).exists(), "descendente ainda vivo ou zumbi")
                self.assertFalse(sinal.exists())

    @unittest.skipUnless(sys.platform == "linux" and Path("/proc/thread-self/children").is_file(),
                         "exige lista de filhos do /proc no Linux")
    def test_listar_filhos_repete_leitura_apos_saida_de_thread(self):
        tarefas = Path("/proc/self/task")
        principal = tarefas / str(get_native_id())
        ler, listar = Path.read_bytes, Path.iterdir

        def lancar():
            return subprocess.Popen([sys.executable, "-c", "import sys; sys.stdin.read()"], stdin=subprocess.PIPE)

        def listar_principal_primeiro(pasta):
            if pasta == tarefas:
                return iter(sorted(listar(pasta), key=lambda tarefa: tarefa != principal))
            return listar(pasta)

        with ThreadPoolExecutor(max_workers=1) as pool, lancar() as filho_principal:
            tid, filho = pool.submit(lambda: (get_native_id(), lancar())).result()
            with filho:
                trabalhadora = tarefas / str(tid)

                def ler_com_saida(caminho):
                    dados = ler(caminho)
                    if caminho == principal / "children" and trabalhadora.exists():
                        pool.shutdown()
                        limite = monotonic() + 3
                        while trabalhadora.exists():
                            self.assertLess(monotonic(), limite, "thread ainda visível em /proc")
                            sleep(0.01)
                    return dados

                with patch.object(Path, "iterdir", listar_principal_primeiro), \
                        patch.object(Path, "read_bytes", ler_com_saida), \
                        patch.object(agentes, "sleep", wraps=sleep) as pausa:
                    self.assertEqual(agentes.listar_filhos(), {filho_principal.pid, filho.pid})
                    pausa.assert_called()

    @unittest.skipUnless(sys.platform == "linux" and Path("/proc/thread-self/children").is_file(),
                         "exige lista de filhos do /proc no Linux")
    def test_recolhimento_poupa_filhos_anteriores_ao_loop(self):
        codigo = """
from concurrent.futures import ThreadPoolExecutor
from subprocess import PIPE, Popen
import sys
from jim import agentes, cli
with ThreadPoolExecutor(max_workers=1) as pool:
    vivo = pool.submit(Popen, [sys.executable, "-c", "input()"], stdin=PIPE).result()
    findo = Popen([sys.executable, "-c", "raise SystemExit(7)"])
    try:
        assert {vivo.pid, findo.pid} <= agentes.listar_filhos()
        codigo = cli.main()
        assert vivo.poll() is None, "filho anterior morto"
    finally:
        vivo.communicate(b"\\n")
        assert (vivo.returncode, findo.wait()) == (0, 7), "estado de saída perdido"
sys.exit(codigo)
"""

        def chamar_com_filhos(*args, raiz):
            return subprocess.run([sys.executable, "-B", "-c", codigo, *args], cwd=raiz,
                                  capture_output=True, encoding="utf-8", timeout=15)

        with TemporaryDirectory() as pasta:
            sinal = Path(pasta) / "escreveu"
            with patch.dict(os.environ, {"JIM_SINAL": str(sinal)}), \
                    patch(f"{__name__}.chamar", chamar_com_filhos):
                self.rodar("setsid", env=("JIM_SINAL",), codigo=3)
            self.assertFalse(Path("/proc", sinal.with_suffix(".pid").read_text()).exists())
            self.assertFalse(sinal.exists())

    @unittest.skipUnless(sys.platform == "linux" and Path("/proc/thread-self/children").is_file(),
                         "exige lista de filhos do /proc no Linux")
    def test_recolhe_descendentes_da_sonda_antes_do_juiz(self):
        with TemporaryDirectory() as pasta:
            with patch.dict(os.environ, {"JIM_SINAL": str(Path(pasta) / "pids")}):
                _, eventos, _ = self.rodar("setsid_sonda", "setsid_sonda", env=("JIM_SINAL",), prazo=30,
                                           campo_perfil=("juiz", "env", ["JIM_MODO_JUIZ", "JIM_SINAL"]), codigo=3)
            self.assertIsNone(eventos[-1]["juizes"][0]["erro"])

    def conferir_recolhimento(self, pids, sinal=None):
        restantes = [pid for pid in pids if Path("/proc", str(pid)).exists()]
        try:
            if sinal is not None:
                sleep(1.5)
            self.assertEqual((restantes, sinal is not None and sinal.exists()), ([], False))
        finally:
            for pid in restantes:
                with suppress(ProcessLookupError):
                    os.kill(pid, signal.SIGKILL)

    @unittest.skipUnless(sys.platform == "linux" and Path("/proc/thread-self/children").is_file(),
                         "exige lista de filhos do /proc no Linux")
    def test_b5_2_sonda_nao_utf8_recolhe_descendente(self):
        with TemporaryDirectory() as pasta:
            pid = Path(pasta) / "sonda.pid"
            sonda = SONDA + f"""
import subprocess, sys
if valor == 2:
    filho = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             start_new_session=True)
    Path({str(pid)!r}).write_text(str(filho.pid))
    sys.stdout.buffer.write(b"\\xff")
"""
            with patch(f"{__name__}.preparar", partial(preparar, sonda=sonda)):
                processo = self.rodar(codigo=4)
            self.conferir_recolhimento([int(pid.read_text())])
            self.assertIn("R-5.16: UTF-8 inválido", processo.stderr)

    @unittest.skipUnless(sys.platform == "linux" and Path("/proc/thread-self/children").is_file(),
                         "exige lista de filhos do /proc no Linux")
    def test_b5_2_sigterm_e_sighup_recolhem_descendentes_do_construtor(self):
        for interrupcao in (signal.SIGTERM, signal.SIGHUP):
            with self.subTest(sinal=interrupcao.name), TemporaryDirectory() as pasta:
                sinal = Path(pasta) / "escreveu"
                arquivo_pids = sinal.with_suffix(".pid")

                def interromper(*args, raiz):
                    with subprocess.Popen([sys.executable, "-B", "-c", INICIAR_COM_SINAIS_PADRAO, *args], cwd=raiz,
                                          stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                          encoding="utf-8") as processo:
                        try:
                            limite = monotonic() + 5
                            while not arquivo_pids.exists() and processo.poll() is None and monotonic() < limite:
                                sleep(0.01)
                            self.assertTrue(arquivo_pids.exists(), "stub não iniciou seus processos")
                            pids = list(map(int, arquivo_pids.read_text().split()))
                            processo.send_signal(interrupcao)
                            stdout, stderr = processo.communicate(timeout=5)
                        finally:
                            if processo.poll() is None:
                                processo.kill()
                    self.conferir_recolhimento(pids, sinal)
                    return subprocess.CompletedProcess(processo.args, processo.returncode, stdout, stderr)

                with patch.dict(os.environ, {"JIM_SINAL": str(sinal)}), \
                        patch(f"{__name__}.chamar", interromper):
                    processo = self.rodar("descendente", env=("JIM_SINAL",), prazo=30, codigo=4)
                self.assertEqual(processo.stderr, f"J-L3: jim loop interrompido por {interrupcao.name}\n")

    def rodar_sonda_nos_tres_comandos(self, sonda):
        preparar_candidato = preparar

        def preparar_sonda(raiz, contrato):
            criterio = contrato["criterios"]["dobro"]
            # O gate avalia o dobro. A reprodução também compara os campos de ambiente.
            del criterio["esperado"]
            criterio["regra"] = "todos_aprovados"
            preparar_candidato(raiz, contrato, sonda)

        with patch(f"{__name__}.preparar", preparar_sonda):
            fim, _, _ = self.rodar(codigo=3)
        saida = Path(fim["saida"])
        rodada = saida / "rodadas/1"
        artefato = rodada / "artefato"
        fecho_loop = rodada / "fecho.json"
        confiavel = saida.parents[1] / "jim.json"
        verificar = chamar("verificar", "--fecho", str(fecho_loop), "--contrato", str(confiavel),
                           "--contrato-sha256", _core.sha256_hex(confiavel.read_bytes()),
                           "--ancora", fim["fecho_sha256"], "--reproduzir", raiz=artefato)
        with self.subTest(comando="verificar"):
            self.assertEqual(verificar.returncode, 0, verificar.stderr)
            self.assertEqual(_core.json_estrito(verificar.stdout.encode())["veredito"], "PASS")
            self.assertNotIn("J-P4", verificar.stdout + verificar.stderr)

        provar = chamar("provar", "--contrato", ".jim/contrato.json", raiz=artefato)
        with self.subTest(comando="provar"):
            self.assertEqual(provar.returncode, 3, provar.stderr)
        return {"loop": fecho_loop, "provar": artefato / ".jim/fecho.json"}

    def test_b6_3_path_coerente_em_loop_provar_e_verificar(self):
        with TemporaryDirectory() as pasta:
            python = Path(pasta) / "python3"
            python.symlink_to(sys.executable)
            sonda = dedent('''\
                import json
                from pathlib import Path
                import shutil

                valor = int(Path("valor.txt").read_text())
                print(json.dumps({"casos": 1, "aprovados": int(valor * 2 == 4),
                                  "falhas": [] if valor * 2 == 4 else ["dobro diferente de 4"],
                                  "python3": shutil.which("python3")}))
                ''')
            with patch.dict(os.environ, {"PATH": pasta}):
                fechos = self.rodar_sonda_nos_tres_comandos(sonda)
            for comando, fecho in fechos.items():
                with self.subTest(comando=comando):
                    principal, = _core.json_estrito(fecho.read_bytes())["execucoes"]
                    controle, = principal["controles_negativos"]
                    for execucao in (principal, controle):
                        self.assertEqual(_core.json_estrito(execucao["stdout"].encode())["python3"], str(python))

    def test_b6_3_lc_segredo_nao_chega_as_sondas(self):
        with TemporaryDirectory() as pasta:
            rastro = Path(pasta) / "streams.jsonl"
            sonda = dedent(f'''\
                import json
                import os
                from pathlib import Path
                import sys

                valor = int(Path("valor.txt").read_text())
                segredo = os.getenv("LC_SEGREDO")
                stdout = json.dumps({{"casos": 1, "aprovados": int(valor * 2 == 4),
                                     "falhas": [] if valor * 2 == 4 else ["dobro diferente de 4"],
                                     "segredo": segredo}}) + "\\n"
                stderr = segredo + "\\n" if segredo is not None and valor == 2 else ""
                sys.stdout.write(stdout)
                sys.stderr.write(stderr)
                with Path({str(rastro)!r}).open("a", encoding="utf-8") as arquivo:
                    print(json.dumps([stdout, stderr]), file=arquivo)
                ''')
            with patch.dict(os.environ, {"LC_SEGREDO": "valor"}):
                fechos = self.rodar_sonda_nos_tres_comandos(sonda)
            for comando, fecho in fechos.items():
                with self.subTest(comando=comando, origem="fecho"):
                    principal, = _core.json_estrito(fecho.read_bytes())["execucoes"]
                    controle, = principal["controles_negativos"]
                    for execucao in (principal, controle):
                        self.assertEqual(execucao["stderr"], "")
                        self.assertIsNone(_core.json_estrito(execucao["stdout"].encode())["segredo"])

            obs = rastro.read_bytes().splitlines()
            self.assertEqual(len(obs), 8)
            for comando, indice in (("loop", 0), ("verificar 1", 2), ("verificar 2", 4), ("provar", 6)):
                with self.subTest(comando=comando, origem="streams"):
                    for linha in obs[indice:indice + 2]:
                        stdout, stderr = _core.json_estrito(linha)
                        self.assertEqual(stderr, "")
                        self.assertIsNone(_core.json_estrito(stdout.encode())["segredo"])

    @unittest.skipUnless(Path("/dev/full").exists(), "exige /dev/full")
    def test_b6_3_sigterm_com_stderr_indisponivel_sai_4(self):
        with TemporaryDirectory() as pasta:
            sinal = Path(pasta) / "escreveu"
            arquivo_pids = sinal.with_suffix(".pid")

            def interromper(*args, raiz):
                with open("/dev/full", "wb") as stderr, \
                        subprocess.Popen([sys.executable, "-B", "-c", INICIAR_COM_SINAIS_PADRAO, *args],
                                         cwd=raiz, stdout=subprocess.PIPE, stderr=stderr,
                                         encoding="utf-8") as processo:
                    try:
                        limite = monotonic() + 5
                        while not arquivo_pids.exists() and processo.poll() is None and monotonic() < limite:
                            sleep(0.01)
                        self.assertTrue(arquivo_pids.exists(), "stub não iniciou seus processos")
                        pids = list(map(int, arquivo_pids.read_text().split()))
                        processo.send_signal(signal.SIGTERM)
                        stdout, _ = processo.communicate(timeout=5)
                    finally:
                        if processo.poll() is None:
                            processo.kill()
                self.conferir_recolhimento(pids)
                return subprocess.CompletedProcess(processo.args, processo.returncode, stdout, None)

            with patch.dict(os.environ, {"JIM_SINAL": str(sinal)}), \
                    patch(f"{__name__}.chamar", interromper):
                processo = self.rodar("descendente", env=("JIM_SINAL",), prazo=30, codigo=4)
            self.assertEqual(processo.stdout, "")

    @unittest.skipUnless(hasattr(signal, "SIGHUP"), "exige SIGHUP")
    def test_b6_1_nohup_preserva_sighup_ignorado(self):
        iniciar_com_sighup_ignorado = (
            "import os, signal, sys\n"
            "signal.signal(signal.SIGHUP, signal.SIG_IGN)\n"
            "os.execv(sys.executable, [sys.executable, '-B', '-m', 'jim.cli', *sys.argv[1:]])"
        )
        with TemporaryDirectory() as pasta:
            sinal = Path(pasta) / "escreveu"
            arquivo_pids = sinal.with_suffix(".pid")

            def enviar_sighup(*args, raiz):
                with subprocess.Popen([sys.executable, "-B", "-c", iniciar_com_sighup_ignorado, *args], cwd=raiz,
                                      stdout=subprocess.PIPE, stderr=subprocess.PIPE, encoding="utf-8") as processo:
                    try:
                        limite = monotonic() + 5
                        while not arquivo_pids.exists() and processo.poll() is None and monotonic() < limite:
                            sleep(0.01)
                        self.assertTrue(arquivo_pids.exists(), "stub não iniciou seus processos")
                        self.assertIsNone(processo.poll(), "loop terminou antes do SIGHUP")
                        processo.send_signal(signal.SIGHUP)
                        stdout, stderr = processo.communicate(timeout=10)
                    finally:
                        if processo.poll() is None:
                            processo.kill()
                return subprocess.CompletedProcess(processo.args, processo.returncode, stdout, stderr)

            with patch.dict(os.environ, {"JIM_SINAL": str(sinal)}), \
                    patch(f"{__name__}.chamar", enviar_sighup):
                fim, eventos, _ = self.rodar("descendente", env=("JIM_SINAL",), prazo=30, codigo=3)
        self.assertEqual(fim["veredito"], "UNPROVEN")
        self.assertEqual([evento["tipo"] for evento in eventos], ["loop", "fecho", "revisao"])

    def test_cadeia_verificar_loop_exige_genese_e_revisao_terminal(self):
        fim, (inicio, *_), dados = self.rodar("melhora", "melhora", codigo=3)
        arquivo = Path(fim["saida"]) / "cadeia.jsonl"
        ancora = fim["ancora_cadeia"]
        opcoes = ("--ancora", f"{ancora['n']}:{ancora['cabeca']}")
        self.assertEqual(chamar("cadeia", "verificar", str(arquivo), "--loop", *opcoes).returncode, 0)
        legado = _core.proxima_linha(b"", {"tipo": "fecho"})["linha"]
        legado += _core.proxima_linha(legado, inicio)["linha"]
        arquivo.write_bytes(legado)
        self.assertEqual(chamar("cadeia", "verificar", str(arquivo)).returncode, 3)
        linhas = dados.splitlines(keepends=True)
        for invalido in (b"", legado, *[b"".join(linhas[:i]) for i in (1, 2, 3)]):
            with self.subTest(linhas=invalido.count(b"\n")):
                arquivo.write_bytes(invalido)
                proc = chamar("cadeia", "verificar", str(arquivo), "--loop")
                self.assertEqual(proc.returncode, 1)
                self.assertIn("J-L1", proc.stderr)

    def test_recusa_cadeia_refeita_e_append(self):
        _, eventos, dados = self.rodar("melhora", "melhora", n=3)
        inicio, primeiro_fecho, revisao = eventos[:3]
        hash_completo = revisao["devolucao_sha256"]
        manifesto_com_feedback_completo = {
            "entrada.json": _core.sha256_hex(agentes.json_linha({"meta": inicio["meta"], "rodada": 2})),
            "contrato.json": inicio["contrato_sha256"],
            "criticas.json": hash_completo,
            **{f"artefato/{p}": h for p, h in primeiro_fecho["loop"]["arquivos"].items()},
        }
        linhas = dados.splitlines(keepends=True)
        for indice, evento in enumerate(eventos):
            with self.assertRaisesRegex(_core.EntradaInvalida, "âncora anterior"):
                _core.proxima_linha(b"".join(linhas[:indice]), evento)
        for indice, alvo, chave, valor, codigo in (
            (2, "juiz", "id", eventos[1]["loop"]["construtor"]["id"], "J-L3"),
            (2, "juiz", "papel", eventos[2]["juizes"][1]["papel"], "J-L3"),
            (2, "juiz", "gabarito", {"A": "B", "B": "A"}[eventos[2]["juizes"][0]["gabarito"]], "J-L4"),
            (2, "juiz", "veredito", "PASS", "J-L5"),
            (2, "revisao", "criticas", [], "J-L6"),
            (2, "revisao", "progresso", {}, "J-L7"),
            (3, "autor", "criticas_recebidas_sha256", None, "J-L6"),
            (3, "autor", "criticas_recebidas_sha256", hash_completo, "J-L6"),
            (3, "autor", "entrada_sha256",
             _core.sha256_hex(_core.json_canonico(manifesto_com_feedback_completo)), "J-L4"),
        ):
            with self.subTest(chave=chave):
                evento = deepcopy(eventos[indice])
                registro = {"juiz": lambda: evento["juizes"][0], "revisao": lambda: evento,
                            "autor": lambda: evento["loop"]["construtor"]}[alvo]()
                registro[chave] = valor
                prefixo = b"".join(linhas[:indice])
                cabeca = _core.sha256_hex(linhas[indice - 1][:-1])
                with self.assertRaisesRegex(_core.EntradaInvalida, codigo):
                    _core.proxima_linha(prefixo, evento, {"n": indice, "cabeca": cabeca})
                for i, e in enumerate([evento, *eventos[indice + 1:]], indice + 1):
                    linha = agentes.json_linha({"seq": i, "anterior": cabeca, "evento": e})
                    prefixo += linha
                    cabeca = _core.sha256_hex(linha[:-1])
                self.assertTrue(_core.verificar_cadeia(prefixo)["erro"].startswith(codigo))
        self.assertFalse(_core.verificar_cadeia(b"".join(linhas[:-1]))["integra"])
