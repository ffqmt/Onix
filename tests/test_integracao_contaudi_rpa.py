"""Garante que o Onix enxerga a biblioteca compartilhada contaudi_rpa e que a
integração (OnixWeb/rpa/bootstrap.py) continua desligada por padrão."""
import importlib


def test_biblioteca_contaudi_rpa_importa():
    for mod in ("contaudi_rpa.domain.models", "contaudi_rpa.portals.sefaz.mt",
                "contaudi_rpa.portals.prefeituras.primavera_do_leste"):
        importlib.import_module(mod)


def test_motor_novo_desligado_por_padrao(monkeypatch):
    monkeypatch.delenv("ENABLE_RPA_ENGINE_V2", raising=False)
    import OnixWeb.rpa.bootstrap as b
    b = importlib.reload(b)
    assert b.ENABLE_RPA_ENGINE_V2 is False


def test_sefaz_usa_navegador_sem_disfarce():
    import inspect
    import OnixWeb.rpa.bootstrap as b
    fonte = inspect.getsource(b)
    assert "PatchrightEngine()" not in fonte
    assert "PlaywrightEngine()" in fonte
