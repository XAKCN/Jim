//! §6 de contract/SEMANTICA.md: cadeia de hashes JSONL (semântica de `cadeia`).
//! Sem I/O: quem chama lê o arquivo e grava a linha devolvida.

use std::collections::{BTreeMap, HashSet};

use crate::fecho::Veredito;
use crate::hash::{hash_fecho, sha256_hex, validar_inventario};
use crate::json::{carregar, e_hex64, id_valido, iguais, json_canonico, objeto, repr_py, Objeto, Valor};

pub const GENESE: &str = "0000000000000000000000000000000000000000000000000000000000000000";

/// Âncora como chegou do Python: ausente, fora de J-D, ou valor J-D.
#[derive(Clone, Debug)]
pub enum AncoraEntrada {
    Nenhuma,
    Malformada,
    Valor(Valor),
}

#[derive(Clone, Debug)]
pub struct VerificacaoCadeia {
    pub integra: bool,
    pub ancorada: Option<bool>,
    pub n: i64,
    pub cabeca: String,
    pub erro: Option<String>,
}

impl VerificacaoCadeia {
    pub fn para_valor(&self) -> Valor {
        objeto(vec![
            ("integra", Valor::Bool(self.integra)),
            ("ancorada", self.ancorada.map(Valor::Bool).unwrap_or(Valor::Nulo)),
            ("n", Valor::Int(self.n)),
            ("cabeca", Valor::texto(&self.cabeca)),
            ("erro", self.erro.as_deref().map(Valor::texto).unwrap_or(Valor::Nulo)),
        ])
    }
}

/// Linhas íntegras: (eventos, n, cabeça), ou o erro.
fn ler(dados: &[u8]) -> Result<(Vec<Valor>, i64, String), String> {
    if dados.is_empty() {
        return Ok((Vec::new(), 0, GENESE.to_string()));
    }
    if dados.last() != Some(&b'\n') {
        return Err("R-5.16: arquivo não termina em \\n".into());
    }
    let corpo = &dados[..dados.len() - 1];
    let mut linhas = Vec::new();
    for b in corpo.split(|c| *c == b'\n') {
        linhas.push(std::str::from_utf8(b).map_err(|_| "R-5.16: UTF-8 inválido".to_string())?);
    }
    let mut anterior = GENESE.to_string();
    let mut eventos = Vec::with_capacity(linhas.len());
    for (i0, texto) in linhas.iter().enumerate() {
        let i = i0 + 1;
        let obj = carregar(texto).map_err(|e| format!("R-5.16: linha {i}: {}", e.strip_prefix("R-5.16: ").unwrap_or(&e)))?;
        let o = match &obj {
            Valor::Objeto(o) if o.len() == 3 && ["anterior", "evento", "seq"].iter().all(|k| o.contem(k)) => o,
            _ => return Err(format!("R-5.16: linha {i}: chaves devem ser exatamente ['anterior', 'evento', 'seq']")),
        };
        let seq = o.bruto("seq").cloned().unwrap_or(Valor::Nulo);
        if !matches!(seq, Valor::Int(s) if s == i as i64) {
            return Err(format!("R-5.16: linha {i}: seq {} fora de ordem", repr_py(&seq)));
        }
        if !matches!(o.bruto("anterior"), Some(v) if v.e_texto(&anterior)) {
            return Err(format!("R-5.16: linha {i}: anterior não confere com o hash da linha {}", i - 1));
        }
        match o.bruto("evento") {
            Some(e @ Valor::Objeto(_)) => eventos.push(e.clone()),
            _ => return Err(format!("R-5.16: linha {i}: evento deve ser objeto")),
        }
        anterior = sha256_hex(texto.as_bytes());
    }
    Ok((eventos, linhas.len() as i64, anterior))
}

/// §6.2 `verificar_cadeia`. Nunca falha.
pub fn verificar_cadeia(dados: &[u8], ancora: &AncoraEntrada) -> VerificacaoCadeia {
    verificar_lido(ler_publico(dados).map(|(_, n, cabeca)| (n, cabeca)), ancora)
}

fn ler_publico(dados: &[u8]) -> Result<(Vec<Valor>, i64, String), String> {
    let lido = ler(dados)?;
    validar_revisoes(&lido.0, true)?;
    Ok(lido)
}

