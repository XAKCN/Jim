"""Prepara e supervisiona agentes em cópias descartáveis."""

from base64 import b64decode, b64encode
import json
import os
from contextlib import suppress
from ctypes import CDLL, c_ulong, get_errno, memset, string_at
from pathlib import Path
import re
from secrets import choice
import signal
import stat
import subprocess
import sys
from tempfile import TemporaryDirectory
from uuid import uuid4

from . import _core, apresentacao, executor
from .arquivos import ErroArquivos, caminho_regular, inventariar_restantes

LIMITE = 65536
PR_SET_DUMPABLE = 4
PR_SET_CHILD_SUBREAPER = 36
_preexistentes = frozenset()


def listar_filhos():
    try:
        # WNOWAIT consulta sem recolher o estado de saída.
        os.waitid(os.P_ALL, 0, os.WEXITED | os.WNOHANG | os.WNOWAIT)
    except ChildProcessError:
        return frozenset()
    return frozenset(map(int, Path("/proc/thread-self/children").read_bytes().split()))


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


def lancar(perfil, entrada, cwd, saida=None):
    argumentos = {"{entrada}": str(entrada), "{saida}": str(saida)}
    argv = [argumentos.get(a, a) for a in perfil["argv"]]
    with TemporaryDirectory(prefix="jim-env-") as pasta:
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
                    return None if processo.wait(timeout=perfil["prazo_s"]) == 0 else "exit"
                finally:
                    with suppress(ProcessLookupError):
                        os.killpg(processo.pid, signal.SIGKILL)
        except subprocess.TimeoutExpired:
            return "timeout"
        except OSError:
            return "execucao"
        finally:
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


def resposta_valida(valor, lados, criterios):
    if not (chaves(valor, "escolha veredito criticas") and valor["escolha"] in ("A", "B", "empate")
            and valor["veredito"] in (None, "UNKNOWN") and isinstance(valor["criticas"], list)
            and len(valor["criticas"]) <= 32):
        return False
    for critica in valor["criticas"]:
        if not (chaves(critica, "lado criterio local porque bloqueante tamanho")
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


def julgar(perfil, inicio, artefato, inventario, alteracoes):
    with TemporaryDirectory(prefix="jim-juiz-") as pasta:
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
            hashes = inventariar_restantes(controle, inventario)
            lados = {real: (entrada / real, inventario), outro: (controle, hashes)}
            (entrada / "regua.json").write_bytes(regua)
            manifesto = medir(entrada, ["regua.json", *(f"{real}/{p}" for p in inventario),
                                       *(f"{outro}/{p}" for p in hashes)])
            for caminho in [*sorted(entrada.rglob("*"), reverse=True), entrada]:
                if caminho.is_file():
                    caminho.chmod(0o444)
                elif caminho.is_relative_to(controle) and caminho != controle and not any(caminho.iterdir()):
                    # Uma remoção do controle pode deixar diretórios vazios fora do manifesto.
                    caminho.rmdir()
                    continue
                os.utime(caminho, (0, 0))
            saida.touch(mode=0o600)
            erro = lancar(perfil, entrada, entrada, saida)
            dados = b""
            try:
                fd = os.open(saida, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
                with os.fdopen(fd, "rb") as arquivo:
                    if stat.S_ISREG(os.fstat(fd).st_mode):
                        dados = arquivo.read(LIMITE + 1)
                resposta = _core.json_estrito(dados) if not erro and len(dados) <= LIMITE else None
                # As críticas por linha se referem aos bytes do manifesto entregue ao juiz.
                if not resposta_valida(resposta, lados, criterios) or medir(entrada, manifesto) != manifesto:
                    erro = erro or "protocolo"
            except (OSError, UnicodeError, _core.EntradaInvalida):
                erro = erro or "protocolo"
            if erro:
                resposta = _core.sha256_hex(dados) if 0 < len(dados) <= LIMITE else None
    return {"id": identificador, "perfil": perfil["perfil"], "papel": papel, "entrada": manifesto,
            "entrada_sha256": _core.sha256_hex(_core.json_canonico(manifesto)),
            "gabarito": real, "resposta": resposta, "erro": erro}
