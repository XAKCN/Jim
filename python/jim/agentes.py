"""Prepara e supervisiona agentes em cópias descartáveis."""

from base64 import b64decode, b64encode
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, nullcontext, suppress
import json
import os
from ctypes import CDLL, c_ulong, get_errno, memset, string_at
from math import ceil
from pathlib import Path
import re
from secrets import choice
import select
import signal
import stat
import subprocess
import sys
from tempfile import mkdtemp, TemporaryDirectory
from threading import current_thread, Event, main_thread
from time import monotonic, sleep
from uuid import uuid4

from . import _core, apresentacao, executor
from .arquivos import ErroArquivos, caminho_regular, inventariar_restantes

LIMITE = 65536
PR_SET_DUMPABLE = 4
PR_SET_CHILD_SUBREAPER = 36
_preexistentes = frozenset()


def listar_filhos():
    tarefas = Path("/proc/self/task")
    while True:
        try:
            # WNOWAIT consulta sem recolher o estado de saída.
            os.waitid(os.P_ALL, 0, os.WEXITED | os.WNOHANG | os.WNOWAIT)
        except ChildProcessError:
            return frozenset()
        try:
            antes = list(tarefas.iterdir())
            filhos = {int(pid) for tarefa in antes for pid in (tarefa / "children").read_bytes().split()}
            # Uma thread que sai pode transferir filhos para outra já lida.
            if filhos and set(antes) == set(tarefas.iterdir()):
                return frozenset(filhos)
        except (FileNotFoundError, ProcessLookupError):
            pass
        # Aguarde outra leitura completa se /proc mudou ou omitiu os filhos.
        sleep(0.001)


def proteger_loop():
    global _preexistentes
    if sys.platform != "linux":
        return
    prctl = CDLL(None, use_errno=True).prctl
    for opcao, valor in ((PR_SET_DUMPABLE, 0), (PR_SET_CHILD_SUBREAPER, 1)):
        if prctl(opcao, c_ulong(valor), c_ulong(0), c_ulong(0), c_ulong(0)) != 0:
            erro = get_errno()
            raise OSError(erro, os.strerror(erro))
    # Os campos 48 e 49 do stat delimitam os bytes que o kernel lê em cmdline.
    campos = Path("/proc/self/stat").read_bytes().rsplit(b") ", 1)[1].split()
    inicio, fim = map(int, campos[45:47])
    if not 0 < inicio < fim:
        raise ErroArquivos("J-L3: não foi possível ocultar os argumentos do loop")
    # Preserve argv[0] quando estiver terminado por NUL.
    argumentos = inicio + string_at(inicio, fim - inicio).find(b"\0") + 1
    memset(argumentos, 0, fim - argumentos)
    _preexistentes = listar_filhos()


def recolher_descendentes():
    if sys.platform != "linux":
        return
    # Ao morrerem, os filhos ainda vivos entregam seus próprios órfãos ao Jim.
    # Sem recolher os preexistentes, seus PIDs não são reutilizados.
    while adotados := listar_filhos() - _preexistentes:
        for pid in adotados:
            with suppress(ProcessLookupError):
                os.kill(pid, signal.SIGKILL)
        for pid in adotados:
            os.waitpid(pid, 0)


def json_linha(valor):
    return _core.json_canonico(valor) + b"\n"


