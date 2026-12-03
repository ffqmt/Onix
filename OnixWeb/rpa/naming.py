"""Pastas e nomes de arquivo do Onix, iguais aos do código legado (MT.py / MT_1.py),
porque o Contai App e a equipe leem exatamente esses nomes no file server.

transactionFiles/{thread}/{codigo - nome}/{FISCAL PJ | RURAL}/{AAAA}/{MM}/Relatórios/<arquivo>
"""
from pathlib import Path

from contaudi_rpa.domain.models import DocumentType
from contaudi_rpa.persistence.download_naming import FilesystemDownloadNamingPolicy

BASE_TRANSACTION_FILES = Path("OnixWeb") / "rpautomation" / "transactionFiles"

ROTULOS_ONIX = {
    DocumentType.NFE_SAIDA: "Sefaz-Saidas",                 # MT.py exec_NFE_SAIDA
    DocumentType.NFE_ENTRADA: "Sefaz-Entradas",             # MT.py exec_NFE_ENTRADA
    DocumentType.CTE_EMISSOR: "CT-e Emissor",               # MT.py exec_CTE_EMISSOR
    DocumentType.CTE_TOMADOR: "CT-e Tomador",               # MT.py exec_CTE_TOMADOR
    DocumentType.NFCE: "NFCe Emitidas",                     # MT.py exec_NFCE
    DocumentType.PREFEITURA_NOTAS_TOMADAS: "NFS-e - Tomados",    # MT_1.py
    DocumentType.PREFEITURA_NOTAS_PRESTADAS: "NFS-e - Prestados",  # MT_1.py
}


def onix_naming_policy(base_dir: Path = BASE_TRANSACTION_FILES) -> FilesystemDownloadNamingPolicy:
    return FilesystemDownloadNamingPolicy(base_dir, pasta_pj="FISCAL PJ", pasta_pf="RURAL", rotulos=ROTULOS_ONIX)
