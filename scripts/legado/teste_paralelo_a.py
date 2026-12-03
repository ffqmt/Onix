import sys
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass
sys.path.insert(0, r"c:\Onix\Onix")
import threading
from onix import app
from OnixWeb.addons.models import ThreadingCounter, db
from OnixWeb.rpautomation.sefaz.MT import MainExecution_Juridica_Expecifico

threading.current_thread().name = "paralelo-A"
listaParametros = {'nfe_saida': True, 'nfe_entrada': False, 'cte_emissor': False, 'cte_tomador': False, 'nfce_emitida': False}
with app.app_context():
    ThreadingCounter.query.filter_by(thread_name='paralelo-A').delete()
    db.session.add(ThreadingCounter(thread_name='paralelo-A', percentil=0))
    db.session.commit()

print("PARALELO-A iniciando...")
MainExecution_Juridica_Expecifico([2], listaParametros, 2, 2026, 5)
print("PARALELO-A concluido.")