fn verificar_lido(lido: Result<(i64, String), String>, ancora: &AncoraEntrada) -> VerificacaoCadeia {
    let mut r = VerificacaoCadeia { integra: false, ancorada: None, n: 0, cabeca: GENESE.to_string(), erro: None };
    let (n, cabeca) = match lido {
        Ok(x) => x,
        Err(e) => {
            r.erro = Some(e);
            return r;
        }
    };
    r.integra = true;
    r.n = n;
    r.cabeca = cabeca;
    let malformada = "R-5.16: âncora deve ser {'n': int, 'cabeca': str}";
    match ancora {
        AncoraEntrada::Nenhuma => {}
        AncoraEntrada::Malformada => {
            r.ancorada = Some(false);
            r.erro = Some(malformada.into());
        }
        AncoraEntrada::Valor(a) => {
            let o = a.como_objeto();
            let an = o.and_then(|o| o.bruto("n")).and_then(|v| v.como_int());
            let ac = o.and_then(|o| o.bruto("cabeca")).and_then(|v| v.como_texto());
            match (an, ac) {
                (Some(an), Some(ac)) => {
                    let ok = an == r.n && ac == r.cabeca;
                    r.ancorada = Some(ok);
                    if !ok {
                        r.erro = Some("R-5.16: âncora não confere: linhas removidas ou acrescentadas fora da cadeia".into());
                    }
                }
                _ => {
                    r.ancorada = Some(false);
                    r.erro = Some(malformada.into());
                }
            }
        }
    }
    r
}

/// §6.3 `eventos_cadeia`.
pub fn eventos_cadeia(dados: &[u8], ancora: &AncoraEntrada) -> Result<Vec<Valor>, String> {
    let (eventos, n, cabeca) = ler_publico(dados).map_err(|e| {
        if e.starts_with("J-L") { e } else { format!("R-5.16: cadeia não utilizável: {e}") }
    })?;
    let v = verificar_lido(Ok((n, cabeca)), ancora);
    if v.ancorada != Some(true) {
        return Err(format!("R-5.16: cadeia não utilizável: {}", v.erro.unwrap_or_else(|| "sem âncora".into())));
    }
    Ok(eventos)
}

/// §6.4 `proxima_linha`: (linha com `\n`, n, cabeça).
pub fn proxima_linha(dados: &[u8], evento: &Valor, ancora: &AncoraEntrada) -> Result<(Vec<u8>, i64, String), String> {
    if !matches!(evento, Valor::Objeto(_)) {
        return Err("R-5.16: evento deve ser dict".into());
    }
    let (mut eventos, n, cabeca) = ler(dados)
        .map_err(|e| format!("R-5.16: cadeia quebrada, nada foi acrescentado: {e}"))?;
    let v = verificar_lido(Ok((n, cabeca)), ancora);
    if !matches!(ancora, AncoraEntrada::Nenhuma) && v.ancorada != Some(true) {
        let e = v.erro.map(|e| e.to_string()).unwrap_or_else(|| "None".into());
        return Err(format!("R-5.16: cadeia não confere com a âncora: {e}"));
    }
    eventos.push(evento.clone());
    validar_revisoes(&eventos, false)?;
    let linha = objeto(vec![
        ("seq", Valor::Int(v.n + 1)),
        ("anterior", Valor::texto(&v.cabeca)),
        ("evento", evento.clone()),
    ]);
    let texto = json_canonico(&linha);
    let s = std::str::from_utf8(&texto).map_err(|_| "R-5.16: UTF-8 inválido".to_string())?;
    carregar(s)?;
    let cabeca = sha256_hex(&texto);
    let mut out = texto;
    out.push(b'\n');
    Ok((out, v.n + 1, cabeca))
}

const L1: &str = "J-L1: esquema, ordem ou loop incompleto";
const L2: &str = "J-L2: rodada, contrato, fecho ou candidato divergente";
const L3: &str = "J-L3: identidade, perfil ou papel inválido";
const L4: &str = "J-L4: manifesto ou gabarito inválido";
const L5: &str = "J-L5: resposta ou veredito inválido";
const L6: &str = "J-L6: críticas ou devolução divergentes";
const L7: &str = "J-L7: progresso divergente";