def feedback_enxuto(revisao):
    """Serializa a projeção C0-16 validada por feedback_enxuto em src/cadeia.rs."""
    completas = list(revisao["criticas"])
    transformer = revisao.get("transformer")
    if transformer is not None:
        def generica(criterio, porque):
            return {"lado": "real", "criterio": criterio,
                    "local": {"ponteiro": "/criterios/" + escapar_ponteiro(criterio)},
                    "bloqueante": True, "tamanho": 3, "indice": 0, "porque": porque}
        for m in transformer["memoria"]:
            c = m["critica"]
            if all(k in c for k in ("lado", "criterio", "local", "bloqueante", "tamanho", "indice")):
                completas.append(c)
            else:
                completas.append(generica(c["criterio"], "Critica anterior ainda nao resolvida."))
        criterios = sorted({e["criterio"] for k, e in transformer["estados"].items()
                            if k.startswith("sonda:") and e["resultado"] != "PASS"})
        for criterio in criterios:
            completas.append(generica(criterio, "Sonda de desenvolvimento nao aprovada; reavalie o criterio e preserve acertos."))
    criticas = []
    for critica in completas:
        linha, lf, _ = critica["porque"].partition("\n")
        linha = linha.removesuffix("\r")
        enxuta = {k: critica[k] for k in ("lado", "criterio", "local", "bloqueante", "tamanho", "indice")}
        enxuta["porque"] = linha[:200] + ("…" if lf or len(linha) > 200 else "")
        criticas.append(enxuta)

    criticas.sort(key=lambda c: (
        c["lado"] != "real", not c["bloqueante"], -c["tamanho"], c["criterio"],
        _core.json_canonico(c["local"]), _core.json_canonico(c),
    ))
    if transformer is not None:
        unicas = {}
        for c in criticas:
            unicas.setdefault(_core.json_canonico(c), c)
        criticas = list(unicas.values())
    return json_linha({"rodada": revisao["rodada"], "fecho_sha256": revisao["fecho_sha256"],
                       "criticas": criticas})


def chaves(valor, nomes):
    return isinstance(valor, dict) and valor.keys() == set(nomes.split())


def texto(valor):
    return isinstance(valor, str) and bool(valor.strip())


def nome_perfil(valor):
    return texto(valor) and valor == valor.strip()


def ler_config(caminho):
    config = _core.json_estrito(caminho.read_bytes())
    if not (chaves(config, "esquema construtor juizes") and config["esquema"] == "jim-agentes/1"
            and isinstance(config["juizes"], list) and 1 <= len(config["juizes"]) <= 3):
        raise ErroArquivos("J-L3: configuração jim-agentes/1 inválida")
    papeis, perfis = set(), set()
    for i, perfil in enumerate([config["construtor"], *config["juizes"]]):
        erro = ErroArquivos("J-L3: perfil, papel, argv, env ou prazo_s inválido")
        base = {"perfil", "argv", "prazo_s"} | ({"papel"} if i else set())
        if not isinstance(perfil, dict) or perfil.keys() - {"env"} != base:
            raise erro
        nome, argv, prazo = perfil["perfil"], perfil["argv"], perfil["prazo_s"]
        papel, env = perfil.get("papel"), perfil.setdefault("env", [])
        marcadores = {"{entrada}", "{saida}"} if i else {"{entrada}"}
        if not (nome_perfil(nome) and nome.lower() not in perfis
                and (not i or nome_perfil(papel) and papel.lower() not in papeis)
                and type(prazo) is int and 1 <= prazo <= 86400
                and isinstance(argv, list) and argv
                and all(isinstance(a, str) and "\0" not in a for a in argv)
                and Path(argv[0]).is_absolute()
                and all(a in marcadores or not ("{" in a or "}" in a) for a in argv)
                and marcadores <= set(argv)
                and isinstance(env, list)
                and all(isinstance(n, str) and re.fullmatch(r"[A-Za-z_][A-Za-z_0-9]*", n) for n in env)):
            raise erro
        perfis.add(nome.lower())
        if i:
            papeis.add(papel.lower())
    return config


