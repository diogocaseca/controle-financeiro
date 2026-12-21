import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from controle_financeiro import db as banco
from controle_financeiro.main import app
from controle_financeiro.models import Lancamento, Movimento


@pytest.fixture
def cliente():
    banco.iniciar("sqlite://")
    with TestClient(app) as c:
        c.post("/login", data={"login": "admin", "senha": "admin"})
        yield c


def test_editar_movimento(cliente):
    cliente.post("/controles", data={"nome": "Fabiane"})
    cliente.post("/controles", data={"nome": "Pai", "grupo": "poupanca"})
    cliente.post("/controles/1/movimentos", data={"mes": "2026-10", "descricao": "Errado", "valor": "-50"})

    r = cliente.get("/controles/1")
    assert 'href="/movimentos/1"' in r.text
    assert cliente.get("/movimentos/1").status_code == 200

    r = cliente.post("/movimentos/1", data={
        "descricao": "Corrigido", "valor": "-156,98/2", "controle_id": "2", "mes": "2026-11",
    }, follow_redirects=False)
    assert r.headers["location"].startswith("/controles/1")

    with banco.SessionLocal() as db:
        m = db.get(Movimento, 1)
        assert (m.descricao, m.valor, m.controle_id, m.valor_expr) == ("Corrigido", -7849, 2, "-156,98/2")


def test_editar_lancamento_pelo_mes(cliente):
    r = cliente.get("/mes/2026/10")
    cliente.post("/lancamentos", data={"comp": 24321, "conta_id": 1, "descricao": "Mercdo", "valor": "-10"})
    r = cliente.get("/mes/2026/10")
    assert 'title="Editar"' in r.text

    with banco.SessionLocal() as db:
        lid = db.scalar(select(Lancamento.id).where(Lancamento.descricao == "Mercdo"))
    cliente.post(f"/lancamentos/{lid}", data={"descricao": "Mercado", "valor": "-100", "conta_id": 1, "mes": "2026-10"})
    with banco.SessionLocal() as db:
        l = db.get(Lancamento, lid)
        assert (l.descricao, l.valor) == ("Mercado", -10000)


def test_parcelada_com_verba_pela_tela(cliente):
    cliente.get("/mes/2026/10")
    cliente.post("/recorrentes", data={"descricao": "Limpeza", "conta_id": "1", "valor": "-600", "verba": "1", "inicio": "2026-10"})
    r = cliente.get("/parceladas")
    assert 'name="verba_valor"' in r.text and ">Limpeza</option>" in r.text

    cliente.post("/parceladas", data={
        "descricao": "Lava louça", "conta_id": 2, "valor": "1951,30", "tipo_valor": "total", "parcelas": 10,
        "mes": "2026-10", "parcela_no_mes": 1, "verba_id": "1", "verba_valor": "195,13",
    })
    r = cliente.get("/mes/2026/10")
    assert "-404,87" in r.text  # -600 + 195,13

    # Parcela isolada não se edita mais pelo mês: só pela compra
    with banco.SessionLocal() as db:
        lid = db.scalar(select(Lancamento.id).where(Lancamento.parcela == 1))
    r = cliente.post(f"/lancamentos/{lid}", data={
        "descricao": "Lava louça", "valor": "-195,13", "conta_id": 2, "verba_id": "1", "verba_valor": "100",
    }, headers={"referer": f"http://testserver/lancamentos/{lid}"}, follow_redirects=False)
    assert "erro=" in r.headers["location"]
    cliente.post("/parceladas/1", data={
        "descricao": "Lava louça", "conta_id": 2, "valor": "1951,30", "tipo_valor": "total", "parcelas": 10,
        "mes": "2026-10", "parcela_no_mes": 1, "verba_id": "1", "verba_valor": "100",
    })
    r = cliente.get("/mes/2026/10")
    assert "-500,00" in r.text and "desconta 100,00 da Limpeza" in r.text


