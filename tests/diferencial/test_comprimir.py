import gzip
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from .comprimir import comprimir
from .formato import CABECALHO_GZIP, descomprimir_membro_unico
from .limites import GRUPOS


class ComprimirTest(unittest.TestCase):
    def test_deterministico_e_sem_perda(self):
        originais = {g: f'["{g}"]\n'.encode("ascii") for g in GRUPOS.values()}
        with TemporaryDirectory() as temporario:
            diretorio = Path(temporario)
            rodadas = []
            for _ in range(2):
                for nome, dados in originais.items():
                    (diretorio / f"{nome}.json").write_bytes(dados)
                comprimir(diretorio)
                rodadas.append({p.name: p.read_bytes() for p in diretorio.iterdir()})
        self.assertEqual(rodadas[0], rodadas[1])
        self.assertEqual({b[:10] for b in rodadas[0].values()}, {CABECALHO_GZIP})
        self.assertEqual({n: gzip.decompress(b) for n, b in rodadas[0].items()},
                         {f"{n}.json.gz": d for n, d in originais.items()})

    def test_grupo_ausente_nao_toca_nos_gz(self):
        *presentes, ausente = GRUPOS.values()
        with TemporaryDirectory() as temporario:
            diretorio = Path(temporario)
            for nome in presentes:
                (diretorio / f"{nome}.json").write_bytes(b"[]\n")
            (diretorio / f"{presentes[0]}.json.gz").write_bytes(b"anterior")
            antes = {p.name: p.read_bytes() for p in diretorio.iterdir()}
            with self.assertRaisesRegex(FileNotFoundError, f"{ausente}[.]json"):
                comprimir(diretorio)
            self.assertEqual({p.name: p.read_bytes() for p in diretorio.iterdir()}, antes)

    def test_erro_de_acesso_nao_vira_grupo_ausente(self):
        with TemporaryDirectory() as temporario:
            with patch.object(Path, "stat", side_effect=PermissionError("acesso simulado")):
                with self.assertRaisesRegex(PermissionError, "acesso simulado"):
                    comprimir(Path(temporario))


class FormatoGzipTest(unittest.TestCase):
    def test_recusa_nome_embutido(self):
        with TemporaryDirectory() as temporario:
            caminho = Path(temporario) / "sintetico.json.gz"
            with caminho.open("wb") as destino:
                with gzip.GzipFile(filename="nome-sintetico.json", mode="wb",
                                   fileobj=destino, mtime=0) as saida:
                    saida.write(b"[]\n")
            with self.assertRaisesRegex(ValueError, "campos opcionais"):
                descomprimir_membro_unico(caminho.read_bytes())

    def test_recusa_texto_em_mtime_xfl_e_os(self):
        valido = gzip.compress(b"[]\n", compresslevel=9, mtime=0)
        valido = CABECALHO_GZIP + valido[10:]
        with TemporaryDirectory() as temporario:
            caminho = Path(temporario) / "sintetico.json.gz"
            caminho.write_bytes(valido)
            self.assertEqual(descomprimir_membro_unico(caminho.read_bytes()), b"[]\n")
            for campo, inicio, texto in (("MTIME", 4, b"user"), ("XFL", 8, b"u"),
                                         ("OS", 9, b"u")):
                with self.subTest(campo=campo):
                    caminho.write_bytes(valido[:inicio] + texto + valido[inicio + len(texto):])
                    with self.assertRaisesRegex(ValueError, "cabeçalho gzip"):
                        descomprimir_membro_unico(caminho.read_bytes())