fn campo<'a>(v: &'a Valor, k: &str) -> &'a Valor {
    v.como_objeto().and_then(|o| o.bruto(k)).unwrap_or(&Valor::Nulo)
}
fn texto<'a>(v: &'a Valor, k: &str) -> &'a str {
    campo(v, k).como_texto().unwrap_or("")
}
fn inteiro(v: &Valor, k: &str) -> i64 {
    campo(v, k).como_int().unwrap_or(0)
}
fn chaves(v: &Valor, ks: &[&str]) -> bool {
    v.como_objeto().is_some_and(|o| o.len() == ks.len() && ks.iter().all(|k| o.contem(k)))
}
fn exigir(ok: bool, erro: &'static str) -> Result<(), String> {
    if ok { Ok(()) } else { Err(erro.into()) }
}
fn hash_json(v: &Valor, lf: bool) -> String {
    let mut dados = json_canonico(v);
    if lf { dados.push(b'\n'); }
    sha256_hex(&dados)
}
fn inventario(v: &Valor) -> Result<BTreeMap<String, String>, String> {
    let pares = v.como_objeto().ok_or(L4)?.iter()
        .map(|(p, h)| (p.to_owned(), h.como_texto().unwrap_or("").to_owned())).collect::<Vec<_>>();
    validar_inventario(&pares).map_err(|_| L4)?;
    Ok(pares.into_iter().collect())
}
fn arvore_loop(arquivos: &BTreeMap<String, String>) -> Result<String, String> {
    hash_fecho(&arquivos.clone().into_iter().collect::<Vec<_>>()).map_err(|_| L2.into())
}
fn contrato_loop(inicio: &Valor) -> Result<Valor, String> {
    let dados = texto(inicio, "contrato_utf8").as_bytes();
    exigir(sha256_hex(dados) == texto(inicio, "contrato_sha256"), L2)?;
    let contrato = crate::json::json_estrito(dados).map_err(|_| L2)?;
    crate::registros::validar_contrato_com(&contrato, None).map_err(|_| L2)?;
    Ok(contrato)
}

fn controle<'a>(inicio: &Valor, criterios: &'a Valor) -> Result<&'a Objeto, String> {
    let c = campo(inicio, "controle");
    let i = inteiro(c, "indice");
    exigir(chaves(c, &["criterio", "indice"]) && i > 0, L2)?;
    campo(campo(criterios, texto(c, "criterio")), "controles_negativos").como_lista()
        .and_then(|l| usize::try_from(i - 1).ok().and_then(|i| l.get(i)))
        .and_then(Valor::como_objeto).ok_or_else(|| L2.into())
}

fn veredito(v: &Valor, k: &str) -> Result<Veredito, String> {
    match texto(v, k) {
        "FAIL" => Ok(Veredito::Fail), "UNKNOWN" => Ok(Veredito::Unknown),
        "UNPROVEN" => Ok(Veredito::Unproven), _ => Err(L5.into()),
    }
}

fn sintetica(criterio: &str, porque: &str, papel: &str) -> Valor {
    objeto(vec![
        ("lado", Valor::texto("real")), ("criterio", Valor::texto(criterio)), ("papel", Valor::texto(papel)),
        ("local", objeto(vec![("ponteiro", Valor::texto(&ponteiro(criterio)))])),
        ("porque", Valor::texto(porque)), ("bloqueante", Valor::Bool(true)),
        ("tamanho", Valor::Int(3)), ("indice", Valor::Int(0)),
    ])
}
fn ponteiro(criterio: &str) -> String {
    format!("/criterios/{}", criterio.replace('~', "~0").replace('/', "~1"))
}