def test_excluir_fixo(cliente):
    from controle_financeiro.models import Movimento, Parcelada, Recorrente

    cliente.get("/mes/2026/10")
    cliente.get("/mes/2026/11")
    cliente.post("/controles", data={"nome": "Fabiane"})
    cliente.post("/recorrentes", data={"descricao": "TIM", "conta_id": "1", "valor": "-156,98/2", "inicio": "2026-10",
                                       "controle_id": "1", "controle_valor": "78,49"})
    cliente.post("/recorrentes", data={"descricao": "Limpeza", "conta_id": "1", "valor": "-600", "verba": "1", "inicio": "2026-10"})
    cliente.post("/lancamentos", data={"comp": 24321, "conta_id": 2, "descricao": "Hortifruti", "valor": "-50", "verba_id": "2"})
    cliente.post("/parceladas", data={"descricao": "Lava louça", "conta_id": 2, "valor": "100", "parcelas": 2,
                                      "mes": "2026-10", "verba_id": "2", "verba_valor": "50"})

    r = cliente.get("/recorrentes/1")
    assert "2 lançamento(s) e 2 movimento(s) em Fabiane" in r.text
    assert "/recorrentes/1/excluir" in cliente.get("/recorrentes").text

    cliente.post("/recorrentes/1/excluir")
    cliente.post("/recorrentes/2/excluir")

    with banco.SessionLocal() as db:
        assert db.scalars(select(Recorrente)).all() == []
        assert db.scalars(select(Movimento)).all() == []
        restantes = db.scalars(select(Lancamento)).all()
        assert {l.descricao for l in restantes} == {"Hortifruti", "Lava louça"}
        assert all(l.verba_id is None and l.verba_valor is None for l in restantes)
        assert db.scalar(select(Parcelada)).verba_id is None
    assert cliente.get("/mes/2026/10").status_code == 200


def test_quitadas_com_botao_esconder(cliente):
    cliente.post("/parceladas", data={"descricao": "Antiga", "conta_id": 2, "valor": "100", "parcelas": 2,
                                      "mes": "2020-01", "parcela_no_mes": 1})
    r = cliente.get("/parceladas")
    assert "Quitadas (1)" in r.text
    assert "Esconder quitadas" in r.text and "Mostrar quitadas (1)" in r.text


def test_encerrados_com_botao_esconder(cliente):
    cliente.post("/recorrentes", data={"descricao": "Antigo", "conta_id": "1", "valor": "-10",
                                       "inicio": "2020-01", "fim": "2020-06"})
    r = cliente.get("/recorrentes")
    assert "Encerrados (1)" in r.text
    assert "Esconder encerrados" in r.text and "Mostrar encerrados (1)" in r.text
    assert 'data-chave="cf.esconder.encerrados"' in r.text


def test_parcela_so_se_altera_pela_compra(cliente):
    cliente.get("/mes/2026/10")
    cliente.post("/parceladas", data={"descricao": "TV", "conta_id": 2, "valor": "300", "parcelas": 3,
                                      "mes": "2026-10", "parcela_no_mes": 1})
    with banco.SessionLocal() as db:
        lid = db.scalar(select(Lancamento.id).where(Lancamento.parcela == 1))

    r = cliente.get("/mes/2026/10")
    assert f'href="/lancamentos/{lid}"' not in r.text  # sem ✎
    assert f"/lancamentos/{lid}/excluir" not in r.text  # sem ✕
    assert f"/lancamentos/{lid}/confirmar" in r.text  # ✓ continua
    assert 'href="/parceladas/1"' in r.text
    assert "/lancamentos/" not in cliente.get("/parceladas/1").text

    r = cliente.get(f"/lancamentos/{lid}", follow_redirects=False)
    assert r.headers["location"] == "/parceladas/1"
    for url, data in [(f"/lancamentos/{lid}", {"descricao": "x", "valor": "-1", "conta_id": 2}),
                      (f"/lancamentos/{lid}/excluir", {})]:
        r = cliente.post(url, data=data, headers={"referer": "http://testserver/mes/2026/10"}, follow_redirects=False)
        assert "erro=" in r.headers["location"]
    with banco.SessionLocal() as db:
        l = db.get(Lancamento, lid)
        assert (l.descricao, l.valor) == ("TV", -10000)

    # lançamento comum continua editável
    cliente.post("/lancamentos", data={"comp": 24321, "conta_id": 1, "descricao": "Avulso", "valor": "-5"})
    with banco.SessionLocal() as db:
        aid = db.scalar(select(Lancamento.id).where(Lancamento.descricao == "Avulso"))
    cliente.post(f"/lancamentos/{aid}", data={"descricao": "Avulso", "valor": "-7", "conta_id": 1})
    with banco.SessionLocal() as db:
        assert db.get(Lancamento, aid).valor == -700


