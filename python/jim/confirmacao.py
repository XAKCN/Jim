"""Orquestra a confirmação independente e a reprodução do contrato gerado."""

import json
import os
import shlex
import shutil
import signal
import stat
import subprocess
import sys
from errno import ELOOP
from importlib.resources import files
from pathlib import Path
from tempfile import TemporaryDirectory, gettempdir
from time import monotonic

from . import _core, fluxo
from ._vinculo_tarefa import EXCLUIDOS, EXCLUIDOS_TAREFA, arquivos_tarefa, hashes_inventario
from .arquivos import caminho_regular, gravar_atomico, inventariar_restantes

_SEGREDOS = {
    "TYPESAFE_API_KEY", "GAUNTLET_JEV_VERDICT", "DEEPSEEK_API_KEY", "GEMINI_API_KEY",
    "CLAUDE_LOGIN_CODE", "AGY_LOGIN_CODE", "ANTHROPIC_API_KEY", "GH_TOKEN",
    "GH_TOKEN_CLASSIC", "GITHUB_TOKEN",
}
_CONCLUSOES = ("CORRETO", "INCORRETO", "INDECIDIVEL")
_ESTADOS = {0: "PASS", 1: "FAIL", 3: "UNPROVEN", 4: "ERRO"}
_PRAZO_PADRAO = 900
_PRAZO_MAXIMO = 86400
_SANDBOX = Path("/dev/jim")
_MARCA_ISOLAMENTO = b"jim-confirmar: isolamento verificado\n"
_SONDA_ISOLAMENTO = """\
import os
import sys
from pathlib import Path

fim = sys.argv.index("--")
for nome in sys.argv[1:fim]:
    caminho = Path(nome)
    try:
        caminho.lstat()
    except (FileNotFoundError, NotADirectoryError):
        continue
    # A montagem tmpfs deixa o diretório no lugar, mas vazio.
    if not caminho.is_dir() or caminho.is_symlink() or any(caminho.iterdir()):
        sys.exit(4)
os.write(1, b"jim-confirmar: isolamento verificado\\n")
comando = sys.argv[fim + 1:]
os.execvpe(comando[0], comando, os.environ)
"""
_CHAMAR_FLUXO = """\
import sys
from jim import _core
from jim.confirmacao import _verificar_fluxo

sys.stdout.buffer.write(_core.json_canonico(list(_verificar_fluxo(*sys.argv[1:]))))
"""


class ErroConfirmacao(ValueError):
    """Diagnóstico que pode ser exibido sem expor dados do confirmador."""


def _hash(caminho):
    return _core.sha256_hex(caminho.read_bytes())


def _copiar(origem, destino, *, excluir_contrato=False, ocultos=()):
    excluidos = EXCLUIDOS_TAREFA if excluir_contrato else EXCLUIDOS

    def ignorar(pasta, nomes):
        ignorados = excluidos.intersection(nomes)
        relativo = Path(pasta).relative_to(origem)
        ignorados.update(nome for nome in nomes if relativo / nome in ocultos)
        for nome in set(nomes) - ignorados:
            modo = (Path(pasta) / nome).lstat().st_mode
            if not (stat.S_ISDIR(modo) or stat.S_ISREG(modo)):
                raise ErroConfirmacao("A tarefa e os arquivos gerados devem usar arquivos regulares.")
        return ignorados

    if not stat.S_ISDIR(origem.lstat().st_mode):
        raise ErroConfirmacao("A raiz da tarefa foi substituída ou não é um diretório.")
    shutil.copytree(origem, destino, symlinks=True, ignore=ignorar)


def _inventario_original(tarefa, copia):
    caminhos = sorted(p.relative_to(copia).as_posix() for p in copia.rglob("*") if p.is_file())
    originais = _core.inventariar(str(tarefa), caminhos)
    _conferir_originais(copia, originais)
    return originais


