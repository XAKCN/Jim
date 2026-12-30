"""Sondas auxiliares congeladas pelo operador, nunca pelo juiz."""
from pathlib import Path
from uuid import uuid4

from . import _core, agentes, executor
from .arquivos import ErroArquivos, inventariar_restantes


def ler_config(caminho, inventario):
    if caminho is None:
        return []
    if caminho.resolve() in {p.resolve() for p in inventario}:
        raise ErroArquivos("J-L8: configuração de sondas não pode pertencer ao artefato")
    cfg = _core.json_estrito(caminho.read_bytes())
    if not isinstance(cfg, dict) or set(cfg) != {"esquema", "sondas"} or cfg["esquema"] != "jim-sondas/1":
        raise ErroArquivos("J-L8: configuração de sondas inválida")
    if not isinstance(cfg["sondas"], list) or len(cfg["sondas"]) > 8:
        raise ErroArquivos("J-L8: máximo de oito sondas auxiliares")
    saida = []
    for s in cfg["sondas"]:
        if not isinstance(s, dict) or set(s) != {"id", "criterio", "indice", "script", "esperado", "timeout_s"}:
            raise ErroArquivos("J-L8: campos de sonda inválidos")
        if not isinstance(s["script"], str):
            raise ErroArquivos("J-L8: script deve ser um caminho")
        script = (caminho.parent / s["script"]).resolve(strict=True)
        if not script.is_file() or script.stat().st_size > 32768:
            raise ErroArquivos("J-L8: script auxiliar indisponível ou acima do limite")
        # Não pode vir de arquivo que o construtor recebe/editava.
        if any((p.resolve() == script) for p in inventario):
            raise ErroArquivos("J-L8: sonda auxiliar não pode pertencer ao artefato")
        try:
            dados = script.read_bytes()
            texto = dados.decode("utf-8")
        except UnicodeError as erro:
            raise ErroArquivos("J-L8: sonda deve ser UTF-8") from erro
        saida.append({**{k: v for k, v in s.items() if k != "script"},
                      "script_utf8": texto, "script_sha256": _core.sha256_hex(dados)})
    return saida


def observar(artefato, inventario, sonda, alteracoes=None):
    resposta = {"exit_code": 125, "stdout": "", "stderr": "sonda indisponível",
                "integro": False, "alterado": False}
    try:
        with executor.copiar(artefato, inventario) as (copia, _):
            alterado = executor.aplicar_controle(copia, alteracoes) if alteracoes is not None else False
            resposta["alterado"] = alterado
            antes = inventariar_restantes(copia, inventario)
            nome = f".jim-sonda-{uuid4().hex}.py"
            script = copia / nome
            dados = sonda["script_utf8"].encode("utf-8")
            if script.exists():
                return resposta
            script.write_bytes(dados)
            resultado = executor.executar(copia, [nome], sonda["timeout_s"])
            # Limita o conteúdo registrado. Exceder o limite não prova nada.
            if any(len(resultado[k].encode("utf-8")) > 8192 for k in ("stdout", "stderr")):
                return resposta
            resposta.update(resultado)
            resposta["integro"] = (inventariar_restantes(copia, inventario) == antes
                                    and script.is_file() and not script.is_symlink()
                                    and _core.sha256_hex(script.read_bytes()) == sonda["script_sha256"])
    except (OSError, ErroArquivos, _core.EntradaInvalida):
        pass
    finally:
        agentes.recolher_descendentes()
    return resposta


def executar(artefato, inventario, inicio, fecho_sha256, candidato, contrato):
    provas = []
    for s in inicio["sondas"]:
        controle = contrato["criterios"][s["criterio"]]["controles_negativos"][s["indice"] - 1]
        provas.append({"id": s["id"], "candidato": candidato, "fecho_sha256": fecho_sha256,
                       "script_sha256": s["script_sha256"],
                       "real": [observar(artefato, inventario, s) for _ in range(2)],
                       "controle": [observar(artefato, inventario, s, controle) for _ in range(2)]})
    return provas