fn revisar_juiz(j: &mut Valor, criterios: &Valor, nome: &str, fecho: Veredito,
                arquivos: &BTreeMap<String, String>, variante: &BTreeMap<String, String>,
                criticas: &mut Vec<Valor>) -> Result<bool, String> {
    let (real, outro) = match texto(j, "gabarito") {
        "A" => ("A", "B"), "B" => ("B", "A"), _ => return Err(L4.into()),
    };
    let entrada = campo(j, "entrada");
    let manifesto = inventario(entrada)?;
    exigir(e_hex64(texto(entrada, "regua.json")) && manifesto.len() == 1 + arquivos.len() + variante.len()
        && hash_json(entrada, false) == texto(j, "entrada_sha256"), L4)?;
    for (lado, inventario) in [(real, arquivos), (outro, variante)] {
        exigir(inventario.iter().all(|(p, h)| texto(entrada, &format!("{lado}/{p}")) == h), L4)?;
    }
    let resposta = campo(j, "resposta");
    let invalido = !matches!(campo(j, "erro"), Valor::Nulo);
    let mut rebaixa = invalido;
    if invalido {
        exigir(["protocolo", "exit", "timeout", "execucao"].contains(&texto(j, "erro"))
            && (matches!(resposta, Valor::Nulo) || resposta.como_texto().is_some_and(e_hex64)), L5)?;
    } else {
        exigir(chaves(resposta, &["escolha", "veredito", "criticas"]) && json_canonico(resposta).len() <= 65536
            && [real, outro, "empate"].contains(&texto(resposta, "escolha"))
            && (matches!(campo(resposta, "veredito"), Valor::Nulo) || texto(resposta, "veredito") == "UNKNOWN"), L5)?;
        let veto = texto(resposta, "escolha") != real;
        rebaixa = veto || texto(resposta, "veredito") == "UNKNOWN";
        let papel = texto(j, "papel");
        if veto { criticas.push(sintetica(nome, "Juiz não distinguiu o candidato do controle.", papel)); }
        let lista = campo(resposta, "criticas").como_lista().filter(|l| l.len() <= 32).ok_or(L5)?;
        for (i, critica) in lista.iter().enumerate() {
            let (lado, inventario) = match texto(critica, "lado") {
                l if l == real => ("real", arquivos), l if l == outro => ("controle", variante),
                _ => return Err(L6.into()),
            };
            let criterio = texto(critica, "criterio");
            let local = campo(critica, "local");
            let ptr = ponteiro(criterio);
            let referencia = texto(local, "ponteiro");
            let bloqueante = campo(critica, "bloqueante");
            exigir(chaves(critica, &["lado", "criterio", "local", "porque", "bloqueante", "tamanho"])
                && campo(criterios, criterio).como_objeto().is_some()
                && ((chaves(local, &["arquivo", "linha"]) && inteiro(local, "linha") > 0
                    && inventario.contains_key(texto(local, "arquivo")))
                    || (chaves(local, &["ponteiro"]) && (referencia == ptr
                        || referencia.strip_prefix(&ptr).is_some_and(|s| s.starts_with('/')))))
                && id_valido(Some(campo(critica, "porque"))) && texto(critica, "porque").len() <= 1000
                && matches!(bloqueante, Valor::Bool(_)) && (1..=3).contains(&inteiro(critica, "tamanho")), L6)?;
            rebaixa |= lado == "real" && matches!(bloqueante, Valor::Bool(true));
            let mut c = critica.como_objeto().ok_or(L6)?.clone();
            c.inserir("lado", Valor::texto(lado));
            c.inserir("papel", Valor::texto(papel));
            c.inserir("indice", Valor::Int(i as i64 + 1));
            criticas.push(Valor::Objeto(c));
        }
    }
    let efetivo = if rebaixa && fecho == Veredito::Unproven { Veredito::Unknown } else { fecho };
    if let Valor::Objeto(o) = j { o.inserir("veredito", Valor::texto(efetivo.nome())); }
    Ok(invalido)
}

