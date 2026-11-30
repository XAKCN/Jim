import gzip
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from .comprimir import comprimir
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