def _esperar(processo, prazo, cancelar):
    if cancelar is None:
        return processo.wait(timeout=prazo)
    limite = monotonic() + prazo
    pidfd, espera = None, None
    try:
        if hasattr(os, "pidfd_open") and not cancelar():
            with suppress(OSError):
                pidfd = os.pidfd_open(processo.pid)
                seletor = select.poll()
                seletor.register(pidfd, select.POLLIN)
                espera = seletor
        # A primeira consulta também resolve uma saída durante a abertura do pidfd.
        consultar = True
        while not cancelar():
            restante = limite - monotonic()
            if restante <= 0:
                return processo.wait(timeout=0)
            if consultar or espera is None:
                codigo = processo.poll()
                if codigo is not None:
                    return codigo
                consultar = False
            intervalo = min(restante, 0.05)
            if espera is None:
                sleep(intervalo)
                continue
            try:
                prontos = espera.poll(ceil(intervalo * 1000))
            except OSError:
                espera = None
                continue
            if prontos:
                consultar = True
                if not prontos[0][1] & select.POLLIN:
                    espera = None
    finally:
        if pidfd is not None:
            os.close(pidfd)


def _pasta_temporaria(prefixo, pasta_lote):
    if pasta_lote is None:
        return TemporaryDirectory(prefix=prefixo)
    # A raiz do lote só é removida depois de recolher os descendentes.
    return nullcontext(mkdtemp(prefix=prefixo, dir=pasta_lote))


def lancar(perfil, entrada, cwd, saida=None, *, cancelar=None, pasta_lote=None):
    """Executa um agente. Com cancelamento, o lote assume o recolhimento global."""
    if cancelar is not None and cancelar():
        return "execucao"
    argumentos = {"{entrada}": str(entrada), "{saida}": str(saida)}
    argv = [argumentos.get(a, a) for a in perfil["argv"]]
    with _pasta_temporaria("jim-env-", pasta_lote) as pasta:
        privados = ("HOME", "TMPDIR", "XDG_CACHE_HOME", "XDG_CONFIG_HOME", "XDG_DATA_HOME",
                    "XDG_STATE_HOME", "XDG_RUNTIME_DIR", "XDG_CONFIG_DIRS", "XDG_DATA_DIRS")
        env = {}
        for nome in privados:
            diretorio = Path(pasta) / nome
            diretorio.mkdir(mode=0o700)
            env[nome] = str(diretorio)
        env.update((n, os.environ[n]) for n in perfil["env"] if n in os.environ)
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        try:
            with subprocess.Popen(argv, cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                  start_new_session=True) as processo:
                try:
                    return None if _esperar(processo, perfil["prazo_s"], cancelar) == 0 else "exit"
                finally:
                    with suppress(ProcessLookupError):
                        os.killpg(processo.pid, signal.SIGKILL)
        except subprocess.TimeoutExpired:
            return "timeout"
        except OSError:
            return "execucao"
        finally:
            if cancelar is None:
                recolher_descendentes()


def medir(entrada, caminhos):
    return _core.inventariar(str(entrada), sorted(caminhos))


def apresentar_construtor(entrada):
    """Lê os documentos do pacote para envio ao modelo pelo adaptador."""
    entrada = Path(entrada)
    pacote = {
        "entrada.json": (entrada / "entrada.json").read_bytes(),
        "contrato.json": apresentacao.compactar_documento(
            (entrada / "contrato.json").read_bytes(), ("criterios",)),
    }
    feedback = entrada / "criticas.json"
    if feedback.is_file():
        pacote[feedback.name] = apresentacao.compactar_documento(
            feedback.read_bytes(), ("criticas",), tabela_apenas=True)
    return pacote


def _representar_arquivo(dados):
    try:
        return dados.decode("utf-8")
    except UnicodeDecodeError:
        return {"base64": b64encode(dados).decode("ascii")}