def _vincular_tarefa(tarefa, originais, relatorio):
    # O manifesto inclui também arquivos regulares da tarefa omitidos por --ocultar.
    inventario = originais.copy()
    try:
        for relativo, caminho in arquivos_tarefa(tarefa):
            if relativo not in inventario:
                inventario[relativo] = _hash(caminho)
        relatorio["tarefa_sha256"], relatorio["afirmacao_sha256"] = hashes_inventario(inventario)
    except (OSError, UnicodeError):
        # Um manifesto indisponível impede o vínculo, sem afetar a confirmação.
        relatorio["afirmacao_sha256"] = inventario.get("TAREFA.txt")


def _conferir_originais(copia, originais):
    if (not stat.S_ISDIR(copia.lstat().st_mode)
            or inventariar_restantes(copia, originais) != originais):
        raise ErroConfirmacao("Um arquivo original foi alterado ou removido da cópia.")


def _ocultacoes(tarefa, ocultar, temporario):
    caminhos = {tarefa, tarefa.parent, temporario, *ocultar}
    montagens = set()
    for caminho in caminhos:
        try:
            modo = caminho.lstat().st_mode
        except (FileNotFoundError, NotADirectoryError):
            if caminho in ocultar:
                raise
            continue
        pasta = caminho if stat.S_ISDIR(modo) else caminho.parent
        montagens.add(pasta.resolve())
    if Path("/") in montagens:
        raise ErroConfirmacao("Não é possível ocultar a raiz do sistema de arquivos.")
    # Uma montagem no ancestral já esconde os descendentes.
    return sorted(caminhos), sorted(p for p in montagens if montagens.isdisjoint(p.parents))


def _sandbox(bwrap, montagens, raiz, *, contrato=None, fecho=None):
    comando = [bwrap, "--die-with-parent", "--new-session", "--ro-bind", "/", "/",
               "--dev", "/dev", "--unshare-pid", "--proc", "/proc"]
    for pasta in montagens:
        comando.extend(("--tmpfs", str(pasta)))
    alvo = str(_SANDBOX / "tarefa")
    if contrato is None:
        comando.extend(("--bind", str(raiz), alvo))
    else:
        comando.extend(("--unshare-net", "--ro-bind", str(raiz), alvo,
                        "--ro-bind", str(contrato), str(_SANDBOX / "contrato.json"),
                        "--ro-bind", str(fecho), str(_SANDBOX / "fecho.json")))
    comando.extend(("--tmpfs", str(_SANDBOX / "tmp"), "--chdir", alvo, "--"))
    return comando


def _ambiente(tmp):
    return dict({chave: valor for chave, valor in os.environ.items() if chave not in _SEGREDOS},
                PYTHONDONTWRITEBYTECODE="1", TMPDIR=str(tmp))


def _comando_confirmador(comando, montagens):
    if comando is not None:
        args = shlex.split(comando)
        if not args:
            raise ErroConfirmacao("Informe um comando em --confirmador.")
        return args

    prompt = files("jim").joinpath("confirmador_prompt.md").read_text(encoding="utf-8")
    pastas = (Path.cwd(), *Path(__file__).resolve().parents)
    llms = next((p / "llms.txt" for p in pastas if (p / "llms.txt").is_file()
                 and not any((p / "llms.txt").resolve().is_relative_to(m) for m in montagens)), None)
    protocolo = (f"Leia primeiro `{llms}` para conhecer o protocolo do Jim." if llms else
                 "Use o protocolo resumido abaixo, incluído na instalação do Jim.")
    prompt = prompt.replace("@PROTOCOLO@", protocolo).replace(
        "@JIM@", f"{shlex.quote(sys.executable)} -m jim.cli",
    )
    return ["claude", "-p", prompt, "--model", "sonnet", "--effort", "high",
            "--dangerously-skip-permissions", "--output-format", "json"]


def _prazo(valor):
    if valor is None:
        texto = os.environ.get("JIM_CONFIRMAR_PRAZO")
        if not texto:
            return _PRAZO_PADRAO
        try:
            valor = int(texto)
        except ValueError:
            raise ErroConfirmacao("JIM_CONFIRMAR_PRAZO deve ser um inteiro positivo.") from None
    if type(valor) is not int or valor <= 0:
        raise ErroConfirmacao("O prazo do confirmador deve ser um inteiro positivo.")
    if valor > _PRAZO_MAXIMO:
        raise ErroConfirmacao(
            f"O prazo do confirmador não pode exceder {_PRAZO_MAXIMO} s."
        )
    return valor