def test_ordem_dos_fixos_no_mes(cliente):
    cliente.get("/mes/2026/10")
    assert 'name="ordem" min="0" max="9999" value="1"' in cliente.get("/recorrentes").text  # próxima ordem
    cliente.post("/recorrentes", data={"descricao": "Luz", "conta_id": "1", "valor": "-200", "inicio": "2026-10"})
    cliente.post("/recorrentes", data={"descricao": "Salário", "conta_id": "1", "valor": "10000", "inicio": "2026-10"})
    cliente.post("/lancamentos", data={"comp": 24321, "conta_id": 1, "descricao": "Avulso", "valor": "-5"})

    def ordem_no_mes():
        texto = cliente.get("/mes/2026/10").text
        return sorted(["Luz", "Salário", "Avulso"], key=texto.index)

    assert ordem_no_mes() == ["Luz", "Salário", "Avulso"]

    # Salário para o topo; avulso continua abaixo dos fixos mesmo com ordem alta
    cliente.post("/recorrentes/2", data={"descricao": "Salário", "conta_id": "1", "valor": "10000", "inicio": "2026-10",
                                         "aplicar_de": "2026-11", "ordem": "0"})
    cliente.post("/recorrentes/1", data={"descricao": "Luz", "conta_id": "1", "valor": "-200", "inicio": "2026-10",
                                         "aplicar_de": "2026-11", "ordem": "500"})
    assert ordem_no_mes() == ["Salário", "Luz", "Avulso"]  # vale também para outubro (antes de aplicar_de)


def test_numera_fixos_antigos_uma_vez(tmp_path):
    from controle_financeiro.models import Recorrente

    url = f"sqlite:///{tmp_path / 'f.db'}"
    banco.iniciar(url)
    with banco.SessionLocal() as db:
        for nome in ("A", "B", "C"):
            db.add(Recorrente(descricao=nome, conta_id=1, valor=-1, inicio=24321, ordem=0))
        db.commit()
    banco.iniciar(url)
    with banco.SessionLocal() as db:
        assert [r.ordem for r in db.query(Recorrente).order_by(Recorrente.id)] == [1, 2, 3]
        db.query(Recorrente).filter(Recorrente.descricao == "C").one().ordem = 0
        db.commit()
    banco.iniciar(url)  # já numerados: não mexe de novo
    with banco.SessionLocal() as db:
        assert [r.ordem for r in db.query(Recorrente).order_by(Recorrente.id)] == [1, 2, 0]


def test_editar_fixo_sem_alterar_valor_preserva_meses(cliente):
    from controle_financeiro.models import Movimento, Recorrente

    cliente.get("/mes/2026/10")
    cliente.get("/mes/2026/12")
    cliente.post("/controles", data={"nome": "Fabiane"})
    cliente.post("/recorrentes", data={"descricao": "TIM", "conta_id": "1", "valor": "-100", "inicio": "2026-10",
                                       "controle_id": "1", "controle_valor": "100"})
    # ajustes feitos à mão em novembro
    with banco.SessionLocal() as db:
        nov = db.scalar(select(Lancamento).where(Lancamento.recorrente_id == 1, Lancamento.comp == 24322))
        nov.valor = -123
        db.scalar(select(Movimento).where(Movimento.comp == 24322)).valor = 123
        db.commit()

    r = cliente.get("/recorrentes/1")
    assert 'name="alterar_valor"' in r.text

    # sem "Alterar o valor": muda nome e ordem, valor enviado é ignorado, ajuste de novembro fica
    r = cliente.post("/recorrentes/1", data={"descricao": "Celular", "conta_id": "1", "valor": "-999", "inicio": "2026-10",
                                             "controle_id": "1", "controle_valor": "999", "aplicar_de": "2026-10",
                                             "ordem": "7"}, follow_redirects=False)
    assert "valores%20de%20cada%20m%C3%AAs%20foram%20mantidos" in r.headers["location"]
    with banco.SessionLocal() as db:
        lancs = {l.comp: (l.descricao, l.valor, l.ordem) for l in db.scalars(select(Lancamento).where(Lancamento.recorrente_id == 1))}
        movs = {m.comp: m.valor for m in db.scalars(select(Movimento))}
        fixo = db.get(Recorrente, 1)
    assert lancs == {24321: ("Celular", -10000, 7), 24322: ("Celular", -123, 7), 24323: ("Celular", -10000, 7)}
    assert movs == {24321: 10000, 24322: 123, 24323: 10000}
    assert (fixo.valor, fixo.controle_valor) == (-10000, 10000)

    # encurtar o período sem alterar valor: remove só os meses que saíram
    cliente.post("/recorrentes/1", data={"descricao": "Celular", "conta_id": "1", "inicio": "2026-10", "fim": "2026-11",
                                         "controle_id": "1", "aplicar_de": "2026-10"})
    with banco.SessionLocal() as db:
        assert {l.comp: l.valor for l in db.scalars(select(Lancamento))} == {24321: -10000, 24322: -123}
        assert {m.comp for m in db.scalars(select(Movimento))} == {24321, 24322}

    # com "Alterar o valor": substitui a partir do mês escolhido
    cliente.post("/recorrentes/1", data={"descricao": "Celular", "conta_id": "1", "valor": "-80", "inicio": "2026-10",
                                         "fim": "2026-11", "controle_id": "1", "controle_valor": "80",
                                         "aplicar_de": "2026-11", "alterar_valor": "1"})
    with banco.SessionLocal() as db:
        assert {l.comp: l.valor for l in db.scalars(select(Lancamento))} == {24321: -10000, 24322: -8000}
        assert {m.comp: m.valor for m in db.scalars(select(Movimento))} == {24321: 10000, 24322: 8000}