def apresentar_lados(entrada, *, compacto=True):
    """Serializa os arquivos de A/B do juiz ativo para envio como dados ao modelo."""
    lados = {}
    for lado in ("A", "B"):
        raiz = Path(entrada) / lado
        if not stat.S_ISDIR(raiz.lstat().st_mode):
            raise ErroArquivos("J-L4: raiz do lado inválida")
        arquivos = lados[lado] = {}
        for diretorio, pastas, nomes in os.walk(raiz, onerror=_falha):
            if any(not stat.S_ISDIR((Path(diretorio) / pasta).lstat().st_mode) for pasta in pastas):
                raise ErroArquivos("J-L4: lado contém diretório inválido")
            for nome in nomes:
                caminho = Path(diretorio) / nome
                if not stat.S_ISREG(caminho.lstat().st_mode):
                    raise ErroArquivos("J-L4: lado contém link ou arquivo especial")
                arquivos[caminho.relative_to(raiz).as_posix()] = caminho.read_bytes()
    comum = {}
    a, b = lados["A"], lados["B"]
    if compacto:
        comum = {p: a[p] for p in a.keys() & b.keys() if a[p] == b[p]}
    planos = {lado: {p: _representar_arquivo(dados) for p, dados in sorted(arquivos.items())}
              for lado, arquivos in lados.items()}
    original = apresentacao.json_bytes(planos)
    if not comum:
        return original
    candidato = {"comum a A e B": {p: planos["A"][p] for p in sorted(comum)}}
    candidato.update({lado: {p: dados for p, dados in arquivos.items() if p not in comum}
                      for lado, arquivos in planos.items()})
    return apresentacao.menor(original, apresentacao.json_bytes(candidato))


def expandir_lados(dados):
    pacote = json.loads(dados)
    comum = pacote.get("comum a A e B", {})
    return {
        lado: {p: texto.encode("utf-8") if isinstance(texto, str) else b64decode(texto["base64"])
               for p, texto in sorted({**comum, **pacote[lado]}.items())}
        for lado in ("A", "B")
    }


def construir(perfil, entrada, artefato, inicio, rodada, inventario, feedback):
    arquivos = {"entrada.json": json_linha({"meta": inicio["meta"], "rodada": rodada}),
                "contrato.json": inicio["contrato_utf8"].encode("utf-8")}
    if feedback is not None:
        arquivos["criticas.json"] = feedback
    for nome, dados in arquivos.items():
        caminho = entrada / nome
        caminho.write_bytes(dados)
        caminho.chmod(0o444)
    medido = medir(entrada, [*arquivos, *(f"artefato/{p}" for p in inventario)])
    identidade = {"id": uuid4().hex, "perfil": perfil["perfil"],
                  "entrada_sha256": _core.sha256_hex(_core.json_canonico(medido)),
                  "criticas_recebidas_sha256": medido.get("criticas.json")}
    if lancar(perfil, entrada, artefato):
        raise ErroArquivos("J-L3: falha ao executar o construtor")
    if not stat.S_ISDIR(artefato.lstat().st_mode):
        raise ErroArquivos("J-L4: raiz do artefato inválida")
    for diretorio, pastas, arquivos in os.walk(artefato, onerror=_falha):
        for nome in [*pastas, *arquivos]:
            info = (Path(diretorio) / nome).lstat()
            if not (stat.S_ISDIR(info.st_mode) or stat.S_ISREG(info.st_mode) and info.st_nlink == 1):
                raise ErroArquivos("J-L4: artefato contém link ou arquivo especial")
    return identidade


def _falha(erro):
    raise erro


def escapar_ponteiro(chave):
    return chave.replace("~", "~0").replace("/", "~1")


def ponteiro_existe(criterio, ponteiro):
    prefixo = "/criterios/" + escapar_ponteiro(criterio["id"])
    if ponteiro == prefixo:
        return True
    if not isinstance(ponteiro, str) or not ponteiro.startswith(prefixo + "/"):
        return False
    atual = criterio
    for parte in ponteiro[len(prefixo) + 1:].split("/"):
        if isinstance(atual, dict):
            chave = parte.replace("~1", "/").replace("~0", "~")
            if escapar_ponteiro(chave) != parte or chave not in atual:
                return False
            atual = atual[chave]
        elif isinstance(atual, list) and re.fullmatch(r"0|[1-9][0-9]*", parte) and len(parte) <= len(str(len(atual))):
            indice = int(parte)
            if indice >= len(atual):
                return False
            atual = atual[indice]
        else:
            return False
    return True


