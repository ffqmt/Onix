"""Login manual da SEFAZ e reexecução de falhas, sem abrir navegador nem portal.

O navegador é simulado: a "pessoa" faz login depois de algumas verificações.
A reexecução usa o test client do Flask com MainExecution trocado por um espião.
"""
import json

import pytest

from OnixWeb.rpautomation.sefaz import MT


class NavegadorFalso:
    """current_url vira a página inicial logada depois de `logar_apos` consultas."""

    def __init__(self, logar_apos=3):
        self.consultas = 0
        self.logar_apos = logar_apos

    @property
    def current_url(self):
        self.consultas += 1
        if self.consultas > self.logar_apos:
            return "https://www.sefaz.mt.gov.br/acesso/pages/paginainicial.xhtml"
        return "https://www.sefaz.mt.gov.br/acesso/pages/login-certificado/login-certificado.xhtml"

    def find_element(self, *a, **k):
        raise Exception("sem body")


@pytest.fixture
def sem_efeitos(monkeypatch):
    logs, urls = [], []
    monkeypatch.setattr(MT, "includeLogData", lambda *a, **k: logs.append(a))
    monkeypatch.setattr(MT, "abrir_url_sefaz", lambda d, url, t: urls.append(url))
    monkeypatch.setattr(MT, "sleep", lambda s: None)
    monkeypatch.setattr(MT, "exec_LOGIN_CERTIFICADO",
                        lambda *a, **k: pytest.fail("não pode logar sozinho com login manual"))
    return logs, urls


def test_login_manual_espera_a_pessoa_e_nao_loga_sozinho(sem_efeitos):
    logs, urls = sem_efeitos
    MT.LOGIN_MANUAL_THREADS.add("thread-teste")
    try:
        assert MT.exec_LOGIN(NavegadorFalso(), "thread-teste", "x", "y") is True
    finally:
        MT.LOGIN_MANUAL_THREADS.discard("thread-teste")
    assert urls and "login" in urls[0]
    assert any("detectado" in str(l) for l in logs)


def test_login_manual_desiste_sem_login(sem_efeitos, monkeypatch):
    logs, _ = sem_efeitos
    relogio = iter(range(0, 10_000, 100))
    monkeypatch.setattr(MT, "time", lambda: next(relogio))
    MT.LOGIN_MANUAL_THREADS.add("thread-teste")
    try:
        assert MT.exec_LOGIN(NavegadorFalso(logar_apos=10**9), "thread-teste", "x", "y") is False
    finally:
        MT.LOGIN_MANUAL_THREADS.discard("thread-teste")
    assert any("15 minutos" in str(l) for l in logs)


def test_reexecutar_falhas_dispara_so_os_marcados(monkeypatch):
    from onix import app
    from OnixWeb import db
    from OnixWeb.addons.models import ThreadingCounter, Users, logData, PessoaJuridica
    from OnixWeb.aditional_routes import routes

    chamadas = []

    class ThreadEspia:
        def __init__(self, target=None, name=None, args=()):
            chamadas.append((target.__name__, name, args))

        def start(self):
            pass

    monkeypatch.setattr(routes.threading, "Thread", ThreadEspia)
    app.config["WTF_CSRF_ENABLED"] = False

    with app.app_context():
        origem = ThreadingCounter.query.filter(ThreadingCounter.thread_name.like("38e3ef3e%")).first()
        if origem is None:
            pytest.skip("execução de referência não está neste banco")
        user = Users.query.filter_by(id_empresa=origem.id_empresa).first()
        erro = (logData.query.filter_by(thread_name=origem.thread_name, status="ERRO")
                .filter(logData.log_desc.like("Erro ao baixar NFC-e%")).first())
        pessoa = PessoaJuridica.query.filter_by(id_empresa=origem.id_empresa, cnpj_cpf=erro.cnpj_cpf).first()
        antes = ThreadingCounter.query.count()

        c = app.test_client()
        with c.session_transaction() as s:
            s["_user_id"] = str(user.id)
            s["_fresh"] = True
        try:
            r = c.post(f"/falhas-execucao-{origem.id}",
                       data={"competencia": "2026-11", "cliente": [erro.cnpj_cpf], "login_manual": "on"})
            assert r.status_code == 302
            assert len(chamadas) == 1
            funcao, nome_thread, args = chamadas[0]
            assert funcao == "MainExecution_Juridica_Expecifico"
            lista, params, _, ano, mes = args
            assert lista == [str(pessoa.id)] and (ano, mes) == (2026, 11)
            assert params["nfce_emitida"] and not params["nfe_saida"] and not params["cte_tomador"]
            assert nome_thread in MT.LOGIN_MANUAL_THREADS
            nova = ThreadingCounter.query.filter_by(thread_name=nome_thread).one()
            assert json.loads(nova.parametros_json)["listaPessoas"] == [str(pessoa.id)]
        finally:
            for _, nome, _ in chamadas:
                MT.LOGIN_MANUAL_THREADS.discard(nome)
                logData.query.filter_by(thread_name=nome).delete()
                ThreadingCounter.query.filter_by(thread_name=nome).delete()
            db.session.commit()
            assert ThreadingCounter.query.count() == antes


def test_flag_na_raiz_liga_login_manual_no_agendamento(sem_efeitos, monkeypatch, tmp_path):
    """_login_manual.flag na raiz = agendamentos mensais também esperam o login, sem login automático."""
    (tmp_path / "_login_manual.flag").write_text("")
    monkeypatch.setattr(MT, "root_path", str(tmp_path))
    assert MT.exec_LOGIN(NavegadorFalso(), "thread-agendamento", "x", "y") is True
