import sys
sys.path.insert(0, r"c:\Onix\Onix")

from onix import app
from OnixWeb.addons.models import ThreadingCounter, db
from OnixWeb.rpautomation.sefaz.MT import MainExecution_Juridica_Expecifico

# So NFCE, pros 2 clientes que TEM Inscricao Estadual (3 e 5), mes mais
# recente ja fechado (agosto/2026) -- pra confirmar se "mes/ano e invalido"
# foi por causa do periodo (maio, 4 meses atras) e nao um bug de codigo.
listaPessoas = [3, 5]
listaParametros = {
    'nfe_saida': False,
    'nfe_entrada': False,
    'cte_emissor': False,
    'cte_tomador': False,
    'nfce_emitida': True
}
EmpresaExec = 2
Ano = 2026
Mes = 8

print("Testando NFCE com mes recente (08/2026)...")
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