fn derivar(eventos: &[Valor], criterios: &Valor, juizes: &Valor) -> Result<Valor, String> {
    let inicio = &eventos[0];
    let fecho = eventos.last().ok_or(L1)?;
    let contexto = campo(fecho, "loop");
    let rodada = inteiro(contexto, "rodada");
    let arquivos = inventario(campo(contexto, "arquivos"))?;
    let mut variante = arquivos.clone();
    for (p, texto) in controle(inicio, criterios)?.iter() {
        exigir(variante.contains_key(p), L4)?;
        if let Some(t) = texto.como_texto() { variante.insert(p.to_owned(), sha256_hex(t.as_bytes())); }
        else { variante.remove(p); }
    }
    let vf = veredito(fecho, "veredito")?;
    let identico = variante == arquivos;
    let perfis = campo(campo(inicio, "perfis"), "juizes").como_objeto().ok_or(L3)?;
    let mut juizes = juizes.como_lista().ok_or(L3)?.clone();
    exigir(juizes.len() == if vf == Veredito::Fail || identico { 0 } else { perfis.len() }, L3)?;
    let nome = texto(campo(inicio, "controle"), "criterio");
    let mut criticas = Vec::new();
    let reprovados = campo(contexto, "reprovados").como_lista().ok_or(L6)?;
    let mut unicos = HashSet::new();
    for c in reprovados {
        let c = c.como_texto().ok_or(L6)?;
        exigir(vf == Veredito::Fail && campo(criterios, c).como_objeto().is_some() && unicos.insert(c), L6)?;
        criticas.push(sintetica(c, "O fecho reprovou o critério.", ""));
    }
    if vf == Veredito::Fail && criticas.is_empty() {
        criticas.push(sintetica(nome, "O fecho reprovou a integração.", ""));
    }
    let mut papeis = HashSet::new();
    let mut inconclusiva = identico && vf != Veredito::Fail;
    let mut rebaixa = inconclusiva;
    for j in &mut juizes {
        let papel = texto(j, "papel");
        exigir(perfis.get(papel).is_some_and(|p| p.e_texto(texto(j, "perfil")))
            && papeis.insert(papel.to_owned()), L3)?;
        inconclusiva |= revisar_juiz(j, criterios, nome, vf, &arquivos, &variante, &mut criticas)?;
        rebaixa |= texto(j, "veredito") == "UNKNOWN";
    }
    let combinado = if rebaixa && vf == Veredito::Unproven { Veredito::Unknown } else { vf };
    let bloqueia = |c: &Valor| matches!(campo(c, "bloqueante"), Valor::Bool(true));
    criticas.sort_by_cached_key(|c| (
        texto(c, "lado") != "real", !bloqueia(c), -inteiro(c, "tamanho"), texto(c, "criterio").to_owned(),
        json_canonico(campo(c, "local")), texto(c, "papel").to_owned(), inteiro(c, "indice"),
    ));
    let mut tamanhos = BTreeMap::new();
    for c in criticas.iter().filter(|c| texto(c, "lado") == "real" && bloqueia(c)) {
        let maximo = tamanhos.entry(texto(c, "criterio")).or_insert(0);
        *maximo = (*maximo).max(inteiro(c, "tamanho"));
    }
    let saldo = tamanhos.values().sum::<i64>();
    let ganho = if rodada == 1 { Valor::Nulo } else {
        let candidato = texto(fecho, "candidato");
        let anteriores = &eventos[..eventos.len() - 1];
        let repetido = candidato == arvore_loop(&inventario(campo(inicio, "semente"))?)?
            || anteriores.iter().skip(1).step_by(2).any(|f| texto(f, "candidato") == candidato);
        let anterior = inteiro(campo(anteriores.last().ok_or(L1)?, "progresso"), "saldo");
        Valor::Int(if repetido { 0 } else { (anterior - saldo).max(0) })
    };
    let motivo = if saldo == 0 { "sem_bloqueio" } else if ganho.como_int() == Some(0) { "sem_ganho" }
        else if campo(inicio, "orcamento_rodadas").como_int().is_some_and(|n| rodada >= n) { "orcamento" }
        else if inconclusiva { "revisao_inconclusiva" } else { "" };
    let devolucao = objeto(vec![("rodada", Valor::Int(rodada)), ("fecho_sha256", campo(fecho, "fecho_sha256").clone()),
                               ("criticas", Valor::Lista(criticas))]);
    let mut revisao = devolucao.como_objeto().ok_or(L6)?.clone();
    let autor = campo(contexto, "construtor");
    for (k, v) in [
        ("tipo", Valor::texto("revisao")), ("contrato_sha256", campo(inicio, "contrato_sha256").clone()),
        ("construtor", objeto(vec![("id", campo(autor, "id").clone()), ("perfil", campo(autor, "perfil").clone())])),
        ("juizes", Valor::Lista(juizes)),
        ("veredito_fecho", Valor::texto(vf.nome())), ("veredito_combinado", Valor::texto(combinado.nome())),
        ("devolucao_sha256", Valor::texto(&hash_json(&devolucao, true))),
        ("progresso", objeto(vec![("saldo", Valor::Int(saldo)), ("ganho", ganho),
            ("motivo", if motivo.is_empty() { Valor::Nulo } else { Valor::texto(motivo) }),
            ("continua", Valor::Bool(motivo.is_empty()))])),
    ] { revisao.inserir(k, v); }
    Ok(Valor::Objeto(revisao))
}

