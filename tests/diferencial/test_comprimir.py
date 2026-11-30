import gzip
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from .comprimir import comprimir
from .formato import descomprimir_membro_unico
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
        # Sem nome embutido (flags) e com mtime zerado.
        self.assertEqual({b[3:8] for b in rodadas[0].values()}, {bytes(5)})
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