def test_linhas_da_verba_marcadas_para_destaque(cliente):
    cliente.get("/mes/2026/10")
    cliente.post("/recorrentes", data={"descricao": "Limpeza", "conta_id": "1", "valor": "-600", "verba": "1", "inicio": "2026-10"})
    cliente.post("/lancamentos", data={"comp": 24321, "conta_id": 2, "descricao": "Hortifruti", "valor": "-50", "verba_id": "1"})
    cliente.post("/lancamentos", data={"comp": 24321, "conta_id": 2, "descricao": "Uber", "valor": "-20"})
    r = cliente.get("/mes/2026/10").text
    assert r.count('class="grupo-verba" data-verba="1"') == 2  # a verba e o Hortifruti; o Uber não


def test_verba_de_reembolso_sem_a_receber(cliente):
    cliente.get("/mes/2026/10")
    cliente.post("/recorrentes", data={"descricao": "DAL", "conta_id": "1", "valor": "0", "verba": "1", "inicio": "2026-10"})
    cliente.post("/recorrentes", data={"descricao": "Limpeza", "conta_id": "1", "valor": "-100", "verba": "1", "inicio": "2026-10"})
    cliente.post("/lancamentos", data={"comp": 24321, "conta_id": 2, "descricao": "Assinatura", "valor": "-723,37", "verba_id": "1"})
    cliente.post("/lancamentos", data={"comp": 24321, "conta_id": 2, "descricao": "Mercado", "valor": "-150", "verba_id": "2"})
    r = cliente.get("/mes/2026/10").text
    assert "já gasto no cartão -723,37</div>" in r  # reembolso: sem "a receber"
    assert "· a receber 50,00" in r  # verba estourada continua mostrando


def test_editar_fixo_no_mes_atualiza_divida(cliente):
    from controle_financeiro.models import Movimento

    cliente.get("/mes/2026/10")
    cliente.post("/controles", data={"nome": "Fabiane"})
    cliente.post("/recorrentes", data={"descricao": "TIM", "conta_id": "1", "valor": "-156,98/2", "inicio": "2026-10",
                                       "controle_id": "1", "controle_valor": "78,49"})
    with banco.SessionLocal() as db:
        lid = db.scalar(select(Lancamento.id).where(Lancamento.recorrente_id == 1))

    r = cliente.get(f"/lancamentos/{lid}")
    assert 'name="controle_valor" value="78,49"' in r.text and "Valor lançado no controle (Fabiane)" in r.text

    cliente.post(f"/lancamentos/{lid}", data={"descricao": "TIM", "valor": "-160/2", "conta_id": 1, "controle_valor": "80"})
    with banco.SessionLocal() as db:
        assert db.get(Lancamento, lid).valor == -8000
        m = db.scalar(select(Movimento).where(Movimento.comp == 24321))
        assert (m.valor, m.valor_expr) == (8000, "80")
    assert "80,00" in cliente.get("/controles/1").text

    # excluir o lançamento do mês remove também a parte na dívida
    assert "A parte em Fabiane deste mês também será excluída" in cliente.get("/mes/2026/10").text
    cliente.post(f"/lancamentos/{lid}/excluir")
    with banco.SessionLocal() as db:  # só o de outubro (o login pode ter aberto o mês atual também)
        assert db.scalar(select(Movimento).where(Movimento.comp == 24321)) is None