/// Confere eventos reservados do loop. A escrita também aceita prefixos em andamento.
pub fn validar_revisoes(eventos: &[Valor], exigir_terminal: bool) -> Result<(), String> {
    let Some(inicio) = eventos.first() else { return Ok(()); };
    if texto(inicio, "tipo") != "loop" {
        return exigir(!eventos.iter().any(|e| matches!(texto(e, "tipo"), "loop" | "revisao")
            || (texto(e, "tipo") == "fecho" && e.como_objeto().is_some_and(|o| o.contem("loop")))), L1);
    }
    exigir(chaves(inicio, &["tipo", "esquema", "id", "meta", "contrato_utf8", "contrato_sha256",
        "controle", "perfis", "orcamento_rodadas", "semente"]) && texto(inicio, "esquema") == "jim-loop/1"
        && id_valido(Some(campo(inicio, "id"))) && campo(inicio, "meta").como_texto().is_some()
        && (matches!(campo(inicio, "orcamento_rodadas"), Valor::Nulo) || inteiro(inicio, "orcamento_rodadas") > 0), L1)?;
    let contrato = contrato_loop(inicio)?;
    let criterios = campo(&contrato, "criterios");
    controle(inicio, criterios)?;
    let perfis = campo(inicio, "perfis");
    let papeis = campo(perfis, "juizes").como_objeto().ok_or(L3)?;
    let mut nomes = HashSet::from([texto(perfis, "construtor")]);
    exigir(chaves(perfis, &["construtor", "juizes"]) && id_valido(Some(campo(perfis, "construtor")))
        && (1..=3).contains(&papeis.len()) && papeis.iter().all(|(k, v)| !crate::json::strip(k).is_empty()
            && id_valido(Some(v)) && nomes.insert(v.como_texto().unwrap_or(""))), L3)?;
    let mut ids = HashSet::new();
    let mut registrar = |a: &Valor| exigir(id_valido(Some(campo(a, "id"))) && ids.insert(texto(a, "id").to_owned()), L3);
    let mut fonte = campo(inicio, "semente");
    arvore_loop(&inventario(fonte)?)?;
    let mut feedback = Valor::Nulo;
    let mut continua = true;
    for (i, par) in eventos[1..].chunks(2).enumerate() {
        let fecho = &par[0];
        let ctx = campo(fecho, "loop");
        let autor = campo(ctx, "construtor");
        let rodada = i as i64 + 1;
        exigir(continua && texto(fecho, "tipo") == "fecho"
            && chaves(fecho, &["tipo", "fecho_sha256", "candidato", "veredito", "loop"]) && chaves(ctx, &["rodada", "contrato_sha256",
            "arquivos", "construtor", "reprovados"]), L1)?;
        exigir(inteiro(ctx, "rodada") == rodada && texto(ctx, "contrato_sha256") == texto(inicio, "contrato_sha256")
            && e_hex64(texto(fecho, "fecho_sha256"))
            && texto(fecho, "candidato") == arvore_loop(&inventario(campo(ctx, "arquivos"))?)?, L2)?;
        exigir(chaves(autor, &["id", "perfil", "entrada_sha256", "criticas_recebidas_sha256"])
            && texto(autor, "perfil") == texto(perfis, "construtor"), L3)?;
        registrar(autor)?;
        veredito(fecho, "veredito")?;
        exigir(iguais(campo(autor, "criticas_recebidas_sha256"), &feedback), L6)?;
        let entrada = objeto(vec![("meta", campo(inicio, "meta").clone()), ("rodada", Valor::Int(rodada))]);
        let mut manifesto = Objeto::novo();
        manifesto.inserir("entrada.json", Valor::texto(&hash_json(&entrada, true)));
        manifesto.inserir("contrato.json", campo(inicio, "contrato_sha256").clone());
        if i > 0 { manifesto.inserir("criticas.json", feedback.clone()); }
        for (p, h) in fonte.como_objeto().ok_or(L4)?.iter() {
            manifesto.inserir(&format!("artefato/{p}"), h.clone());
        }
        exigir(texto(autor, "entrada_sha256") == hash_json(&Valor::Objeto(manifesto), false), L4)?;
        fonte = campo(ctx, "arquivos");
        let Some(r) = par.get(1) else { return exigir(!exigir_terminal, L1); };
        exigir(texto(r, "tipo") == "revisao", L1)?;
        let juizes = campo(r, "juizes");
        for j in juizes.como_lista().ok_or(L3)? {
            exigir(chaves(j, &["id", "perfil", "papel", "entrada", "entrada_sha256", "gabarito", "resposta",
                "erro", "veredito"]), L3)?;
            registrar(j)?;
        }
        let esperado = derivar(&eventos[..2 * i + 2], criterios, juizes)?;
        for (k, erro) in [("juizes", L5), ("veredito_fecho", L5), ("veredito_combinado", L5),
            ("criticas", L6), ("devolucao_sha256", L6), ("progresso", L7)] {
            exigir(iguais(campo(r, k), campo(&esperado, k)), erro)?;
        }
        exigir(iguais(r, &esperado), L2)?;
        feedback = campo(r, "devolucao_sha256").clone();
        continua = matches!(campo(campo(r, "progresso"), "continua"), Valor::Bool(true));
    }
    exigir(!exigir_terminal || !continua, L1)
}

pub fn preparar_revisao(dados: &[u8], observado: &Valor) -> Result<Valor, String> {
    let (eventos, _, _) = ler(dados)?;
    exigir(eventos.len() >= 2 && eventos.len() % 2 == 0 && texto(&eventos[0], "tipo") == "loop", L1)?;
    validar_revisoes(&eventos, false)?;
    let contrato = contrato_loop(&eventos[0])?;
    derivar(&eventos, campo(&contrato, "criterios"), observado)
}

#[cfg(test)]
mod testes {
    use super::*;
    use crate::gate::testes::j;

    fn anc(n: i64, c: &str) -> AncoraEntrada {
        AncoraEntrada::Valor(objeto(vec![("n", Valor::Int(n)), ("cabeca", Valor::texto(c))]))
    }