def _matar_grupo(processo):
    try:
        os.killpg(processo.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass


def _reap(processo, timeout):
    try:
        return processo.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        if processo.stdout is not None:
            processo.stdout.close()
        if processo.stderr is not None:
            processo.stderr.close()
        try:
            processo.wait(timeout=1)
        except subprocess.TimeoutExpired:
            pass
        return b"", b""


def _observar(comando, raiz, tmp, timeout=None):
    processo = subprocess.Popen(
        comando, cwd=raiz, env=_ambiente(tmp), stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True,
    )
    try:
        stdout, stderr = processo.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        _matar_grupo(processo)
        stdout, stderr = _reap(processo, 5)
        raise subprocess.TimeoutExpired(comando, timeout, output=stdout, stderr=stderr)
    except BaseException:
        _matar_grupo(processo)
        _reap(processo, 5)
        raise
    return subprocess.CompletedProcess(comando, processo.returncode, stdout, stderr)


def _conclusao(stdout, aceitar_envelope=True):
    """Localiza objetos no stream completo e valida cada objeto no leitor do núcleo."""
    try:
        texto = stdout.decode("utf-8")
    except UnicodeDecodeError:
        return None, False
    # O decodificador só delimita o objeto. A leitura estrita fornece todos os valores.
    delimitar = json.JSONDecoder(parse_int=str, parse_float=str).raw_decode
    conclusao, encontrada = None, False
    inicio = texto.find("{")
    while inicio != -1:
        try:
            _, fim = delimitar(texto, inicio)
        except (ValueError, RecursionError):
            inicio = texto.find("{", inicio + 1)
            continue
        trecho = texto[inicio:fim]
        inicio = texto.find("{", fim)
        try:
            objeto = _core.json_estrito(trecho.encode("utf-8"))
        except _core.EntradaInvalida:
            continue
        if aceitar_envelope and objeto.get("is_error") is True:
            raise ErroConfirmacao("O confirmador terminou com erro.")
        if "conclusao" in objeto:
            conclusao, encontrada = objeto["conclusao"], True
        elif aceitar_envelope and isinstance(objeto.get("result"), str):
            interna, tem_interna = _conclusao(objeto["result"].encode("utf-8"), False)
            if tem_interna:
                conclusao, encontrada = interna, True
    return (conclusao if conclusao in _CONCLUSOES else None), encontrada


def _verificar_fluxo(raiz, contrato, fecho, contrato_sha256, ancora):
    contrato = Path(contrato)
    if _hash(contrato) != contrato_sha256:
        return 4, "contrato"
    resultado, motivo = fluxo.verificar(Path(raiz), contrato, Path(fecho), ancora,
                                        reproduzir=True, contrato_sha256=contrato_sha256)
    if resultado is None:
        if motivo.startswith("J-N2:"):
            return 3, "contrato"
        return 3, None
    veredito = resultado["veredito"]
    if veredito == "FAIL":
        gate = resultado["gate"]
        if (gate is None or motivo.startswith(("J-V", "R-3.13: arquivos do contrato",
                                               "R-2.21: árvore atual", "R-2.21: evidências/"))):
            return 1, "integridade"
        if gate["veredito"] == "FAIL":
            return 1, "gate"
    return {"PASS": 0, "FAIL": 1, "UNKNOWN": 2, "UNPROVEN": 3}[veredito], None


def _mensagem_falha_fluxo(stderr):
    texto = (stderr or b"").decode("utf-8", "replace").replace('"', "'")
    if "No module named 'jim'" in texto or "No module named 'jim." in texto:
        return ("Falha ao executar o fluxo de verificação do contrato. "
                "O Jim precisa estar instalado neste Python (por exemplo, pip install -e .); "
                "a reprodução isolada ignora PYTHONPATH.")
    return "Falha ao executar o fluxo de verificação do contrato."


def _reproduzir(raiz, contrato, fecho, bwrap, montagens, relatorio):
    esperado = relatorio["contrato_sha256"]
    if bwrap:
        comando = _sandbox(bwrap, montagens, raiz, contrato=contrato, fecho=fecho)
        alvo, tmp = _SANDBOX / "tarefa", _SANDBOX / "tmp"
        caminhos = (alvo, _SANDBOX / "contrato.json", _SANDBOX / "fecho.json")
    else:
        comando = []
        tmp = raiz.parent / "tmp-verificar"
        tmp.mkdir()
        caminhos = (raiz, contrato, fecho)
    comando.extend((sys.executable, "-I", "-B", "-c", _CHAMAR_FLUXO,
                    *map(str, caminhos), esperado, relatorio["ancora"]))
    if _hash(contrato) != esperado:
        raise ErroConfirmacao("Contrato congelado adulterado antes da verificação.")
    inicio = monotonic()
    try:
        processo = _observar(comando, raiz, tmp)
    finally:
        relatorio["tempos"]["verificar"] = monotonic() - inicio
    if processo.returncode:
        raise ErroConfirmacao(_mensagem_falha_fluxo(processo.stderr))
    codigo, motivo = _core.json_estrito(processo.stdout)
    relatorio["exit_verificar"] = codigo
    if motivo == "contrato":
        raise ErroConfirmacao("Contrato congelado adulterado antes da verificação.")
    if motivo == "integridade":
        raise ErroConfirmacao("O contrato, o fecho ou os arquivos não conferem.")
    return motivo


def _decidir(relatorio, falha, bwrap):
    agente = relatorio["agente"]
    conclusao = relatorio["conclusao_confirmador"]
    codigo = relatorio["exit_verificar"]
    if agente == "indecidivel" or conclusao == "INDECIDIVEL":
        return 3, "Ao menos uma conclusão é indecidível."
    if (conclusao, codigo) == ("INCORRETO", 1) and falha == "gate":
        if agente == "incorreto":
            return 1, "Agente e confirmador concordam que a tarefa está incorreta."
        return 1, "Há discordância. O gate do confirmador reprovou a tarefa."
    if (conclusao, codigo) != ("CORRETO", 0):
        if conclusao is None:
            return 3, "Conclusão JSON ausente ou inválida."
        return 3, "A verificação não sustenta a conclusão do confirmador."
    if agente == "incorreto":
        return 1, "Há discordância. O confirmador sustentou que a tarefa está correta."
    if not bwrap:
        return 3, "A confirmação foi executada sem isolamento."
    return 0, ("O agente e um confirmador independente concordam e o contrato "
               "do confirmador foi reproduzido duas vezes.")


def _confirmar(tarefa, comando, ocultar, trabalho, sem_isolamento, relatorio, prazo=None):
    bwrap = None if sem_isolamento else shutil.which("bwrap")
    if not sem_isolamento and bwrap is None:
        raise ErroConfirmacao("bwrap indisponível. Use --sem-isolamento somente para testes.")
    prazo = _prazo(prazo)
    tarefa = tarefa.resolve(strict=True)
    if not tarefa.is_dir():
        raise ErroConfirmacao("--tarefa deve apontar para um diretório.")
    base = (trabalho or Path(gettempdir())).resolve()
    if base.is_relative_to(tarefa):
        raise ErroConfirmacao("--trabalho deve ficar fora da tarefa original.")
    base.mkdir(parents=True, exist_ok=True)

    with TemporaryDirectory(dir=base, prefix="jim-confirmar-") as pasta:
        temporario = Path(pasta)
        raiz, tmp = temporario / "tarefa", temporario / "tmp"
        tmp.mkdir()
        caminhos_ocultos = set()
        for opcao in ocultar:
            caminho = Path(os.path.abspath(opcao))
            try:
                resolvido = caminho.resolve(strict=True)
            except (FileNotFoundError, NotADirectoryError):
                raise ErroConfirmacao("Um caminho de --ocultar não existe.") from None
            except (OSError, RuntimeError) as erro:
                if isinstance(erro, OSError) and erro.errno != ELOOP:
                    raise
                raise ErroConfirmacao("Um caminho de --ocultar contém um laço de symlinks.") from None
            caminhos_ocultos.update((caminho, resolvido))
        dentro = {p.relative_to(tarefa) for p in caminhos_ocultos
                  if p != tarefa and p.is_relative_to(tarefa)}
        _copiar(tarefa, raiz, excluir_contrato=True, ocultos=dentro)
        originais = _inventario_original(tarefa, raiz)
        _vincular_tarefa(tarefa, originais, relatorio)
        ocultos, montagens = _ocultacoes(tarefa, caminhos_ocultos, temporario) if bwrap else ([], [])
        args = _comando_confirmador(comando, montagens)
        if bwrap:
            sondados = [*ocultos, *(_SANDBOX / "tarefa" / p for p in sorted(dentro))]
            args = [*_sandbox(bwrap, montagens, raiz), sys.executable, "-I", "-S",
                    "-c", _SONDA_ISOLAMENTO, *map(str, sondados), "--", *args]
        inicio = monotonic()
        try:
            processo = _observar(args, raiz, _SANDBOX / "tmp" if bwrap else tmp, prazo)
        except subprocess.TimeoutExpired:
            return 3, (f"O confirmador excedeu o prazo de {prazo} s e foi interrompido. "
                       "A confirmação permanece inconclusiva.")
        finally:
            relatorio["tempos"]["confirmador"] = monotonic() - inicio
        stdout = processo.stdout
        if bwrap:
            if not stdout.startswith(_MARCA_ISOLAMENTO):
                relatorio["isolamento"]["estado"] = "falhou"
                raise ErroConfirmacao("A prova de isolamento com bwrap falhou.")
            relatorio["isolamento"].update(estado="verificado", caminhos=len(sondados))
            stdout = stdout[len(_MARCA_ISOLAMENTO):]
        if processo.returncode:
            raise ErroConfirmacao("O confirmador terminou com erro.")
        _conferir_originais(raiz, originais)
        relatorio["conclusao_confirmador"], _ = _conclusao(stdout)

        contrato = caminho_regular(raiz, "jim.json")
        fecho = caminho_regular(raiz, ".jim/fecho.json")
        if contrato is None or fecho is None:
            return 3, "Sem artefato. São necessários jim.json e .jim/fecho.json."
        congelado, fecho_congelado = temporario / "contrato.json", temporario / "fecho.json"
        gravar_atomico(congelado, contrato.read_bytes())
        gravar_atomico(fecho_congelado, fecho.read_bytes())
        relatorio.update(contrato_sha256=_hash(congelado), ancora=_hash(fecho_congelado))
        candidato = temporario / "reproducao"
        _copiar(raiz, candidato)
        _conferir_originais(candidato, originais)
        falha = _reproduzir(candidato, congelado, fecho_congelado, bwrap, montagens, relatorio)
        return _decidir(relatorio, falha, bwrap)


def confirmar(tarefa, agente, comando, ocultar, trabalho, sem_isolamento, prazo=None):
    inicio = monotonic()
    relatorio = dict(
        esquema="jim-confirmar/1", agente=agente, conclusao_confirmador=None, exit_verificar=None,
        contrato_sha256=None, ancora=None, tarefa_sha256=None, afirmacao_sha256=None,
        tempos={"confirmador": None, "verificar": None},
        isolamento={"estado": "desativado" if sem_isolamento else "pendente", "caminhos": 0},
    )
    try:
        codigo, motivo = _confirmar(tarefa, comando, ocultar, trabalho, sem_isolamento, relatorio, prazo)
    except ErroConfirmacao as erro:
        codigo, motivo = 4, str(erro)
    except (OSError, ValueError, RuntimeError):
        codigo, motivo = 4, "Falha ao preparar ou executar a confirmação."
    relatorio.update(exit=codigo, estado=_ESTADOS[codigo], motivos=[motivo])
    relatorio["tempos"]["total"] = monotonic() - inicio
    return relatorio, codigo
