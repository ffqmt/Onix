import sys
import os

sys.path.insert(0, r"c:\Onix\Onix")

from onix import app
from OnixWeb.addons.models import ThreadingCounter, db
from OnixWeb.rpautomation.sefaz.MT import MainExecution_Juridica_Expecifico

# Mesmo padrao de teste_exec_nfe_saida.py, mas com os 5 tipos de
# documento ligados -- pra verificar que a correcao do login (certificado
# via UIA + seletor de Tipo de Usuario por sufixo) nao quebrou nenhum dos
# outros fluxos que dependem do mesmo login/navegacao.
listaPessoas = [2, 3, 5]
listaParametros = {
    'nfe_saida': True,
    'nfe_entrada': True,
    'cte_emissor': True,
    'cte_tomador': True,
    'nfce_emitida': True
}
EmpresaExec = 2
Ano = 2026
Mes = 5

print("Starting test execution of MainExecution_Juridica_Expecifico (todos os tipos de documento)...")
with app.app_context():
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
        try:
            ThreadingCounter.query.filter_by(thread_name='MainThread').delete()
            db.session.commit()
        except Exception:
            pass

print("Finished test execution.")
