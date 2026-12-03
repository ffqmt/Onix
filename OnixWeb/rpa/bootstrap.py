"""Composition root: the only module in OnixWeb/rpa that imports the heavy
concrete adapters (Patchright, the OpenAI-compatible LLM client) for real.
Nothing else in OnixWeb/rpa or in the web layer should import
contaudi_rpa.engines / contaudi_rpa.llm.client directly -- go through
build_sefaz_mt_use_case() so routes/scheduler stay decoupled from which
engine backs a given portal (this is what Fase 0's PortalRegistry started;
this module is where it actually gets wired for the pilot).

Gated behind ENABLE_RPA_ENGINE_V2 -- importing this module is safe (no
patchright/openai import happens at module load, only inside the builder
functions), but nothing calls it yet unless the flag is set. Legacy
MT.py/MT_1.py remain the default path.
"""
from __future__ import annotations

import os

ENABLE_RPA_ENGINE_V2 = os.getenv("ENABLE_RPA_ENGINE_V2", "false").lower() == "true"


def build_sefaz_mt_use_case():
    from OnixWeb import db
    from OnixWeb.addons.appscontext import app
    from OnixWeb.addons.models import Empresas, PessoaFisica, PessoaJuridica, ThreadingCounter, logData
    from contaudi_rpa.domain.use_cases import RunPortalAutomationUseCase
    from contaudi_rpa.engines.patchright_engine import PlaywrightEngine
    from contaudi_rpa.field_resolvers.composite import FallbackFieldResolver
    from contaudi_rpa.field_resolvers.deterministic import DeterministicFieldResolver
    from contaudi_rpa.field_resolvers.heuristic import HeuristicFieldResolver
    from contaudi_rpa.field_resolvers.llm_resolver import LlmFieldResolver
    from contaudi_rpa.llm.client import OpenAICompatibleLLMClient
    from contaudi_rpa.persistence.client_repository import SqlAlchemyClientRepository
    from contaudi_rpa.persistence.credentials_repository import EmpresaCredentialsProvider
    from contaudi_rpa.persistence.download_naming import FilesystemDownloadNamingPolicy
    from contaudi_rpa.persistence.progress_repository import DbProgressReporter
    from contaudi_rpa.portals.sefaz.mt import SefazMtPortal
    from pathlib import Path

    naming_policy = FilesystemDownloadNamingPolicy(Path("OnixWeb") / "rpautomation" / "transactionFiles")
    resolver = FallbackFieldResolver(
        deterministic=DeterministicFieldResolver(portal_key="sefaz_mt"),
        heuristic=HeuristicFieldResolver(),
        llm=LlmFieldResolver(client=OpenAICompatibleLLMClient(), portal_key="sefaz_mt"),
    )
    portal = SefazMtPortal(field_resolver=resolver, naming_policy=naming_policy)

    use_case = RunPortalAutomationUseCase(
        engine=PlaywrightEngine(),  # sem patches de disfarce; portal protegido -> PortalProtectionError
        credentials=EmpresaCredentialsProvider(app, Empresas),
        clients=SqlAlchemyClientRepository(app, PessoaJuridica, PessoaFisica),
        progress=DbProgressReporter(app, db, ThreadingCounter, logData),
        naming_policy=naming_policy,
    )
    return use_case, portal


def run_sefaz_mt_v2(thread_name, empresa_id, user, client_ids, person_type_str, ano, mes):
    """Thread target for the V2 engine, mirroring the legacy MainExecution_*
    signature shape closely enough to drop into the same
    `threading.Thread(target=..., name=thread_name)` call site in
    aditional_routes/routes.py. Only reached when ENABLE_RPA_ENGINE_V2=true
    and estado == 'MT' -- everything else still goes through
    portal_registry / legacy MT.py unchanged."""
    from contaudi_rpa.domain.models import DocumentType, PersonType, Period, PortalJob, RunContext

    use_case, portal = build_sefaz_mt_use_case()
    run = RunContext(run_id=thread_name, empresa_id=empresa_id, user=user)
    job = PortalJob(
        portal_key="sefaz_mt",
        run=run,
        client_ids=[int(cid) for cid in client_ids if str(cid).strip()],
        person_type=PersonType.JURIDICA if person_type_str == "Juridica" else PersonType.FISICA,
        document_types=[
            DocumentType.NFE_SAIDA, DocumentType.NFE_ENTRADA,
            DocumentType.CTE_EMISSOR, DocumentType.CTE_TOMADOR,
            DocumentType.NFCE,
        ],
        period=Period(ano=str(ano), mes=str(mes).zfill(2)),
    )
    use_case.execute(portal, job)


