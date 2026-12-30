import errno
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Event, Timer
from time import monotonic, sleep
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from jim import _core, agentes


class AgentesTest(unittest.TestCase):
    def test_manifesto_do_juiz_equivale_a_medicao_e_detecta_adulteracao(self):
        regua = agentes.json_linha({"criterios": [{"id": "c"}]})
        originais = {"intacto.txt": b"intacto\n", "editar.txt": b"antes\n",
                     "remover/sub/arquivo.txt": b"removido\n", "binario": b"\xff\0"}
        alteracoes = {"remover/sub/arquivo.txt": None, "editar.txt": "é\r\n", "intacto.txt": "intacto\n"}
        with TemporaryDirectory() as pasta:
            raiz = Path(pasta)
            for nome, dados in originais.items():
                arquivo = raiz / nome
                arquivo.parent.mkdir(parents=True, exist_ok=True)
                arquivo.write_bytes(dados)
            inventario = _core.inventariar(str(raiz), list(originais))

            for real, adulterar in (("A", False), ("B", False), ("A", True)):
                with self.subTest(real=real, adulterar=adulterar):
                    controle = "B" if real == "A" else "A"
                    esperado = {}

                    def lancar(_perfil, entrada, _cwd, saida, **_kwargs):
                        nomes = sorted(p.relative_to(entrada).as_posix()
                                       for p in entrada.rglob("*") if p.is_file())
                        esperado.update(_core.inventariar(str(entrada), nomes))
                        self.assertFalse((entrada / controle / "remover").exists())
                        self.assertEqual((entrada / controle / "editar.txt").read_bytes(), b"\xc3\xa9\r\n")
                        resposta = {"escolha": real, "veredito": None, "criticas": [
                            {"lado": controle, "criterio": "c", "local": {"arquivo": "editar.txt", "linha": 1},
                             "porque": "mudança", "bloqueante": False, "tamanho": 1},
                            {"lado": real, "criterio": "c", "local": {"arquivo": "remover/sub/arquivo.txt", "linha": 1},
                             "porque": "diferença", "bloqueante": False, "tamanho": 1},
                        ]}
                        saida.write_bytes(agentes.json_linha(resposta))
                        if adulterar:
                            arquivo = entrada / controle / "intacto.txt"
                            arquivo.chmod(0o644)
                            arquivo.write_bytes(b"adulterado\n")

                    with patch.object(_core, "regua_revisao", return_value=regua), \
                            patch.object(agentes, "choice", return_value=real), \
                            patch.object(agentes, "lancar", lancar), \
                            patch.object(agentes, "medir", wraps=agentes.medir) as medir:
                        obtido = agentes.julgar({"perfil": "juiz", "papel": "papel"}, {}, raiz, inventario, alteracoes)
                    self.assertEqual(obtido["erro"], "protocolo" if adulterar else None)
                    self.assertEqual(list(obtido["entrada"].items()), list(esperado.items()))
                    self.assertEqual(obtido["entrada_sha256"], _core.sha256_hex(_core.json_canonico(esperado)))
                    antes, depois = medir.call_args_list
                    self.assertEqual(set(antes.args[1]), {"regua.json", f"{controle}/editar.txt", f"{controle}/intacto.txt"})
                    self.assertEqual(depois.args[1], esperado)

    def exigir_pidfd(self):
        if not hasattr(os, "pidfd_open"):
            self.skipTest("Python sem pidfd_open")
        try:
            os.close(os.pidfd_open(os.getpid()))
        except OSError as erro:
            self.skipTest(f"pidfd indisponível: {erro}")

    @staticmethod
    def iniciar(codigo):
        return subprocess.Popen([sys.executable, "-c", codigo])

    def conferir_espera(self, *, pidfd):
        with self.iniciar("raise SystemExit(7)") as processo:
            self.assertEqual(agentes._esperar(processo, 3, lambda: False), 7)
        for cancelar in (False, True):
            with self.subTest(cancelar=cancelar), self.iniciar("import time; time.sleep(10)") as processo:
                evento = Event()
                timer = Timer(0.08, evento.set)
                inicio = monotonic()
                try:
                    with patch.object(processo, "poll", wraps=processo.poll) as consultar:
                        if cancelar:
                            timer.start()
                            self.assertIsNone(agentes._esperar(processo, 3, evento.is_set))
                        else:
                            with self.assertRaises(subprocess.TimeoutExpired):
                                agentes._esperar(processo, 0.12, evento.is_set)
                        if pidfd:
                            self.assertEqual(consultar.call_count, 1)
                        else:
                            self.assertGreater(consultar.call_count, 1)
                    duracao = monotonic() - inicio
                    self.assertGreaterEqual(duracao, 0.08 if cancelar else 0.12)
                    self.assertLess(duracao, 0.5)
                finally:
                    if cancelar:
                        timer.cancel()
                        timer.join()
                    processo.kill()

    def test_espera_por_pidfd(self):
        self.exigir_pidfd()
        sistema = Mock(wraps=os)
        with patch.object(agentes, "sleep", wraps=sleep) as pausa, patch.object(agentes, "os", sistema):
            self.conferir_espera(pidfd=True)
        pausa.assert_not_called()
        self.assertEqual(sistema.pidfd_open.call_count, 3)
        self.assertEqual(sistema.close.call_count, 3)

    def test_espera_sem_pidfd(self):
        with patch.object(agentes, "os", SimpleNamespace()):
            self.conferir_espera(pidfd=False)

    def test_espera_quando_abertura_do_pidfd_falha(self):
        with patch.object(os, "pidfd_open", side_effect=ProcessLookupError(errno.ESRCH, "saiu"), create=True) as abrir, \
                self.iniciar("raise SystemExit(9)") as processo:
            self.assertEqual(agentes._esperar(processo, 3, lambda: False), 9)
            abrir.assert_called_once_with(processo.pid)
