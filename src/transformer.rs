//! Decisão experimental C0-17. Nenhum resultado eleva o veredito a PASS.
use std::collections::BTreeSet;
use crate::cadeia::{campo, chaves, exigir, inteiro, inventario, texto, veredito};
use crate::fecho::{gate_do_fecho, Veredito};
use crate::hash::sha256_hex;
use crate::json::{iguais, json_canonico, json_estrito, objeto, strip, Objeto, Valor};

const ERRO: &str = "J-L8: evidência ou checkpoint inválido";
fn t(x: &str) -> Valor { Valor::texto(x) }
fn lista(v: &Valor) -> Result<&Vec<Valor>, String> { v.como_lista().ok_or_else(|| ERRO.into()) }
fn obj(v: &Valor) -> Result<&Objeto, String> { v.como_objeto().ok_or_else(|| ERRO.into()) }
fn verdadeiro(v: &Valor) -> bool { matches!(v, Valor::Bool(true)) }

pub(crate) fn evidencia_valida(v: &Valor) -> bool {
    chaves(v, &["esperado", "observado", "reproducao", "sonda"])
        && !strip(texto(v,"reproducao")).is_empty()
        && texto(v,"reproducao").len() <= 2000
        && (matches!(campo(v,"sonda"), Valor::Nulo) || !strip(texto(v,"sonda")).is_empty())
}

pub(crate) fn validar_sondas(inicio: &Valor, criterios: &Valor) -> Result<(), String> {
    let sondas = lista(campo(inicio,"sondas"))?;
    exigir(sondas.len() <= 8, ERRO)?;
    let mut ids = BTreeSet::new();
    for s in sondas {
        let id = texto(s,"id");
        let script = texto(s,"script_utf8");
        let indice = inteiro(s,"indice");
        exigir(chaves(s,&["id","criterio","indice","script_utf8","script_sha256","esperado","timeout_s"])
            && !id.is_empty() && id.len() <= 64 && id.chars().all(|c| c.is_ascii_alphanumeric() || c == '_' || c == '-')
            && ids.insert(id) && !script.is_empty() && script.len() <= 32768
            && sha256_hex(script.as_bytes()) == texto(s,"script_sha256")
            && campo(s,"esperado").como_objeto().is_some()
            && (1..=120).contains(&inteiro(s,"timeout_s"))
            && indice > 0 && campo(campo(criterios,texto(s,"criterio")),"controles_negativos")
                .como_lista().is_some_and(|l| indice as usize <= l.len()),ERRO)?;
    }
    Ok(())
}

fn observacao(o: &Valor, controle: bool) -> Result<Option<Valor>, String> {
    exigir(chaves(o,&["exit_code","stdout","stderr","integro","alterado"])
        && campo(o,"exit_code").como_int().is_some()
        && campo(o,"stdout").como_texto().is_some()
        && campo(o,"stderr").como_texto().is_some()
        && texto(o,"stdout").len() <= 8192 && texto(o,"stderr").len() <= 8192
        && matches!(campo(o,"integro"),Valor::Bool(_))
        && matches!(campo(o,"alterado"),Valor::Bool(_)), ERRO)?;
    if !verdadeiro(campo(o,"integro")) || verdadeiro(campo(o,"alterado")) != controle
        || inteiro(o,"exit_code") != 0 { return Ok(None); }
    Ok(texto(o,"stdout").lines().last().and_then(|l| json_estrito(l.as_bytes()).ok())
        .filter(|v| v.como_objeto().is_some()))
}

fn par(v: &Valor, controle: bool) -> Result<Option<Valor>,String> {
    let l = lista(v)?;
    exigir(l.len() == 2, ERRO)?;
    let a = observacao(&l[0], controle)?;
    let b = observacao(&l[1], controle)?;
    Ok(match (a,b) {
        (Some(a),Some(b)) if iguais(&a,&b) && iguais(&l[0],&l[1]) => Some(a),
        _ => None
    })
}

