//! Testes diretos da decisão Rust de C0-17, sem adaptar ou chamar modelos.
use super::*;
use crate::cadeia::arvore_loop;
use crate::fecho::{montar_fecho, selo_de, FechoMontado};
use crate::registros::testes::{H1, H2};

fn j(s: &str) -> Valor {
    json_estrito(s.as_bytes()).unwrap()
}

fn substituir(v: &Valor, k: &str, novo: Valor) -> Valor {
    let mut o = v.como_objeto().unwrap().clone();
    o.inserir(k, novo);
    Valor::Objeto(o)
}

fn arvore(inv: &Valor) -> String {
    arvore_loop(&inventario(inv).unwrap()).unwrap()
}

fn origem(orcamento: i64) -> Valor {
    objeto(vec![
        ("semente", objeto(vec![("t.py", t(H1))])),
        ("orcamento_rodadas", Valor::Int(orcamento)),
        ("controle", objeto(vec![("criterio", t("t"))])),
    ])
}

fn tentativa(candidato: &str, vf: Veredito) -> Valor {
    objeto(vec![
        ("candidato", t(candidato)),
        ("fecho_sha256", t(H2)),
        ("veredito", t(vf.nome())),
    ])
}

fn outro_candidato(hex: char) -> String {
    arvore(&objeto(vec![("t.py", t(&hex.to_string().repeat(64)))]))
}

fn devolucao(n: i64, criticas: Vec<Valor>) -> Valor {
    objeto(vec![("rodada", Valor::Int(n)), ("criticas", Valor::Lista(criticas))])
}

fn decisoes(
    eventos: &[Valor],
    n: i64,
    estados: Valor,
    criticas: Vec<Valor>,
    juizes: &[Valor],
    inconclusiva: bool,
) -> (Valor, Veredito) {
    let d = decidir_com_estados(
        eventos,
        &devolucao(n, criticas),
        juizes,
        Veredito::Unproven,
        inconclusiva,
        estados,
    )
    .unwrap();
    assert_ne!(d.1, Veredito::Pass, "C0-17 não produz PASS público");
    d
}

fn estado(a: &str, b: &str) -> Valor {
    objeto(vec![("criterio:t", t(a)), ("criterio:u", t(b))])
}

fn rodada_seguinte(eventos: &[Valor], decisao: &Valor, candidato: &str) -> Vec<Valor> {
    let mut proximos = eventos.to_vec();
    proximos.push(objeto(vec![("tipo", t("revisao")), ("transformer", decisao.clone())]));
    proximos.push(tentativa(candidato, Veredito::Unproven));
    proximos
}

fn motivo(d: &Valor) -> &str {
    texto(campo(d, "progresso"), "motivo")
}

fn ganho(d: &Valor) -> Option<i64> {
    campo(campo(d, "progresso"), "ganho").como_int()
}

fn saldo(d: &Valor) -> i64 {
    inteiro(campo(d, "progresso"), "saldo")
}

fn memoria(d: &Valor) -> &Vec<Valor> {
    campo(d, "memoria").como_lista().unwrap()
}

fn admitida(d: &Valor) -> bool {
    verdadeiro(campo(d, "admitida"))
}

fn continua(d: &Valor) -> bool {
    verdadeiro(campo(campo(d, "progresso"), "continua"))
}

fn checkpoint(d: &Valor, candidato: &str, rodada: i64, estados: &Valor) {
    let cp = campo(d, "checkpoint");
    assert_eq!(texto(cp, "candidato"), candidato);
    assert_eq!(texto(cp, "fecho_sha256"), H2);
    assert_eq!(inteiro(cp, "rodada"), rodada);
    assert!(iguais(campo(cp, "estados"), estados));
}

#[test]
fn base_conclusiva_admitida_com_bloqueio_sem_elevar_veredito() {
    let n = outro_candidato('2');
    let s = estado("FAIL", "UNKNOWN");
    let (d, v) = decisoes(&[origem(4), tentativa(&n, Veredito::Fail)], 1, s.clone(), vec![], &[], false);
    assert!(admitida(&d) && continua(&d));
    assert_eq!(ganho(&d), None);
    assert_eq!(saldo(&d), 2);
    assert_eq!(v, Veredito::Fail);
    checkpoint(&d, &n, 1, &s);
}

#[test]
fn revisao_inconclusiva_nao_admite_nem_cria_checkpoint() {
    let n = outro_candidato('2');
    let (d, v) = decisoes(&[origem(4), tentativa(&n, Veredito::Unproven)], 1,
        estado("PASS", "PASS"), vec![], &[], true);
    assert!(!admitida(&d) && !continua(&d));
    assert_eq!(motivo(&d), "revisao_inconclusiva");
    assert!(matches!(campo(&d, "checkpoint"), Valor::Nulo));
    assert_eq!(v, Veredito::Unknown);
}

