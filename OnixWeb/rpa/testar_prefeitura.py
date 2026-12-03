"""Teste do motor novo na Prefeitura de Primavera do Leste para UMA empresa.

Grava em _teste_v2/ (fora de transactionFiles: nada vai para o file server) e não
escreve no histórico do Onix. Só consulta e baixa notas -- não emite guia, não
encerra competência.

    # 1) uma vez, se a sessão não estiver salva: abre o navegador para você logar
    .venv\Scripts\python.exe -m OnixWeb.rpa.testar_prefeitura --login-manual

    # 2) teste de uma empresa (id da PessoaJuridica no Onix)
    .venv\Scripts\python.exe -m OnixWeb.rpa.testar_prefeitura --pessoa-id 123 --competencia 2026-11 --visivel
"""
import argparse
from pathlib import Path

from dotenv import load_dotenv

PASTA_TESTE = Path("_teste_v2")


class _ProgressoNoTerminal:
    def advance(self, run, percent):
        print(f"  progresso {percent}%")

    def log(self, run, title, desc, status):
        print(f"  [{status}] {title}: {desc}")

    def finish(self, run):
        print("  fim")


def _login_manual():
    from contaudi_rpa.engines.patchright_engine import PlaywrightEngine
    from contaudi_rpa.domain.models import RunContext
    from contaudi_rpa.portals.prefeituras.primavera_do_leste import LOGIN_URL, PrefeituraPrimaveraDoLestePortal
    from contaudi_rpa.field_resolvers.deterministic import DeterministicFieldResolver
    from OnixWeb.rpa.bootstrap import PERFIL_PREFEITURA_V2

    portal = PrefeituraPrimaveraDoLestePortal(
        field_resolver=DeterministicFieldResolver(portal_key="prefeitura_primavera_do_leste"),
        profile_dir=PERFIL_PREFEITURA_V2.resolve(), headless=False,
    )
    with PlaywrightEngine().session(portal.browser_profile(RunContext("login-manual", 0, "manual"))) as s:
        s.goto(LOGIN_URL)
        input("Faça o login no navegador que abriu e depois aperte Enter aqui... ")
        print("URL atual:", s.url)


def main():
    load_dotenv()
    ap = argparse.ArgumentParser()
    ap.add_argument("--login-manual", action="store_true")
    ap.add_argument("--pessoa-id", type=int)
    ap.add_argument("--empresa-id", type=int, default=2, help="id da tabela Empresas (escritório)")
    ap.add_argument("--competencia", default="2026-11", help="AAAA-MM")
    ap.add_argument("--tipos", default="tomadas", help="tomadas, prestadas ou tomadas,prestadas")
    ap.add_argument("--visivel", action="store_true", help="mostra o navegador")
    a = ap.parse_args()

    if a.login_manual:
        return _login_manual()
    if not a.pessoa_id:
        ap.error("informe --pessoa-id")

    from contaudi_rpa.domain.models import DocumentType, PersonType, Period, PortalJob, RunContext
    from OnixWeb.rpa.bootstrap import build_prefeitura_primavera_do_leste_use_case
    from OnixWeb.rpa.naming import onix_naming_policy

    tipos = {"tomadas": DocumentType.PREFEITURA_NOTAS_TOMADAS, "prestadas": DocumentType.PREFEITURA_NOTAS_PRESTADAS}
    ano, mes = a.competencia.split("-")
    use_case, portal = build_prefeitura_primavera_do_leste_use_case(
        naming_policy=onix_naming_policy(PASTA_TESTE), headless=not a.visivel, progress=_ProgressoNoTerminal(),
    )
    job = PortalJob(
        portal_key="prefeitura_primavera_do_leste",
        run=RunContext(run_id="teste", empresa_id=a.empresa_id, user="teste"),
        client_ids=[a.pessoa_id], person_type=PersonType.JURIDICA,
        document_types=[tipos[t.strip()] for t in a.tipos.split(",")],
        period=Period(ano=ano, mes=mes),
    )
    print(use_case.execute(portal, job))
    for f in sorted(PASTA_TESTE.rglob("*")):
        if f.is_file():
            print(f"  arquivo: {f} ({f.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
