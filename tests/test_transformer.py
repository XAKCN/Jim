"""Regressões do transformer experimental, pela CLI pública."""
from copy import deepcopy
import unittest
from jim import _core
import tests.test_loop as base_loop

SONDA = """import json
from pathlib import Path
v = int(Path("valor.txt").read_text())
print(json.dumps({"valor": int(Path("extra.txt").read_text()) if v != 3 else 9}))
"""
MUTADORA = SONDA + '\nPath("extra.txt").write_text("4")\n'


class TransformerTest(unittest.TestCase):
    rodar = base_loop.LoopTest.rodar

    def test_reparo_gate_e_checkpoint(self):
        fim, eventos, dados = self.rodar("falha", transformer=2, codigo=3)
        self.assertEqual(eventos[0]["esquema"], "jim-loop/2")
        self.assertEqual((fim["rodada"], fim["checkpoint"]["rodada"], fim["motivo"]), (2, 2, "sem_bloqueio"))
        self.assertEqual(fim["veredito"], "UNPROVEN")
        self.assertTrue(_core.verificar_cadeia(dados, fim["ancora_cadeia"], loop=True)["integra"])

    def test_sonda_reproduzida_resolve_memoria(self):
        fim, eventos, _ = self.rodar("v2_aux", "v2_evidencia", transformer=2,
                                    auxiliares=[(SONDA,{})], codigo=3)
        t1, t2 = [e["transformer"] for e in eventos if e["tipo"] == "revisao"]
        self.assertEqual(t1["memoria"][0]["sonda"], "aux0")
        self.assertEqual(t1["estados"]["sonda:aux0"]["resultado"], "FAIL")
        self.assertEqual(t2["memoria"], [])
        self.assertEqual(t2["estados"]["sonda:aux0"]["resultado"], "PASS")
        self.assertEqual(fim["motivo"], "sem_bloqueio")

    def test_memoria_nao_verificada_nao_some(self):
        fim, eventos, _ = self.rodar("v2_aux", "v2_nao_verificada", transformer=2,
                                    auxiliares=[(SONDA,{})], codigo=2)
        self.assertIsNone(eventos[2]["transformer"]["memoria"][0]["sonda"])
        self.assertTrue(eventos[-1]["transformer"]["memoria"])
        self.assertEqual(fim["veredito"], "UNKNOWN")

    def test_regressao_preserva_checkpoint(self):
        fim, eventos, _ = self.rodar("v2_regride", "v2_evidencia", transformer=2,
                                    auxiliares=[(SONDA,{})], codigo=1)
        self.assertEqual(fim["motivo"], "regressao")
        self.assertEqual(fim["checkpoint"]["rodada"], 1)
        self.assertFalse(eventos[-1]["transformer"]["admitida"])
        self.assertEqual(eventos[-1]["transformer"]["estados"]["sonda:aux0"]["resultado"], "PASS")
        self.assertTrue(eventos[-1]["transformer"]["memoria"])

    def test_ganho_parcial_no_mesmo_criterio(self):
        fim,eventos,_ = self.rodar("v2_parcial",transformer=2,
            auxiliares=[(SONDA,{}),(SONDA.replace("extra.txt","extra2.txt"),{})],codigo=3)
        self.assertEqual(fim["rodada"],3)
        revisoes = [e for e in eventos if e["tipo"]=="revisao"]
        self.assertTrue(revisoes[1]["progresso"]["continua"])
        self.assertEqual(revisoes[1]["progresso"]["ganho"],1)
        self.assertEqual(revisoes[1]["transformer"]["estados"]["sonda:aux1"]["resultado"],"FAIL")
        self.assertEqual(fim["motivo"],"sem_bloqueio")

    def test_sonda_mutadora_nao_prova(self):
        fim,eventos,_ = self.rodar("v2_aux","v2_evidencia",transformer=2,auxiliares=[(MUTADORA,{})],codigo=2)
        self.assertEqual(eventos[2]["transformer"]["estados"]["sonda:aux0"]["resultado"],"UNKNOWN")
        self.assertIsNone(eventos[2]["transformer"]["memoria"][0]["sonda"])

    def test_unknown_sem_ficha_nao_some(self):
        fim,eventos,_ = self.rodar("inédito","v2_unknown",transformer=2,codigo=2)
        self.assertEqual(fim["motivo"],"sem_ganho")
        self.assertTrue(eventos[-1]["transformer"]["memoria"])

    def test_invalido_nao_e_admitido(self):
        fim,eventos,_ = self.rodar("inédito","resumo",transformer=2,codigo=2)
        self.assertEqual(fim["motivo"],"revisao_inconclusiva")
        self.assertIsNone(fim["checkpoint"])
        self.assertFalse(eventos[-1]["transformer"]["admitida"])

    def test_orcamento(self):
        fim,_,_ = self.rodar("falha",transformer=2,orcamento=1,codigo=1)
        self.assertEqual(fim["motivo"],"orcamento")
        self.assertEqual(fim["checkpoint"]["rodada"],1)
        self.rodar(transformer=2,orcamento=21,codigo=4)

    def test_reencadeamento_nao_legitima_fecho_falso(self):
        fim,eventos,_ = self.rodar("falha",transformer=2,codigo=3)
        falsos = deepcopy(eventos)
        falsos[1]["loop"]["fecho_utf8"] += " "
        dados = b""
        ancora = {"n":0,"cabeca":_core.GENESE}
        with self.assertRaises(_core.EntradaInvalida):
            for e in falsos:
                linha = _core.proxima_linha(dados,e,ancora)
                dados += linha["linha"]
                ancora = linha["ancora"]

    def test_recalcula_gate_mesmo_com_selo_refeito(self):
        _,eventos,_ = self.rodar("falha",transformer=2,codigo=3)
        evento = deepcopy(eventos[1])
        f = _core.json_estrito(evento["loop"]["fecho_utf8"].encode())
        f["gate"]["criterios"]["dobro"]["resultado"] = "PASS"
        f["gate"]["criterios"]["dobro"]["motivo"] = None
        f["gate"]["veredito"] = "PASS"
        f["gate"]["ordem_falhas"] = []
        f["veredito"] = "UNPROVEN"
        f.pop("selo")
        f["selo"] = _core.sha256_hex(_core.json_canonico(f))
        dados = _core.json_canonico(f) + b"\n"
        evento["loop"]["fecho_utf8"] = dados.decode()
        evento["fecho_sha256"] = _core.sha256_hex(dados)
        evento["veredito"] = "UNPROVEN"
        evento["loop"]["reprovados"] = []
        genese = _core.proxima_linha(b"",eventos[0],{"n":0,"cabeca":_core.GENESE})
        with self.assertRaises(_core.EntradaInvalida):
            _core.proxima_linha(genese["linha"],evento,genese["ancora"])

    def test_reencadeamento_nao_legitima_checkpoint_falso(self):
        fim,eventos,_ = self.rodar("falha",transformer=2,codigo=3)
        falsos = deepcopy(eventos)
        falsos[-1]["transformer"]["checkpoint"]["rodada"] = 1
        dados = b""
        ancora = {"n":0,"cabeca":_core.GENESE}
        with self.assertRaises(_core.EntradaInvalida):
            for e in falsos:
                linha = _core.proxima_linha(dados,e,ancora)
                dados += linha["linha"]
                ancora = linha["ancora"]

    def test_config_sondas_invalida(self):
        self.rodar(transformer=2,auxiliares=[(SONDA,{"indice":99})],codigo=4)
        self.rodar(transformer=2,auxiliares=[(SONDA,{"id":"duplicada"}),(SONDA,{"id":"duplicada"})],codigo=4)

    def test_sonda_sem_controle_discriminante(self):
        script = 'print(\'{"valor":4}\')'
        fim,eventos,_ = self.rodar("inédito",transformer=2,auxiliares=[(script,{})],codigo=2)
        self.assertEqual(eventos[2]["transformer"]["estados"]["sonda:aux0"]["resultado"],"UNKNOWN")


if __name__ == "__main__":
    unittest.main()
