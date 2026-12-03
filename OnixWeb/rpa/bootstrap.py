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
from pathlib import Path

ENABLE_RPA_ENGINE_V2 = os.getenv("ENABLE_RPA_ENGINE_V2", "false").lower() == "true"


class _SemLlm:
    """Usado quando o pacote openai/LLM local não está disponível: a cascata de
    resolução de campos fica só com determinístico + heurística."""
    def resolve(self, fields, expected_roles, page_url):
        from contaudi_rpa.domain.errors import FieldResolutionError
        raise FieldResolutionError("LLM local não configurado no Onix", field_role=expected_roles[0] if expected_roles else None)


def _llm_resolver(portal_key):
    try:
        from contaudi_rpa.field_resolvers.llm_resolver import LlmFieldResolver
        from contaudi_rpa.llm.client import OpenAICompatibleLLMClient
        return LlmFieldResolver(client=OpenAICompatibleLLMClient(), portal_key=portal_key)
    except ImportError:
        return _SemLlm()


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

    from OnixWeb.rpa.naming import onix_naming_policy
    naming_policy = onix_naming_policy()
    resolver = FallbackFieldResolver(
        deterministic=DeterministicFieldResolver(portal_key="sefaz_mt"),
        heuristic=HeuristicFieldResolver(),
        llm=_llm_resolver("sefaz_mt"),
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


# Perfil persistente PRÓPRIO do motor novo (com a sessão da Prefeitura salva). Separado do
# perfil do Selenium legado (chrome_profile_pva_persistente) de propósito: abrir o mesmo
# perfil em outro navegador/versão pode estragar a sessão que a produção usa hoje.
PERFIL_PREFEITURA_V2 = Path("OnixWeb") / "rpautomation" / "dependencias" / "chrome_profile_pva_v2"


def build_prefeitura_primavera_do_leste_use_case(naming_policy=None, headless=True, progress=None):
    """Prefeitura de Primavera do Leste no motor novo. Só notas tomadas/prestadas
    (Guia ISSQN, Declaração e Encerramento continuam no MT_1.py legado)."""
    from OnixWeb import db
    from OnixWeb.addons.appscontext import app
    from OnixWeb.addons.models import Empresas, PessoaFisica, PessoaJuridica, ThreadingCounter, logData
    from OnixWeb.rpa.credenciais import OnixCredentialsProvider
    from OnixWeb.rpa.naming import onix_naming_policy
    from contaudi_rpa.domain.use_cases import RunPortalAutomationUseCase
    from contaudi_rpa.engines.patchright_engine import PlaywrightEngine
    from contaudi_rpa.field_resolvers.composite import FallbackFieldResolver
    from contaudi_rpa.field_resolvers.deterministic import DeterministicFieldResolver
    from contaudi_rpa.field_resolvers.heuristic import HeuristicFieldResolver
    from contaudi_rpa.field_resolvers.llm_resolver import LlmFieldResolver
    from contaudi_rpa.llm.client import OpenAICompatibleLLMClient
    from contaudi_rpa.persistence.client_repository import SqlAlchemyClientRepository
    from contaudi_rpa.persistence.credentials_repository import EmpresaCredentialsProvider
    from contaudi_rpa.persistence.progress_repository import DbProgressReporter
    from contaudi_rpa.portals.prefeituras.primavera_do_leste import PrefeituraPrimaveraDoLestePortal

    portal_key = "prefeitura_primavera_do_leste"
    resolver = FallbackFieldResolver(
        deterministic=DeterministicFieldResolver(portal_key=portal_key),
        heuristic=HeuristicFieldResolver(),
        llm=_llm_resolver(portal_key),
    )
    naming_policy = naming_policy or onix_naming_policy()
    portal = PrefeituraPrimaveraDoLestePortal(
        field_resolver=resolver, naming_policy=naming_policy,
        profile_dir=PERFIL_PREFEITURA_V2.resolve(), headless=headless,
    )

    use_case = RunPortalAutomationUseCase(
        engine=PlaywrightEngine(),  # sem patches de disfarce
        credentials=OnixCredentialsProvider(EmpresaCredentialsProvider(app, Empresas)),
        clients=SqlAlchemyClientRepository(app, PessoaJuridica, PessoaFisica),
        progress=progress or DbProgressReporter(app, db, ThreadingCounter, logData),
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
