import sys
import os

sys.path.insert(0, r"c:\Onix\Onix")

from onix import app
from OnixWeb.addons.models import ThreadingCounter, db
from OnixWeb.rpautomation.sefaz.MT import MainExecution_Juridica_Expecifico

# Parameters for test
listaPessoas = [2, 3, 5]
listaParametros = {
    'nfe_saida': True,
    'nfe_entrada': False,
    'cte_emissor': False,
    'cte_tomador': False,
    'nfce_emitida': False
}
EmpresaExec = 2
Ano = 2026
Mes = 5

print("Starting test execution of MainExecution_Juridica_Expecifico...")
with app.app_context():
    # Setup dummy ThreadingCounter entry
    ThreadingCounter.query.filter_by(thread_name='MainThread').delete()
    tc = ThreadingCounter(thread_name='MainThread', percentil=0)
    db.session.add(tc)
    db.session.commit()
    
    try:
        MainExecution_Juridica_Expecifico(
            listaPessoas=listaPessoas,
            listaParametros=listaParametros,
            EmpresaExec=EmpresaExec,
            Ano=Ano,
            Mes=Mes
        )
    finally:
        # Cleanup dummy ThreadingCounter entry
        try:
            ThreadingCounter.query.filter_by(thread_name='MainThread').delete()
            db.session.commit()
        except Exception:
            pass

print("Finished test execution.")