#[test]
fn revisao_inconclusiva_posterior_preserva_checkpoint_mesmo_com_ganho() {
    let c1 = outro_candidato('2');
    let c2 = outro_candidato('3');
    let eventos = vec![origem(4), tentativa(&c1, Veredito::Unproven)];
    let inicial = estado("FAIL", "PASS");
    let (d1, _) = decisoes(&eventos, 1, inicial.clone(), vec![], &[], false);
    let (d2, v) = decisoes(&rodada_seguinte(&eventos,&d1,&c2), 2,
        estado("PASS", "PASS"), vec![], &[], true);
    assert_eq!(ganho(&d2), Some(1));
    assert_eq!(motivo(&d2), "revisao_inconclusiva");
    assert!(!admitida(&d2));
    assert_eq!(v, Veredito::Unknown);
    checkpoint(&d2, &c1, 1, &inicial);
}

#[test]
fn repeticao_da_semente_ou_de_rodada_anterior_nao_admite() {
    let origem = origem(4);
    let semente = arvore(campo(&origem, "semente"));
    let c1 = outro_candidato('2');
    let eventos = vec![origem, tentativa(&c1, Veredito::Unproven)];
    let inicial = estado("FAIL", "PASS");
    let (d1, _) = decisoes(&eventos, 1, inicial.clone(), vec![], &[], false);
    for repetida in [&semente, &c1] {
        let (d2, _) = decisoes(&rodada_seguinte(&eventos, &d1, repetida), 2,
            estado("PASS","PASS"), vec![], &[], false);
        assert!(!admitida(&d2) && !continua(&d2));
        assert_eq!(motivo(&d2), "arvore_repetida");
        checkpoint(&d2, &c1, 1, &inicial);
    }
}

#[test]
fn regressao_veta_ate_ganho_positivo() {
    let c1 = outro_candidato('2');
    let c2 = outro_candidato('3');
    let eventos = vec![origem(4), tentativa(&c1, Veredito::Unproven)];
    let inicial = estado("PASS","FAIL");
    let (d1, _) = decisoes(&eventos, 1, inicial.clone(), vec![], &[], false);
    let (d2, _) = decisoes(&rodada_seguinte(&eventos,&d1,&c2), 2,
        estado("UNKNOWN","PASS"),vec![], &[], false);
    assert_eq!(ganho(&d2), Some(1));
    assert_eq!(motivo(&d2), "regressao");
    assert!(!admitida(&d2) && !continua(&d2));
    checkpoint(&d2,&c1,1,&inicial);
}

#[test]
fn ganho_parcial_admite_e_sem_ganho_posterior_nao_substitui() {
    let c1 = outro_candidato('2');
    let c2 = outro_candidato('3');
    let c3 = outro_candidato('4');
    let e1 = vec![origem(4), tentativa(&c1, Veredito::Unproven)];
    let (d1, _) = decisoes(&e1, 1, estado("FAIL","UNKNOWN"), vec![], &[], false);
    let e2 = rodada_seguinte(&e1,&d1,&c2);
    let parcial = estado("PASS","UNKNOWN");
    let (d2,v) = decisoes(&e2,2,parcial.clone(),vec![], &[],false);
    assert!(admitida(&d2) && continua(&d2));
    assert_eq!(ganho(&d2), Some(1));
    assert_eq!(saldo(&d2), 1);
    assert_eq!(v, Veredito::Unknown);
    checkpoint(&d2,&c2,2,&parcial);
    let (d3, _) = decisoes(&rodada_seguinte(&e2,&d2,&c3),3,
        estado("PASS","FAIL"),vec![], &[],false);
    assert_eq!(motivo(&d3),"sem_ganho");
    assert_eq!(ganho(&d3),Some(0));
    assert!(!admitida(&d3));
    checkpoint(&d3,&c2,2,&parcial);
}

#[test]
fn estados_diferentes_nao_podem_simular_ganho() {
    let c1 = outro_candidato('2');
    let c2 = outro_candidato('3');
    let eventos = vec![origem(4), tentativa(&c1, Veredito::Unproven)];
    let (d1, _) = decisoes(&eventos,1,estado("FAIL","PASS"),vec![], &[],false);
    assert!(decidir_com_estados(&rodada_seguinte(&eventos,&d1,&c2),
        &devolucao(2,vec![]), &[], Veredito::Unproven, false,
        objeto(vec![("criterio:t",t("PASS")),("inventado",t("PASS"))])).is_err());
}

