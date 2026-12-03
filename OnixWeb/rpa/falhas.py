"""Falhas de uma execução de RPA: quais clientes deram erro, por quê, e o que dá pra reexecutar.

Lê só as linhas de log (logData) da execução; não acessa portal nem banco. A rota
/falhas-execucao-<id> (aditional_routes/routes.py) usa isso para montar a tela e
para disparar de novo só os clientes com falha.

Categorias:
- "tecnica": erro de navegador/portal/rede -- tentar de novo costuma resolver.
- "cadastro": falta algo no cadastro ou na procuração (sem IE, contabilista não
  representa o contribuinte...) -- reexecutar não adianta até corrigir o cadastro.
"""
from __future__ import annotations

from dataclasses import dataclass, field

# Prefixo do título do log -> parâmetros da execução "Específico" da SEFAZ.
# O log de NF-e/CT-e não diz se era saída/entrada (emitido/tomado), então reexecuta os dois.
PARAMETROS_POR_TIPO = {
    "NFe": ("nfe_saida", "nfe_entrada"),
    "CTe": ("cte_emissor", "cte_tomador"),
    "NFCe": ("nfce_emitida",),
}

_MOTIVOS_CADASTRO = (
    "não possui inscrição estadual",
    "não representa o contribuinte",
    "não possui procuração",
    "senha",
    "não cadastrad",
)


@dataclass
class FalhaCliente:
    cnpj_cpf: str
    nome: str
    tipos: set = field(default_factory=set)       # {"NFe", "CTe", "NFCe", ...}
    motivos: list = field(default_factory=list)   # textos curtos, sem repetição
    categoria: str = "cadastro"                    # "tecnica" se ao menos um erro técnico

    @property
    def tipo_pessoa(self) -> str:
        return "Fisica" if len(self.cnpj_cpf) == 11 else "Juridica"

    @property
    def reexecutavel(self) -> bool:
        return self.categoria == "tecnica"


def tipo_do_titulo(titulo: str) -> str | None:
    """'NFCe - 1842 - EMPRESA' -> 'NFCe'. Títulos de outros portais voltam como o prefixo também."""
    if not titulo or " - " not in titulo:
        return None
    return titulo.split(" - ", 1)[0].strip()


def nome_do_titulo(titulo: str) -> str:
    """'NFCe - 1842 - EMPRESA LTDA' -> '1842 - EMPRESA LTDA'."""
    if not titulo or " - " not in titulo:
        return titulo or ""
    return titulo.split(" - ", 1)[1].strip()


def classificar(descricao: str) -> str:
    texto = (descricao or "").lower()
    return "cadastro" if any(m in texto for m in _MOTIVOS_CADASTRO) else "tecnica"


def resumir_motivo(descricao: str, limite: int = 160) -> str:
    """Primeira linha da mensagem (stacktrace do chromedriver não interessa a quem lê a tela)."""
    primeira = (descricao or "").strip().splitlines()[0] if (descricao or "").strip() else ""
    primeira = primeira.rstrip(": ").strip() or "Erro sem descrição"
    if primeira.lower().startswith("erro ao baixar") and primeira.endswith("Message"):
        primeira = primeira[: -len("Message")].rstrip(": ")
    return primeira if len(primeira) <= limite else primeira[: limite - 1] + "…"


def agrupar_falhas(logs) -> tuple[list[FalhaCliente], list[str]]:
    """logs: objetos com log_title, log_desc, cnpj_cpf, status (linhas de logData).

    Devolve (falhas por cliente, erros gerais do robô -- ex.: login).
    Só status ERRO conta como falha; ATENÇÃO (ex.: "Nenhuma NFC-e no período") é resultado normal.
    """
    por_cliente: dict[str, FalhaCliente] = {}
    gerais: list[str] = []
    for log in logs:
        if (log.status or "").upper() != "ERRO":
            continue
        motivo = resumir_motivo(log.log_desc)
        doc = (log.cnpj_cpf or "").strip()
        if not doc or doc.upper() == "BOT":
            if motivo not in gerais:
                gerais.append(motivo)
            continue
        falha = por_cliente.get(doc)
        if falha is None:
            falha = por_cliente[doc] = FalhaCliente(cnpj_cpf=doc, nome=nome_do_titulo(log.log_title))
        tipo = tipo_do_titulo(log.log_title)
        if tipo:
            falha.tipos.add(tipo)
        if motivo not in falha.motivos:
            falha.motivos.append(motivo)
        if classificar(log.log_desc) == "tecnica":
            falha.categoria = "tecnica"
    falhas = sorted(por_cliente.values(), key=lambda f: (f.categoria != "tecnica", f.nome))
    return falhas, gerais


def parametros_reexecucao(tipos) -> dict:
    """{'NFCe'} -> listaParametros de MainExecution_*_Expecifico com só o que falhou ligado."""
    ligados = {p for t in tipos for p in PARAMETROS_POR_TIPO.get(t, ())}
    return {p: (p in ligados) for ps in PARAMETROS_POR_TIPO.values() for p in ps}
