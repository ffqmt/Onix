from types import SimpleNamespace as L

from OnixWeb.rpa.falhas import agrupar_falhas, parametros_reexecucao, resumir_motivo


def _log(cnpj, titulo, desc, status="ERRO"):
    return L(cnpj_cpf=cnpj, log_title=titulo, log_desc=desc, status=status)


def test_agrupa_por_cliente_e_classifica():
    logs = [
        _log("35010158000127", "NFCe - 1842 - CASA DE CARNES", "Erro ao baixar NFC-e: Message: \nStacktrace:\n\tchromedriver!x"),
        _log("69326232000130", "NFCe - 1841 - KDSL", "Pessoa não possui Inscrição Estadual cadastrada para retirar relatório de NFCE."),
        _log("69255631000239", "NFCe - 1840 - BDR", "Nenhuma NFC-e Emitida para o Contribuinte", status="ATENÇÃO"),
        _log("BOT", "LOGIN - CERTIFICADO", "Falha no login"),
        _log("35010158000127", "CTe - 1842 - CASA DE CARNES", "timeout"),
        _log("12345678901", "NFe - 7 - PRODUTOR", "Contabilista não representa o contribuinte 1"),
    ]
    falhas, gerais = agrupar_falhas(logs)
    assert gerais == ["Falha no login"]
    por_doc = {f.cnpj_cpf: f for f in falhas}
    assert set(por_doc) == {"35010158000127", "69326232000130", "12345678901"}
    casa = por_doc["35010158000127"]
    assert casa.reexecutavel and casa.tipos == {"NFCe", "CTe"} and casa.tipo_pessoa == "Juridica"
    assert casa.motivos[0] == "Erro ao baixar NFC-e"
    assert not por_doc["69326232000130"].reexecutavel
    assert por_doc["12345678901"].tipo_pessoa == "Fisica" and not por_doc["12345678901"].reexecutavel
    assert falhas[0].cnpj_cpf == "35010158000127"  # técnicas primeiro


def test_parametros_so_do_que_falhou():
    p = parametros_reexecucao({"NFCe"})
    assert p == {"nfe_saida": False, "nfe_entrada": False, "cte_emissor": False,
                 "cte_tomador": False, "nfce_emitida": True}
    assert parametros_reexecucao({"NFe"})["nfe_entrada"] is True


def test_resumo_corta_texto_longo():
    assert len(resumir_motivo("x" * 500)) == 160
    assert resumir_motivo("") == "Erro sem descrição"