#[test]
fn parada_por_orcamento_e_por_ausencia_de_bloqueio() {
    let c = outro_candidato('2');
    for (s, esperado, vf) in [
        (estado("FAIL","PASS"), "orcamento",Veredito::Unknown),
        (estado("PASS","PASS"), "sem_bloqueio",Veredito::Unproven),
    ] {
        let (d,v) = decisoes(&[origem(1),tentativa(&c,Veredito::Unproven)],
            1,s,vec![], &[],false);
        assert!(admitida(&d) && !continua(&d));
        assert_eq!(motivo(&d),esperado);
        assert_eq!(v,vf);
    }
}

fn critica(sonda: Option<&str>, observado: Valor) -> Valor {
    objeto(vec![
        ("criterio", t("t")), ("local", t("t.py:1")), ("porque", t("comportamento divergente")),
        ("papel", t("primario")), ("lado", t("real")), ("bloqueante", Valor::Bool(true)),
        ("evidencia", objeto(vec![
            ("esperado",j(r#"{"ok":true}"#)), ("observado",observado),
            ("reproducao", t("fixture determinístico")),
            ("sonda", sonda.map(t).unwrap_or(Valor::Nulo))
        ])),
    ])
}

fn com_sonda(gate: &str, resultado: &str) -> Valor {
    objeto(vec![
        ("criterio:t",t(gate)),
        ("sonda:p",objeto(vec![
            ("resultado",t(resultado)), ("criterio",t("t")),
            ("esperado",j(r#"{"ok":true}"#)),
            ("observado",j(if resultado == "PASS" { r#"{"ok":true}"# } else { r#"{"ok":false}"# }))
        ])),
    ])
}

#[test]
fn memoria_sem_sonda_confirmada_e_unknown_sem_ficha_nao_somem() {
    let c1 = outro_candidato('2');
    let c2 = outro_candidato('3');
    let e1 = vec![origem(4),tentativa(&c1,Veredito::Unproven)];
    // Evidência mismatch: mesmo ID, mas observado não coincide com a prova.
    let c = critica(Some("p"),j(r#"{"ok":"diferente"}"#));
    let juiz = objeto(vec![
        ("papel",t("secundario")),("erro",Valor::Nulo),
        ("resposta",objeto(vec![("veredito",t("UNKNOWN"))]))
    ]);
    let (d1,v1) = decisoes(&e1,1,com_sonda("FAIL","FAIL"),vec![c.clone(), c], &[juiz],false);
    assert_eq!(memoria(&d1).len(),2,"crítica duplicada não multiplica memória");
    assert!(memoria(&d1).iter().all(|m| matches!(campo(m,"sonda"),Valor::Nulo)));
    assert_eq!(v1,Veredito::Unknown);
    let (d2,v2) = decisoes(&rodada_seguinte(&e1,&d1,&c2),2,
        com_sonda("PASS","PASS"),vec![], &[],false);
    assert!(admitida(&d2));
    assert_eq!(saldo(&d2),2);
    assert_eq!(memoria(&d2).len(),2);
    assert_eq!(v2,Veredito::Unknown);
}

#[test]
fn memoria_com_testemunho_resolve_so_em_candidato_admitido() {
    let c1 = outro_candidato('2');
    let c2 = outro_candidato('3');
    let c3 = outro_candidato('4');
    let e1 = vec![origem(4),tentativa(&c1,Veredito::Unproven)];
    let c = critica(Some("p"),j(r#"{"ok":false}"#));
    let outra = substituir(&c,"porque",t("mesma sonda, outra descrição"));
    let inicial = com_sonda("PASS","FAIL");
    let (d1,_) = decisoes(&e1,1,inicial.clone(),vec![c,outra], &[],false);
    assert_eq!(memoria(&d1).len(),1,"testemunhos confirmados deduplicam por ID");
    assert_eq!(texto(&memoria(&d1)[0],"sonda"),"p");

    let (ruim,_) = decisoes(&rodada_seguinte(&e1,&d1,&c2),2,
        com_sonda("FAIL","PASS"),vec![], &[],false);
    assert!(!admitida(&ruim));
    assert_eq!(motivo(&ruim),"regressao");
    assert_eq!(memoria(&ruim).len(),1,"sonda PASS na tentativa rejeitada não resolve memória");
    checkpoint(&ruim,&c1,1,&inicial);

    let (boa,v) = decisoes(&rodada_seguinte(&e1,&d1,&c3),2,
        com_sonda("PASS","PASS"),vec![], &[],false);
    assert!(admitida(&boa));
    assert!(memoria(&boa).is_empty());
    assert_eq!(motivo(&boa),"sem_bloqueio");
    assert_eq!(v,Veredito::Unproven);
}

// A partir daqui, usa fecho montado e gate reais, não injeção de estados.
const CONTRATO: &str = r#"{"esquema":"jim-contrato/1","versao":"v1","data_referencia":"2026-01-10",
    "arquivos":["t.py","dados.txt"],"criterios":{"t":{"comando":["t.py"],"aceitos":["execucao"],
    "severidade":"alta","reprova":"falha","esperado":{"ok":true},
    "controles_negativos":[{"dados.txt":"lixo"}]}}}"#;

fn arquivos() -> Valor {
    objeto(vec![("t.py",t(H1)),("dados.txt",t(H2))])
}
fn fecho() -> FechoMontado {
    let inv = inventario(&arquivos()).unwrap().into_iter().collect();
    let exs = j(r#"[{"criterio":"t","comando":["python","t.py"],"exit_code":0,
        "stdout":"{\"ok\":true}\n","stderr":"","duracao_s":0.25,"controles_negativos":[
        {"alterado":true,"exit_code":1,"stdout":"{\"ok\":false}","stderr":""}]}]"#);
    let m = montar_fecho(CONTRATO.as_bytes(),"jim.json",&exs,&inv,&inv,
        &sha256_hex(CONTRATO.as_bytes()),&vec![]).unwrap();
    assert_eq!(m.veredito,Veredito::Unproven);
    m
}

const SCRIPT: &str = "print('{}')\n";
fn spec() -> Valor {
    objeto(vec![("id",t("p")),("criterio",t("t")),("indice",Valor::Int(1)),
        ("script_utf8",t(SCRIPT)),("script_sha256",t(&sha256_hex(SCRIPT.as_bytes()))),
        ("esperado",j(r#"{"ok":true}"#)),("timeout_s",Valor::Int(5))])
}

fn inicio_real(sondas: Vec<Valor>) -> Valor {
    substituir(&substituir(&origem(4),"contrato_utf8",t(CONTRATO)),
        "sondas",Valor::Lista(sondas))
}

fn obs(saida: &str, erro: &str, integro: bool, alterado: bool, codigo: i64) -> Valor {
    objeto(vec![("exit_code",Valor::Int(codigo)),("stdout",t(saida)),("stderr",t(erro)),
        ("integro",Valor::Bool(integro)),("alterado",Valor::Bool(alterado))])
}

fn dupla(o: Valor) -> Valor { Valor::Lista(vec![o.clone(),o]) }

fn prova(m: &FechoMontado, real: Valor, controle: Valor) -> Valor {
    objeto(vec![("id",t("p")),("candidato",campo(&m.fecho,"candidato").clone()),
        ("fecho_sha256",t(&m.sha256)),("script_sha256",t(&sha256_hex(SCRIPT.as_bytes()))),
        ("real",real),("controle",controle)])
}

fn registro(m: &FechoMontado, sondas: Vec<Valor>) -> Valor {
    objeto(vec![("candidato",campo(&m.fecho,"candidato").clone()),
        ("fecho_sha256",t(&m.sha256)),("veredito",t(m.veredito.nome())),
        ("loop",objeto(vec![("fecho_utf8",t(std::str::from_utf8(&m.dados).unwrap())),
            ("arquivos",arquivos()),("reprovados",Valor::Lista(vec![])),("sondas",Valor::Lista(sondas))]))])
}

#[test]
fn gate_reconstruido_e_sonda_distingue_real_controle() {
    let m = fecho();
    let inicio = inicio_real(vec![spec()]);
    validar_sondas(&inicio,campo(&j(CONTRATO),"criterios")).unwrap();
    for (r,esperado) in [(r#"{"ok":true}"#,"PASS"),(r#"{"ok":null}"#,"FAIL")] {
        let p = prova(&m,dupla(obs(r,"",true,false,0)),
            dupla(obs(r#"{"ok":false}"#,"",true,true,0)));
        let e = registro(&m,vec![p]);
        let s = estados(&inicio,&e).unwrap();
        for chave in ["gate:contrato","gate:integracao","criterio:t"] {
            assert_eq!(status(campo(&s,chave)),"PASS");
        }
        assert_eq!(status(campo(&s,"sonda:p")),esperado);
        let (_,v) = decidir(&[inicio.clone(),e], &devolucao(1,vec![]), &[],
            Veredito::Unproven,false).unwrap();
        assert_eq!(v,if esperado == "PASS" { Veredito::Unproven } else { Veredito::Unknown });
    }
}

#[test]
fn sonda_inconclusiva_se_observacoes_nao_reproduzem_integridade_ou_contraprova() {
    let m = fecho();
    let inicio = inicio_real(vec![spec()]);
    let r = obs(r#"{"ok":true}"#,"",true,false,0);
    let c = obs(r#"{"ok":false}"#,"",true,true,0);
    for (real,controle) in [
        (dupla(obs(r#"{"ok":true}"#,"",false,false,0)),dupla(c.clone())),
        (dupla(obs(r#"{"ok":true}"#,"",true,true,0)),dupla(c.clone())),
        (dupla(obs(r#"{"ok":true}"#,"",true,false,1)),dupla(c.clone())),
        (dupla(obs("sem JSON","",true,false,0)),dupla(c.clone())),
        (Valor::Lista(vec![r.clone(),obs(r#"{"ok":true}"#,"log divergente",true,false,0)]),dupla(c.clone())),
        (Valor::Lista(vec![r.clone(),obs("log\n{\"ok\":true}","",true,false,0)]),dupla(c.clone())),
        (dupla(r.clone()),dupla(obs(r#"{"ok":false}"#,"",true,false,0))),
        (dupla(r.clone()),dupla(obs(r#"{"ok":true}"#,"",true,true,0))),
        (dupla(obs(r#"{"ok":false}"#,"",true,false,0)),dupla(c.clone())),
        (dupla(r.clone()),Valor::Lista(vec![c.clone(),obs(r#"{"ok":null}"#,"",true,true,0)])),
    ] {
        let p = prova(&m,real,controle);
        let s = estados(&inicio,&registro(&m,vec![p])).unwrap();
        assert_eq!(status(campo(&s,"sonda:p")),"UNKNOWN");
    }
}

#[test]
fn sonda_recusa_shape_e_vinculos_invalidos() {
    let m = fecho();
    let inicio = inicio_real(vec![spec()]);
    let p = prova(&m,dupla(obs(r#"{"ok":true}"#,"",true,false,0)),
        dupla(obs(r#"{"ok":false}"#,"",true,true,0)));
    for (k,v) in [
        ("id",t("outra")),("candidato",t("outra-arvore")),("fecho_sha256",t(H1)),
        ("script_sha256",t(H1)),("real",Valor::Lista(vec![])),("controle",j("[{},{}]")),
    ] {
        assert!(estados(&inicio,&registro(&m,vec![substituir(&p,k,v)])).is_err(),"{k}");
    }
    let criterios = j(CONTRATO);
    let criterios = campo(&criterios,"criterios");
    assert!(validar_sondas(&inicio_real(vec![spec(),spec()]),criterios).is_err());
    for (k,v) in [("script_sha256",t(H1)),("indice",Valor::Int(2)),("timeout_s",Valor::Int(0))] {
        assert!(validar_sondas(&inicio_real(vec![substituir(&spec(),k,v)]),criterios).is_err(),"{k}");
    }
}

#[test]
fn fecho_adulterado_com_selo_e_hash_recalculados_continua_invalido() {
    let m = fecho();
    let inicio = inicio_real(vec![]);
    let mut adulterado = m.fecho.como_objeto().unwrap().clone();
    adulterado.inserir("gate",j(r#"{"veredito":"PASS"}"#));
    let selo = selo_de(&adulterado);
    adulterado.inserir("selo",t(&selo));
    let adulterado = Valor::Objeto(adulterado);
    let mut dados = json_canonico(&adulterado);
    dados.push(b'\n');
    let novo = FechoMontado {
        fecho: adulterado,
        sha256: sha256_hex(&dados),
        dados,
        veredito: m.veredito,
    };
    let registro = registro(&novo,vec![]);
    let erro = estados(&inicio,&registro).unwrap_err();
    assert!(erro.starts_with("R-2.21:"),"{}",erro);
    assert!(decidir(&[inicio,registro], &devolucao(1,vec![]), &[],
        Veredito::Unproven,false).is_err());
}

#[test]
fn observacao_recusa_stream_acima_do_limite_utf8() {
    let normal = objeto(vec![
        ("exit_code",Valor::Int(0)),("stdout",t(r#"{"x":1}"#)),("stderr",t("")),
        ("integro",Valor::Bool(true)),("alterado",Valor::Bool(false))
    ]);
    assert!(observacao(&normal,false).unwrap().is_some());
    for chave in ["stdout","stderr"] {
        let mut o = normal.como_objeto().unwrap().clone();
        o.inserir(chave,t(&"é".repeat(4097)));
        assert!(observacao(&Valor::Objeto(o),false).is_err(), "{chave}");
    }
}