def test_lancamento_avulso_sem_campo_de_controle(cliente):
    cliente.post("/lancamentos", data={"comp": 24321, "conta_id": 1, "descricao": "Avulso", "valor": "-5"})
    with banco.SessionLocal() as db:
        lid = db.scalar(select(Lancamento.id))
    assert 'name="controle_valor"' not in cliente.get(f"/lancamentos/{lid}").text


def test_parcelado_novo_vem_com_mes_seguinte(cliente, monkeypatch):
    from controle_financeiro import main

    monkeypatch.setattr(main, "comp_hoje", lambda: 2026 * 12 + 10)  # novembro/2026
    r = cliente.get("/parceladas").text
    assert 'name="mes" value="2026-12"' in r  # dezembro
    monkeypatch.setattr(main, "comp_hoje", lambda: 2026 * 12 + 11)  # dezembro → janeiro do ano seguinte
    assert 'name="mes" value="2027-01"' in cliente.get("/parceladas").text

    # edição mantém o mês da compra
    cliente.post("/parceladas", data={"descricao": "TV", "conta_id": 2, "valor": "300", "parcelas": 3,
                                      "mes": "2026-10", "parcela_no_mes": 1})
    assert 'name="mes" value="2026-10"' in cliente.get("/parceladas/1").text


def test_controle_separado_por_mes(cliente):
    cliente.post("/controles", data={"nome": "Fabiane"})
    for mes, desc, v in [("2026-10", "TIM", "78,49"), ("2026-10", "Condomínio", "-999,25"),
                         ("2026-11", "TIM", "78,49"), ("2026-12", "Pagamento", "1000")]:
        cliente.post("/controles/1/movimentos", data={"mes": mes, "descricao": desc, "valor": v})
    r = cliente.get("/controles/1").text
    assert r.count('class="separador-mes"') == 3
    # mais recente primeiro
    assert r.index("Dezembro 2026") < r.index("Novembro 2026") < r.index("Outubro 2026")
    assert 'no mês <span class="neg">-920,76</span> · saldo <span class="neg">-920,76</span>' in r  # outubro
    assert 'no mês <span class="pos">+1.000,00</span> · saldo <span class="pos">157,73</span>' in r  # dezembro
    # âncora por mês, usada pelo link da visão mensal
    out = 2026 * 12 + 9
    assert f'<tr class="separador-mes" data-comp="{out}">' in r and f'<tr data-comp="{out}">' in r
    assert f'/controles/1#mes-{out}' in cliente.get("/mes/2026/10").text


def test_quadro_de_insercao_escondido_e_lembrado(cliente):
    telas = {"recorrentes": "/recorrentes", "parceladas": "/parceladas", "controles": "/controles", "contas": "/contas"}
    for tela, url in telas.items():
        r = cliente.get(url).text
        assert f'<details  data-tela="{tela}"' in r  # começa escondido (sem "open")
        assert "Mostrar ▼" in r and "Esconder ▲" in r

    assert cliente.post("/preferencias/formulario", data={"tela": "parceladas", "aberto": "1"}).status_code == 204
    assert '<details open data-tela="parceladas"' in cliente.get("/parceladas").text
    assert '<details  data-tela="recorrentes"' in cliente.get("/recorrentes").text  # cada tela tem a sua

    cliente.post("/preferencias/formulario", data={"tela": "parceladas", "aberto": "0"})
    assert '<details  data-tela="parceladas"' in cliente.get("/parceladas").text

    assert cliente.post("/preferencias/formulario", data={"tela": "mes", "aberto": "1"}).status_code == 400
    # o formulário continua dentro da página (abre sem JavaScript)
    assert 'action="/recorrentes"' in cliente.get("/recorrentes").text
    contas = cliente.get("/contas").text
    assert contas.count('action="/contas"') == 3  # nova + as 2 contas padrão
    assert "Nova conta" in contas and ">Criar</button>" in contas
