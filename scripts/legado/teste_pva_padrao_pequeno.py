import sys, time
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
    sys.stderr.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
except Exception:
    pass
sys.path.insert(0, r"c:\Onix\Onix")

from onix import app
from OnixWeb.addons.models import PessoaJuridica, ThreadingCounter, db
from OnixWeb.rpautomation.prefeituras.MT_1 import MainExecution_Juridica_Padrao
import threading

NOME_THREAD = "teste-pva-padrao"
threading.current_thread().name = NOME_THREAD

with app.app_context():
    # Reusa empresas ja conhecidas/validadas manualmente hoje.
    candidatos = ["14497919000147", "44649543000100"]  # INTEGRA CONSULTORIA, CLINICA AMORIM
    ids = [p.id for p in PessoaJuridica.query.filter(PessoaJuridica.cnpj_cpf.in_(candidatos)).all()]
    print(f"Testando com ids: {ids}")

    ThreadingCounter.query.filter_by(thread_name=NOME_THREAD).delete()
    tc = ThreadingCounter(thread_name=NOME_THREAD, percentil=0)
    db.session.add(tc)
    db.session.commit()

listaParametros = {
    'enc_taken': False,
    'enc_provided': False,
    'taken': False,
    'provided': False,
    'issqn': False,
    'nfe_taken': False,
    'nfe_provided': True,  # notas prestadas (PDF+XML), ja validado manualmente hoje
}

print("Iniciando MainExecution_Juridica_Padrao (PVA)...")
MainExecution_Juridica_Padrao(ids, listaParametros, 2, 2026, 8)
print("Teste concluido.")
