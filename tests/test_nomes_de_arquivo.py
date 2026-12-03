"""Os nomes de pastas/arquivos do motor novo precisam ser IGUAIS aos do Onix legado:
o Contai App e a equipe procuram exatamente esses nomes no file server."""
from pathlib import Path

import pytest

from contaudi_rpa.domain.models import Client, DocumentType, Period, PersonType, RunContext
from OnixWeb.rpa.naming import onix_naming_policy

RUN = RunContext(run_id="THREAD", empresa_id=1, user="u")
PERIODO = Period(ano="2026", mes="11")


def _cliente(tipo):
    return Client(id=1, empresa_id=1, name="634 - EMPRESA TESTE LTDA", document="1", person_type=tipo)


def test_pasta_pessoa_juridica():
    destino = onix_naming_policy(Path("base")).target_dir(RUN, _cliente(PersonType.JURIDICA), PERIODO)
    assert destino == Path("base/THREAD/634 - EMPRESA TESTE LTDA/FISCAL PJ/2026/11/Relatórios")


def test_pasta_produtor_rural_usa_RURAL():
    destino = onix_naming_policy(Path("base")).target_dir(RUN, _cliente(PersonType.FISICA), PERIODO)
    assert destino.parts[3] == "RURAL"


@pytest.mark.parametrize("tipo, ext, esperado", [
    (DocumentType.NFE_SAIDA, "xls", "Sefaz-Saidas.xls"),
    (DocumentType.NFE_ENTRADA, "xls", "Sefaz-Entradas.xls"),
    (DocumentType.CTE_EMISSOR, "xlsx", "CT-e Emissor.xlsx"),
    (DocumentType.CTE_TOMADOR, "xlsx", "CT-e Tomador.xlsx"),
    (DocumentType.NFCE, "xls", "NFCe Emitidas.xls"),
    (DocumentType.PREFEITURA_NOTAS_TOMADAS, "pdf", "NFS-e - Tomados.pdf"),
    (DocumentType.PREFEITURA_NOTAS_PRESTADAS, "pdf", "NFS-e - Prestados.pdf"),
])
def test_nomes_iguais_ao_legado(tipo, ext, esperado):
    assert onix_naming_policy().file_name(_cliente(PersonType.JURIDICA), tipo, ext) == esperado


def test_nomes_conferem_com_o_codigo_legado():
    """Trava contra divergência: cada nome tem de aparecer literalmente no MT.py/MT_1.py."""
    raiz = Path(__file__).resolve().parents[1] / "OnixWeb" / "rpautomation"
    legado = (raiz / "sefaz" / "MT.py").read_text(encoding="utf-8") + (raiz / "prefeituras" / "MT_1.py").read_text(encoding="utf-8")
    from OnixWeb.rpa.naming import ROTULOS_ONIX
    for rotulo in ROTULOS_ONIX.values():
        assert rotulo in legado, rotulo