def resposta_valida(valor, lados, criterios, *, transformer=False):
    if not (chaves(valor, "escolha veredito criticas") and valor["escolha"] in ("A", "B", "empate")
            and valor["veredito"] in (None, "UNKNOWN") and isinstance(valor["criticas"], list)
            and len(valor["criticas"]) <= 32):
        return False
    for critica in valor["criticas"]:
        if not ((chaves(critica, "lado criterio local porque bloqueante tamanho")
                 or (transformer and chaves(critica, "lado criterio local porque bloqueante tamanho evidencia")
                     and chaves(critica["evidencia"], "esperado observado reproducao sonda")
                     and texto(critica["evidencia"]["reproducao"])
                     and len(critica["evidencia"]["reproducao"].encode("utf-8")) <= 2000
                     and (critica["evidencia"]["sonda"] is None or texto(critica["evidencia"]["sonda"]))))
                and critica["lado"] in ("A", "B") and texto(critica["criterio"])
                and critica["criterio"] in criterios
                and texto(critica["porque"]) and len(critica["porque"].encode("utf-8")) <= 1000
                and type(critica["bloqueante"]) is bool and type(critica["tamanho"]) is int
                and 1 <= critica["tamanho"] <= 3):
            return False
        local = critica["local"]
        if chaves(local, "ponteiro"):
            if not ponteiro_existe(criterios[critica["criterio"]], local["ponteiro"]):
                return False
            continue
        if not (chaves(local, "arquivo linha") and texto(local["arquivo"])
                and type(local["linha"]) is int and local["linha"] >= 1):
            return False
        raiz, inventario = lados[critica["lado"]]
        if local["arquivo"] not in inventario:
            return False
        arquivo = caminho_regular(raiz, local["arquivo"])
        if arquivo is None:
            return False
        linhas = 0
        with arquivo.open(encoding="utf-8") as leitor:
            for linhas, linha in enumerate(leitor, 1):
                if "\0" in linha:
                    return False
        if local["linha"] > linhas:
            return False
    return True


