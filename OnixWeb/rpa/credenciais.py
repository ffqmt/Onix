"""Credenciais dos portais para o motor novo, nas mesmas fontes do Onix legado.

- Prefeitura de Primavera do Leste: login de CONTADOR (multi-empresa) em PVA_LOGIN/PVA_SENHA
  no .env (igual MT_1.exec_LOGIN). Os campos login_prefeitura/senha_prefeitura por empresa
  nunca funcionaram nesse portal.
- Demais portais: colunas da tabela Empresas (EmpresaCredentialsProvider da contaudi_rpa).
"""
import os

from contaudi_rpa.domain.models import Credentials


class OnixCredentialsProvider:
    def __init__(self, empresa_provider, env=os.environ):
        self._empresa = empresa_provider
        self._env = env

    def get_login(self, empresa_id: int, portal: str) -> Credentials:
        if portal in ("prefeitura", "prefeitura_primavera_do_leste"):
            return Credentials(login=self._env.get("PVA_LOGIN", ""), senha=self._env.get("PVA_SENHA", ""))
        return self._empresa.get_login(empresa_id, portal)