pub(crate) fn estados(inicio: &Valor, evento: &Valor) -> Result<Valor, String> {
    let ctx = campo(evento,"loop");
    let dados = texto(ctx,"fecho_utf8").as_bytes();
    exigir(sha256_hex(dados) == texto(evento,"fecho_sha256"), ERRO)?;
    let atual = inventario(campo(ctx,"arquivos"))?.into_iter().collect::<Vec<_>>();
    let gate = gate_do_fecho(dados,texto(inicio,"contrato_utf8").as_bytes(),&atual)?;
    let fecho = json_estrito(dados)?;
    exigir(texto(&fecho,"veredito") == texto(evento,"veredito")
        && texto(&fecho,"candidato") == texto(evento,"candidato"), ERRO)?;
    let mut reprovados = Vec::new();
    let mut estados = Objeto::novo();
    for k in ["contrato","integracao"] {
        estados.inserir(&format!("gate:{k}"), t(texto(campo(&gate,k),"resultado")));
    }
    for (k,p) in obj(campo(&gate,"criterios"))?.iter() {
        let status = texto(p,"resultado");
        estados.inserir(&format!("criterio:{k}"),t(status));
        if ["FAIL","UNKNOWN"].contains(&status) {
            reprovados.push(Valor::Lista(vec![t(k),campo(p,"motivo").clone()]));
        }
    }
    if texto(evento,"veredito") != "UNPROVEN" && reprovados.is_empty() {
        let m = campo(campo(&gate,"contrato"),"motivo");
        let m = if matches!(m,Valor::Nulo) { campo(campo(&gate,"integracao"),"motivo") } else { m };
        reprovados.push(Valor::Lista(vec![Valor::Nulo,m.clone()]));
    }
    // A reconstrução usa a ordem do contrato original (que pode não ser
    // canônico); o transporte Python ordena os pares por critério.
    reprovados.sort_by_cached_key(|v| v.como_lista().and_then(|l| l.first())
        .and_then(Valor::como_texto).unwrap_or("").to_owned());
    // Compare também o conteúdo, nunca apenas a contagem.
    exigir(iguais(&Valor::Lista(reprovados),campo(ctx,"reprovados")),ERRO)?;
    let specs = lista(campo(inicio,"sondas"))?;
    let provas = lista(campo(ctx,"sondas"))?;
    exigir(specs.len() == provas.len(), ERRO)?;
    for (s,p) in specs.iter().zip(provas) {
        let id = texto(s,"id");
        exigir(chaves(p,&["id","candidato","fecho_sha256","script_sha256","real","controle"])
            && texto(p,"id") == id && texto(p,"candidato") == texto(evento,"candidato")
            && texto(p,"fecho_sha256") == texto(evento,"fecho_sha256")
            && texto(p,"script_sha256") == texto(s,"script_sha256"), ERRO)?;
        let real = par(campo(p,"real"),false)?;
        let controle = par(campo(p,"controle"),true)?;
        let esperado = campo(s,"esperado");
        let status = match (&real,&controle) {
            (Some(r),Some(c)) if !iguais(c,esperado) && !iguais(r,c) =>
                if iguais(r,esperado) { "PASS" } else { "FAIL" },
            // Para testemunhar falha, real e controle podem falhar do mesmo modo;
            // isso não distingue candidato do controle e não prova o testemunho.
            _ => "UNKNOWN",
        };
        estados.inserir(&format!("sonda:{id}"), objeto(vec![
            ("resultado",t(status)),("criterio",campo(s,"criterio").clone()),
            ("esperado",esperado.clone()),("observado",real.unwrap_or(Valor::Nulo))
        ]));
    }
    Ok(Valor::Objeto(estados))
}
fn status(v: &Valor) -> &str {
    v.como_texto().unwrap_or_else(|| texto(v,"resultado"))
}

fn entrada_memoria(c: &Valor, estados: &Valor) -> Valor {
    let e = campo(c,"evidencia");
    let id = texto(e,"sonda");
    let prova = campo(estados,&format!("sonda:{id}"));
    let confirmada = !id.is_empty() && texto(prova,"resultado") == "FAIL"
        && texto(prova,"criterio") == texto(c,"criterio")
        && iguais(campo(e,"esperado"),campo(prova,"esperado"))
        && iguais(campo(e,"observado"),campo(prova,"observado"));
    objeto(vec![("critica",c.clone()),("sonda",if confirmada { t(id) } else { Valor::Nulo })])
}
fn chave(m: &Valor) -> Vec<u8> {
    if let Some(id) = campo(m,"sonda").como_texto() { return format!("sonda:{id}").into_bytes(); }
    let c = campo(m,"critica");
    json_canonico(&objeto(vec![("criterio",campo(c,"criterio").clone()),
        ("local",campo(c,"local").clone()),("porque",campo(c,"porque").clone())]))
}

fn comparar(anterior: &Valor, atual: &Valor) -> Result<(i64,bool),String> {
    let a = obj(anterior)?;
    let b = obj(atual)?;
    exigir(a.len() == b.len() && a.chaves().all(|k| b.contem(k)), ERRO)?;
    let mut ganho = 0;
    let mut regressao = false;
    for (k,x) in a.iter() {
        let y = campo(atual,k);
        ganho += i64::from(status(x) != "PASS" && status(y) == "PASS");
        regressao |= status(x) == "PASS" && status(y) != "PASS";
    }
    Ok((ganho,regressao))
}

pub(crate) fn decidir(eventos: &[Valor], devolucao: &Valor, juizes: &[Valor],
    combinado: Veredito, inconclusiva: bool) -> Result<(Valor,Veredito),String> {
    let inicio = eventos.first().ok_or(ERRO)?;
    let evento = eventos.last().ok_or(ERRO)?;
    let estado = estados(inicio,evento)?;
    decidir_com_estados(eventos,devolucao,juizes,combinado,inconclusiva,estado)
}

