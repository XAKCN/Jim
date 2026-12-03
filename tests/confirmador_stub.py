"""Confirmador sintético que usa o fluxo público de prova."""

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import time


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--modo", default="normal")
    parser.add_argument("--oculto", action="append", default=[], type=Path)
    parser.add_argument("--pai-tarefa", type=Path)
    args = parser.parse_args()
    for caminho in args.oculto:
        try:
            caminho.lstat()
        except FileNotFoundError:
            continue
        raise AssertionError("Caminho oculto ainda visível.")
    if args.pai_tarefa:
        assert not list(args.pai_tarefa.iterdir())
    assert all(nome not in os.environ for nome in (
        "TYPESAFE_API_KEY", "GAUNTLET_JEV_VERDICT", "DEEPSEEK_API_KEY", "GEMINI_API_KEY",
        "CLAUDE_LOGIN_CODE", "AGY_LOGIN_CODE", "ANTHROPIC_API_KEY", "GH_TOKEN",
        "GH_TOKEN_CLASSIC", "GITHUB_TOKEN",
    ))
    for excluido in ("jim.json", ".jim", "__pycache__", "dados/__pycache__"):
        assert not Path(excluido).exists()

    if args.modo == "pendurado":
        while True:
            time.sleep(3600)
    if args.modo == "sem-artefato":
        print('{"conclusao":"CORRETO"}')
        return
    if args.modo == "edita":
        Path("programa.py").write_text("def calcular(n): return n * 2\n", encoding="utf-8")
    if args.modo == "apaga":
        Path("programa.py").unlink()

    Path("sonda.py").write_text(
        "import json\n"
        "from pathlib import Path\n"
        "from programa import calcular\n"
        f"assert all(not Path(p).exists() for p in {list(map(str, args.oculto))!r})\n"
        "n = int(Path('dados/valor.txt').read_text())\n"
        "observado = calcular(n)\n"
        "if Path('controle.txt').read_text() == 'ativo':\n"
        "    observado += 1\n"
        "print(json.dumps({'igual': observado == n + n}))\n",
        encoding="utf-8",
    )
    Path("controle.txt").write_text("normal", encoding="utf-8")
    contrato = Path("jim.json")
    contrato.write_text(json.dumps({
        "esquema": "jim-contrato/1",
        "versao": "confirmador-demonstracao",
        "data_referencia": "2026-01-01",
        "arquivos": ["programa.py", "sonda.py", "dados/valor.txt", "controle.txt"],
        "criterios": {"igualdade": {
            "comando": ["sonda.py"], "aceitos": ["execucao"], "severidade": "critica",
            "reprova": "número divergente", "esperado": {"igual": True},
            "controles_negativos": [{"controle.txt": "ativo"}],
        }},
    }), encoding="utf-8")
    prova = subprocess.run(
        [sys.executable, "-m", "jim.cli", "provar", "--raiz", "."], check=False,
    )
    if args.modo == "adultera":
        contrato.write_bytes(contrato.read_bytes() + b" ")
    assert prova.returncode != 0
    if args.modo == "indecidivel":
        conclusao = "INDECIDIVEL"
    elif args.modo == "correto" or prova.returncode == 3:
        conclusao = "CORRETO"
    else:
        conclusao = "INCORRETO"
    if args.modo == "incorreto":
        conclusao = "INCORRETO"
    resposta = {"conclusao": conclusao, "motivos": ["MOTIVO_PRIVADO_DO_STUB"]}
    print("Resíduo do terminal que fica fora do relatório.", file=sys.stderr)
    print('Conclusão anterior {"conclusao":"INDECIDIVEL"}')
    if args.modo in ("envelope", "envelope-com-erro"):
        print(json.dumps({"result": "texto anterior\n" + json.dumps(resposta, indent=2),
                          "is_error": args.modo == "envelope-com-erro"}))
    else:
        print(json.dumps(resposta, indent=2))
    print('Rodapé sem conclusão {"registro":true}')
    if args.modo == "sai-com-erro":
        sys.exit(1)


if __name__ == "__main__":
    main()