def julgar(perfil, inicio, artefato, inventario, alteracoes, *, cancelar=None, pasta_lote=None):
    with _pasta_temporaria("jim-juiz-", pasta_lote) as pasta:
        entrada, saida = Path(pasta) / "entrada", Path(pasta) / "saida.json"
        identificador, real = uuid4().hex, choice(("A", "B"))
        outro = "B" if real == "A" else "A"
        papel = perfil["papel"]
        regua = _core.regua_revisao(inicio, papel)
        criterios = {c["id"]: c for c in _core.json_estrito(regua)["criterios"]}
        with executor.copiar(artefato, inventario, entrada / "A", privado=True), \
                executor.copiar(artefato, inventario, entrada / "B", privado=True):
            controle = entrada / outro
            if not executor.aplicar_controle(controle, alteracoes):
                return None
            (entrada / "regua.json").write_bytes(regua)
            caminhos = sorted(entrada.rglob("*"), reverse=True)
            hashes = {p: h for p, h in inventario.items() if p not in alteracoes or alteracoes[p] is not None}
            nomes = {p.as_posix() for p in caminhos}
            base = controle.as_posix()
            # As duas cópias já foram medidas. Confirme os nomes reais antes de
            # reutilizar hashes, pois o sistema de arquivos pode aceitar aliases.
            if alteracoes.keys() <= inventario.keys() and all(f"{base}/{p}" in nomes for p in hashes):
                medidos = medir(entrada, ["regua.json", *(f"{outro}/{p}" for p in alteracoes if p in hashes)])
                for p in alteracoes.keys() & hashes.keys():
                    hashes[p] = medidos[f"{outro}/{p}"]
                manifesto = dict(sorted({
                    "regua.json": medidos["regua.json"],
                    **{f"{real}/{p}": h for p, h in inventario.items()},
                    **{f"{outro}/{p}": h for p, h in hashes.items()},
                }.items()))
            else:
                hashes = inventariar_restantes(controle, inventario)
                manifesto = medir(entrada, ["regua.json", *(f"{real}/{p}" for p in inventario),
                                           *(f"{outro}/{p}" for p in hashes)])
            lados = {real: (entrada / real, inventario), outro: (controle, hashes)}
            for caminho in [*caminhos, entrada]:
                if caminho.is_file():
                    caminho.chmod(0o444)
                elif caminho.is_relative_to(controle) and caminho != controle and not any(caminho.iterdir()):
                    # Uma remoção do controle pode deixar diretórios vazios fora do manifesto.
                    caminho.rmdir()
                    continue
                os.utime(caminho, (0, 0))
            saida.touch(mode=0o600)
            erro = lancar(perfil, entrada, entrada, saida, cancelar=cancelar, pasta_lote=pasta_lote)
            dados = b""
            try:
                fd = os.open(saida, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
                with os.fdopen(fd, "rb") as arquivo:
                    if stat.S_ISREG(os.fstat(fd).st_mode):
                        dados = arquivo.read(LIMITE + 1)
                resposta = _core.json_estrito(dados) if not erro and len(dados) <= LIMITE else None
                # As críticas por linha se referem aos bytes do manifesto entregue ao juiz.
                if not resposta_valida(resposta, lados, criterios, transformer=inicio.get("esquema") == "jim-loop/2") or medir(entrada, manifesto) != manifesto:
                    erro = erro or "protocolo"
            except (OSError, UnicodeError, _core.EntradaInvalida):
                erro = erro or "protocolo"
            if erro:
                resposta = _core.sha256_hex(dados) if 0 < len(dados) <= LIMITE else None
    return {"id": identificador, "perfil": perfil["perfil"], "papel": papel, "entrada": manifesto,
            "entrada_sha256": _core.sha256_hex(_core.json_canonico(manifesto)),
            "gabarito": real, "resposta": resposta, "erro": erro}


@contextmanager
def _adiar_interrupcao():
    # O tratador original só interrompe o loop depois da junção e do recolhimento.
    recebido = None
    anteriores = {}

    def interromper(sinal, quadro):
        nonlocal recebido
        if recebido is None:
            recebido = sinal, quadro

    try:
        if current_thread() is main_thread():
            for nome in ("SIGINT", "SIGTERM", "SIGHUP"):
                sinal = getattr(signal, nome, None)
                if sinal is not None and callable(anterior := signal.getsignal(sinal)):
                    anteriores[sinal] = anterior
                    signal.signal(sinal, interromper)
        yield lambda: recebido is not None
    finally:
        for sinal, anterior in anteriores.items():
            signal.signal(sinal, anterior)
        if recebido is not None:
            sinal, quadro = recebido
            anteriores[sinal](sinal, quadro)


def julgar_lote(juizes, inicio, artefato, inventario, alteracoes):
    if len(juizes) == 1:
        observado = julgar(juizes[0], inicio, artefato, inventario, alteracoes)
        return [] if observado is None else [observado]
    # O controle idêntico faria o primeiro julgar retornar None antes de lançar o juiz.
    if all(texto is not None and inventario.get(caminho) == _core.sha256_hex(texto.encode("utf-8"))
           for caminho, texto in alteracoes.items()):
        if medir(artefato, inventario) != inventario:
            raise ErroArquivos("R-3.13: inventário da cópia diverge da origem")
        return []

    with _adiar_interrupcao() as interrompido, TemporaryDirectory(prefix="jim-lote-") as pasta_lote:
        cancelado = Event()

        def cancelar():
            return cancelado.is_set() or interrompido()

        def executar(perfil):
            try:
                return julgar(perfil, inicio, artefato, inventario, alteracoes,
                              cancelar=cancelar, pasta_lote=pasta_lote)
            except BaseException:
                cancelado.set()
                raise

        try:
            with ThreadPoolExecutor(max_workers=len(juizes)) as pool:
                try:
                    return list(pool.map(executar, juizes))
                finally:
                    cancelado.set()
        finally:
            recolher_descendentes()