// Função pura, exercitada diretamente por testes Rust; estados chegam de estados().
fn decidir_com_estados(eventos: &[Valor], devolucao: &Valor, juizes: &[Valor],
    combinado: Veredito, inconclusiva: bool, estado: Valor) -> Result<(Valor,Veredito),String> {
    let inicio = eventos.first().ok_or(ERRO)?;
    let evento = eventos.last().ok_or(ERRO)?;
    let rodada = inteiro(devolucao,"rodada");
    let anterior = eventos.get(eventos.len().saturating_sub(2)).filter(|_| rodada > 1)
        .map(|r| campo(r,"transformer")).unwrap_or(&Valor::Nulo);
    let checkpoint = campo(anterior,"checkpoint");
    let base = campo(checkpoint,"estados");
    let (ganho,regressao) = if rodada == 1 { (0,false) } else { comparar(base,&estado)? };
    let repetida = rodada > 1 && (texto(evento,"candidato") ==
        crate::cadeia::arvore_loop(&inventario(campo(inicio,"semente"))?)?
        || eventos[..eventos.len()-1].iter().skip(1).step_by(2)
            .any(|e| texto(e,"candidato") == texto(evento,"candidato")));
    let admite = !inconclusiva && !regressao && !repetida && (rodada == 1 || ganho > 0);
    let mut memoria = campo(anterior,"memoria").como_lista().cloned().unwrap_or_default();
    if admite {
        memoria.retain(|m| match campo(m,"sonda").como_texto() {
            Some(id) => status(campo(&estado,&format!("sonda:{id}"))) != "PASS",
            None => true,
        });
    }
    for c in lista(campo(devolucao,"criticas"))? {
        if texto(c,"lado") == "real" && verdadeiro(campo(c,"bloqueante")) && !texto(c,"papel").is_empty() {
            let m = entrada_memoria(c,&estado);
            if !memoria.iter().any(|ant| chave(ant) == chave(&m)) { memoria.push(m); }
        }
    }
    // UNKNOWN explícito sem ficha não se transforma em "sem bloqueio".
    for j in juizes {
        if campo(j,"erro").como_texto().is_none() && texto(campo(j,"resposta"),"veredito") == "UNKNOWN" {
            let c = objeto(vec![("criterio",t(texto(campo(inicio,"controle"),"criterio"))),
                ("local",Valor::Nulo),("porque",t("Juiz declarou UNKNOWN.")),("papel",campo(j,"papel").clone())]);
            let m = entrada_memoria(&c,&estado);
            if !memoria.iter().any(|ant| chave(ant)==chave(&m)) { memoria.push(m); }
        }
    }
    let nao_ok = obj(&estado)?.iter().filter(|(_,v)| status(v)!="PASS").count() as i64;
    let saldo = nao_ok + memoria.len() as i64;
    let motivo = if inconclusiva { "revisao_inconclusiva" }
        else if regressao { "regressao" }
        else if repetida { "arvore_repetida" }
        else if !admite { "sem_ganho" }
        else if saldo == 0 { "sem_bloqueio" }
        else if rodada >= inteiro(inicio,"orcamento_rodadas") { "orcamento" }
        else { "" };
    let escolhido = if admite { objeto(vec![
        ("rodada",Valor::Int(rodada)),("candidato",campo(evento,"candidato").clone()),
        ("fecho_sha256",campo(evento,"fecho_sha256").clone()),("estados",estado.clone())
    ]) } else { checkpoint.clone() };
    let vf = veredito(evento,"veredito")?;
    let combinado = if vf == Veredito::Unproven && (combinado == Veredito::Unknown || saldo > 0 || inconclusiva) {
        Veredito::Unknown
    } else { vf };
    Ok((objeto(vec![("admitida",Valor::Bool(admite)),("checkpoint",escolhido),
        ("estados",estado),("memoria",Valor::Lista(memoria)),
        ("progresso",objeto(vec![("saldo",Valor::Int(saldo)),
            ("ganho",if rodada==1 { Valor::Nulo } else { Valor::Int(ganho) }),
            ("motivo",if motivo.is_empty() { Valor::Nulo } else { t(motivo) }),
            ("continua",Valor::Bool(motivo.is_empty()))]))
    ]),combinado))
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn ganhos_por_estado_e_regressao() {
        let a = objeto(vec![("a",t("PASS")),("b",t("FAIL")),("c",t("UNKNOWN"))]);
        for (x,y,z,g,r) in [("PASS","PASS","UNKNOWN",1,false),("FAIL","PASS","PASS",2,true),
            ("PASS","UNKNOWN","FAIL",0,false),("UNKNOWN","FAIL","UNKNOWN",0,true)] {
            let b = objeto(vec![("a",t(x)),("b",t(y)),("c",t(z))]);
            assert_eq!(comparar(&a,&b).unwrap(),(g,r));
        }
    }
}

#[cfg(test)]
#[path = "transformer_tests.rs"]
mod direct_tests;