    fn cadeia2() -> (Vec<u8>, String) {
        let (l1, _, _) = proxima_linha(b"", &j(r#"{"texto": "ação", "n": 1.5, "l": [null, true]}"#), &AncoraEntrada::Nenhuma).unwrap();
        let (l2, _, c2) = proxima_linha(&l1, &j(r#"{"i": 2}"#), &AncoraEntrada::Nenhuma).unwrap();
        ([l1, l2].concat(), c2)
    }

    #[test]
    fn vetor_6_1() {
        let (l1, n, c) = proxima_linha(b"", &j(r#"{"texto": "ação", "n": 1.5, "l": [null, true]}"#), &AncoraEntrada::Nenhuma).unwrap();
        assert_eq!(
            String::from_utf8(l1.clone()).unwrap(),
            format!("{{\"anterior\":\"{GENESE}\",\"evento\":{{\"l\":[null,true],\"n\":1.5,\"texto\":\"ação\"}},\"seq\":1}}\n")
        );
        assert_eq!((n, c.as_str()), (1, "6d114df273aba50d44a82f71dbbcb971df099e81feadbc3aa88ab985ebf522e9"));
        let (_, n2, c2) = proxima_linha(&l1, &j(r#"{"i": 2}"#), &anc(1, &c)).unwrap();
        assert_eq!((n2, c2.as_str()), (2, "b03936983a4442a04a2fdd32696f89db38a13d7826133981b01a32f8a3abfd53"));
    }

    #[test]
    fn integra_e_ancora() {
        let (d, c) = cadeia2();
        let v = verificar_cadeia(&d, &anc(2, &c));
        assert!(v.integra && v.ancorada == Some(true) && v.erro.is_none() && v.n == 2);
        let v = verificar_cadeia(&d, &AncoraEntrada::Nenhuma);
        assert!(v.integra && v.ancorada.is_none());
        let v = verificar_cadeia(b"", &AncoraEntrada::Nenhuma);
        assert!(v.integra && v.n == 0 && v.cabeca == GENESE);
        // divergente em n e em cabeça
        for a in [anc(3, &c), anc(2, GENESE)] {
            let v = verificar_cadeia(&d, &a);
            assert_eq!(v.ancorada, Some(false));
            assert_eq!(v.erro.as_deref(), Some("R-5.16: âncora não confere: linhas removidas ou acrescentadas fora da cadeia"));
        }
        // remoção da última linha
        let corte = d.iter().position(|b| *b == b'\n').unwrap() + 1;
        let v = verificar_cadeia(&d[..corte], &anc(2, &c));
        assert!(v.integra && v.ancorada == Some(false));
        // âncora malformada
        for a in [
            AncoraEntrada::Valor(j(r#"{"n": true, "cabeca": "x"}"#)),
            AncoraEntrada::Valor(j(r#"{"n": 1, "cabeca": 5}"#)),
            AncoraEntrada::Valor(j("[1, 2]")),
            AncoraEntrada::Malformada,
        ] {
            let v = verificar_cadeia(&d, &a);
            assert!(v.integra);
            assert_eq!(v.ancorada, Some(false));
            assert_eq!(v.erro.as_deref(), Some("R-5.16: âncora deve ser {'n': int, 'cabeca': str}"));
        }
        // eventos
        let ev = eventos_cadeia(&d, &anc(2, &c)).unwrap();
        assert_eq!(ev.len(), 2);
        assert_eq!(eventos_cadeia(&d, &AncoraEntrada::Nenhuma).unwrap_err(), "R-5.16: cadeia não utilizável: sem âncora");
        assert!(eventos_cadeia(&d, &anc(1, &c)).unwrap_err().starts_with("R-5.16: cadeia não utilizável: R-5.16: âncora não confere"));
    }

    fn erro(d: &[u8]) -> String {
        let v = verificar_cadeia(d, &anc(1, GENESE));
        assert!(!v.integra && v.ancorada.is_none() && v.n == 0 && v.cabeca == GENESE);
        v.erro.unwrap()
    }

    #[test]
    fn quebras() {
        let (d, _) = cadeia2();
        assert_eq!(erro(&d[..d.len() - 1]), "R-5.16: arquivo não termina em \\n");
        // UTF-8 inválido na linha 3 com JSON ruim na linha 1: UTF-8 primeiro
        assert_eq!(erro(b"{ruim\n{}\n\xff\n"), "R-5.16: UTF-8 inválido");
        assert_eq!(erro(b"{ruim\n"), "R-5.16: linha 1: JSON inválido");
        assert_eq!(erro(b"\n"), "R-5.16: linha 1: JSON inválido");
        let g = GENESE;
        let l = |s: String| format!("{s}\n").into_bytes();
        assert_eq!(erro(&l(format!(r#"{{"anterior":"{g}","evento":{{}},"seq":1,"x":1}}"#))), "R-5.16: linha 1: chaves devem ser exatamente ['anterior', 'evento', 'seq']");
        assert_eq!(erro(&l(format!(r#"{{"anterior":"{g}","evento":{{}}}}"#))), "R-5.16: linha 1: chaves devem ser exatamente ['anterior', 'evento', 'seq']");
        for (s, r) in [("true", "True"), ("1.0", "1.0"), ("\"1\"", "'1'"), ("2", "2")] {
            assert_eq!(erro(&l(format!(r#"{{"anterior":"{g}","evento":{{}},"seq":{s}}}"#))), format!("R-5.16: linha 1: seq {r} fora de ordem"));
        }
        assert_eq!(erro(&l(format!(r#"{{"anterior":"{}","evento":{{}},"seq":1}}"#, "1".repeat(64)))), "R-5.16: linha 1: anterior não confere com o hash da linha 0");
        assert_eq!(erro(&l(format!(r#"{{"anterior":"{g}","evento":[],"seq":1}}"#))), "R-5.16: linha 1: evento deve ser objeto");
        assert_eq!(erro(&l(format!(r#"{{"anterior":"{g}","evento":{{"a":1,"a":2}},"seq":1}}"#))), "R-5.16: linha 1: objeto com chave repetida (C4-4)");
        // CRLF: \r é espaço JSON e entra no hash
        let crlf = format!("{{\"anterior\":\"{g}\",\"evento\":{{}},\"seq\":1}}\r\n").into_bytes();
        let v = verificar_cadeia(&crlf, &AncoraEntrada::Nenhuma);
        assert!(v.integra);
        assert_eq!(v.cabeca, sha256_hex(&crlf[..crlf.len() - 1]));
        // edição no meio
        let d2 = String::from_utf8(d.clone()).unwrap().replace("\"i\":2", "\"i\":3").into_bytes();
        assert_ne!(d2, d);
        let v = verificar_cadeia(&d2, &AncoraEntrada::Nenhuma);
        assert!(v.integra); // a última linha muda só a cabeça
        let mut d3 = d.clone();
        let p = d3.iter().position(|b| *b == b'5').unwrap();
        d3[p] = b'6';
        assert_eq!(erro(&d3), "R-5.16: linha 2: anterior não confere com o hash da linha 1");
    }

    #[test]
    fn loop_reserva_eventos_e_recusa_cadeias_fora_de_ordem() {
        let inicio = j(r#"{"tipo":"loop","esquema":"jim-loop/1","id":"l","meta":"x",
            "contrato_utf8":"","contrato_sha256":"","controle":null,"perfis":null,
            "orcamento_rodadas":null,"semente":{}}"#);
        assert!(proxima_linha(b"", &inicio, &AncoraEntrada::Nenhuma).unwrap_err().starts_with("J-L2"));
        for reservado in [j(r#"{"tipo":"revisao"}"#), j(r#"{"tipo":"fecho","loop":null}"#)] {
            assert!(proxima_linha(b"", &reservado, &AncoraEntrada::Nenhuma).unwrap_err().starts_with("J-L1"));
        }
        let (mut dados, _) = cadeia2();
        assert!(proxima_linha(&dados, &inicio, &AncoraEntrada::Nenhuma).unwrap_err().starts_with("J-L1"));
        dados.clear();
        dados.extend_from_slice(format!("{{\"seq\":1,\"anterior\":\"{GENESE}\",\"evento\":{{\"tipo\":\"revisao\"}}}}\n").as_bytes());
        assert!(erro(&dados).starts_with("J-L1"));
    }

    #[test]
    fn proxima_recusas() {
        let (d, c) = cadeia2();
        assert_eq!(proxima_linha(&d, &j("[]"), &AncoraEntrada::Nenhuma).unwrap_err(), "R-5.16: evento deve ser dict");
        assert_eq!(proxima_linha(b"x", &j("{}"), &AncoraEntrada::Nenhuma).unwrap_err(), "R-5.16: cadeia quebrada, nada foi acrescentado: R-5.16: arquivo não termina em \\n");
        assert!(proxima_linha(&d, &j("{}"), &anc(1, &c)).unwrap_err().starts_with("R-5.16: cadeia não confere com a âncora: R-5.16: âncora não confere"));
        assert!(proxima_linha(&d, &j("{}"), &AncoraEntrada::Malformada).unwrap_err().starts_with("R-5.16: cadeia não confere com a âncora: R-5.16: âncora deve ser"));
        // profundidade 64 no evento dá 65 na linha
        let fundo = format!("{}{}", "[".repeat(63), "]".repeat(63));
        let ev = j(&format!("{{\"x\": {fundo}}}"));
        assert_eq!(proxima_linha(b"", &ev, &AncoraEntrada::Nenhuma).unwrap_err(), "R-5.16: mais de 64 níveis de aninhamento");
        let ok = j(&format!("{{\"x\": {}{}}}", "[".repeat(62), "]".repeat(62)));
        assert!(proxima_linha(b"", &ok, &AncoraEntrada::Nenhuma).is_ok());
    }
}