def build_prefeitura_primavera_do_leste_use_case():
    """Mesma composição de build_sefaz_mt_use_case(), motor/portal trocados.
    Só login() está mapeado contra o portal real (ver docstring de
    primavera_do_leste.py) -- fetch_document() sempre devolve ok=False até
    alguém com acesso real portar as telas de consulta."""
    from OnixWeb import db
    from OnixWeb.addons.appscontext import app
    from OnixWeb.addons.models import Empresas, PessoaFisica, PessoaJuridica, ThreadingCounter, logData
    from contaudi_rpa.domain.use_cases import RunPortalAutomationUseCase
    from contaudi_rpa.engines.patchright_engine import PlaywrightEngine
    from contaudi_rpa.field_resolvers.composite import FallbackFieldResolver
    from contaudi_rpa.field_resolvers.deterministic import DeterministicFieldResolver
    from contaudi_rpa.field_resolvers.heuristic import HeuristicFieldResolver
    from contaudi_rpa.field_resolvers.llm_resolver import LlmFieldResolver
    from contaudi_rpa.llm.client import OpenAICompatibleLLMClient
    from contaudi_rpa.persistence.client_repository import SqlAlchemyClientRepository
    from contaudi_rpa.persistence.credentials_repository import EmpresaCredentialsProvider
    from contaudi_rpa.persistence.download_naming import FilesystemDownloadNamingPolicy
    from contaudi_rpa.persistence.progress_repository import DbProgressReporter
    from contaudi_rpa.portals.prefeituras.primavera_do_leste import PrefeituraPrimaveraDoLestePortal
    from pathlib import Path

    portal_key = "prefeitura_primavera_do_leste"
    resolver = FallbackFieldResolver(
        deterministic=DeterministicFieldResolver(portal_key=portal_key),
        heuristic=HeuristicFieldResolver(),
        llm=LlmFieldResolver(client=OpenAICompatibleLLMClient(), portal_key=portal_key),
    )
    naming_policy = FilesystemDownloadNamingPolicy(Path("OnixWeb") / "rpautomation" / "transactionFiles")
    portal = PrefeituraPrimaveraDoLestePortal(field_resolver=resolver, naming_policy=naming_policy)

    use_case = RunPortalAutomationUseCase(
        engine=PlaywrightEngine(),  # sem patches de disfarce; portal protegido -> PortalProtectionError
        credentials=EmpresaCredentialsProvider(app, Empresas),
        clients=SqlAlchemyClientRepository(app, PessoaJuridica, PessoaFisica),
        progress=DbProgressReporter(app, db, ThreadingCounter, logData),
        naming_policy=naming_policy,
    )
    return use_case, portal


def run_prefeitura_primavera_do_leste_v2(thread_name, empresa_id, user, client_ids, person_type_str, ano, mes):
    """Thread target análogo a run_sefaz_mt_v2, pra Primavera do Leste.

    document_types cobre só notas tomadas/prestadas (01/09/2026,
    fetch_document mapeado e implementado pra essas duas -- ver docstring
    de primavera_do_leste.py). Guia ISSQN e Declaração ainda não têm
    fetch_document, então não entram aqui -- pedir esses tipos hoje
    devolveria ok=False explicando o motivo, mas nem vale a pena tentar
    até a Fase seguinte portar as duas telas que faltam."""
    from contaudi_rpa.domain.models import DocumentType, PersonType, Period, PortalJob, RunContext

    use_case, portal = build_prefeitura_primavera_do_leste_use_case()
    run = RunContext(run_id=thread_name, empresa_id=empresa_id, user=user)
    job = PortalJob(
        portal_key="prefeitura_primavera_do_leste",
        run=run,
        client_ids=[int(cid) for cid in client_ids if str(cid).strip()],
        person_type=PersonType.JURIDICA if person_type_str == "Juridica" else PersonType.FISICA,
        document_types=[DocumentType.PREFEITURA_NOTAS_TOMADAS, DocumentType.PREFEITURA_NOTAS_PRESTADAS],
        period=Period(ano=str(ano), mes=str(mes).zfill(2)),
    )
    use_case.execute(portal, job)
