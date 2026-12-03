import sys, threading, os, shutil
from datetime import datetime
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
    sys.stderr.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
except Exception:
    pass
sys.path.insert(0, r"c:\Onix\Onix")

from onix import app
from OnixWeb.addons.models import PessoaFisica, City, ThreadingCounter, Users, db
from sqlalchemy import or_
from OnixWeb.rpautomation.prefeituras.MT_1 import MainExecution_Fisica_Padrao

Ano = 2026
Mes = 8
EmpresaExec = 2
# Nome unico por execucao -- ver run_lote_completo_pva.py (mesmo motivo:
# "MainThread" fixo colidia com outros lotes).
NOME_THREAD = f"LOTE-PVA-FISICA-{Ano}{Mes:02d}-{datetime.now().strftime('%Y%m%d%H%M%S')}"

with app.app_context():
    usuario_exec = Users.query.filter_by(username='FISCAL').first()
    cidade = City.query.filter_by(name="Primavera do Leste").first()
    ids_fisica = [p.id for p in (PessoaFisica.query
        .join(City)
        .filter(PessoaFisica.id_empresa == EmpresaExec, PessoaFisica.active == True)
        .filter(City.id == cidade.id)
        .filter(or_(PessoaFisica.pref_enc_tomado == True, PessoaFisica.pref_enc_prestado == True,
                    PessoaFisica.pref_guia_issqn == True, PessoaFisica.pref_rel_tomado == True,
                    PessoaFisica.pref_rel_prestado == True, PessoaFisica.pref_nfe_tomado == True,
                    PessoaFisica.pref_nfe_prestado == True))
        .all())]
    print(f"Fisica: {len(ids_fisica)}", flush=True)

    ThreadingCounter.query.filter_by(thread_name=NOME_THREAD).delete()
    db.session.add(ThreadingCounter(
        thread_name=NOME_THREAD,
        orgao_exec='PREFEITURA',
        tipo_exec='AUTOMACAO',
        user_exec=usuario_exec.username if usuario_exec else None,
        id_empresa=EmpresaExec,
        data_exec=datetime.now(),
        nome_arquivo=f"LOTE PVA FISICA {Mes:02d}-{Ano}",
        percentil=0,
    ))
    db.session.commit()

threading.current_thread().name = NOME_THREAD

listaParametros = {
    'enc_taken': False, 'enc_provided': False, 'taken': False, 'provided': False,
    'issqn': False, 'nfe_taken': False, 'nfe_provided': True,
}

print("Iniciando Fisica (PVA)...", flush=True)
MainExecution_Fisica_Padrao(ids_fisica, listaParametros, EmpresaExec, Ano, Mes)

with app.app_context():
    ThreadingCounter.query.filter_by(thread_name=NOME_THREAD).update({"percentil": 100})
    db.session.commit()

pasta_lote = rf"c:\Onix\Onix\OnixWeb\rpautomation\transactionFiles\{NOME_THREAD}"
if os.path.exists(pasta_lote):
    shutil.make_archive(pasta_lote, 'zip', pasta_lote)
    print(f"Zip final criado: {pasta_lote}.zip", flush=True)

print(f"LOTE PVA FISICA FINALIZADO. Historico/download em: /fetchlog-{NOME_THREAD}", flush=True)
