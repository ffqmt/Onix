import sys, threading, os, shutil
from datetime import datetime
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
    sys.stderr.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
except Exception:
    pass
sys.path.insert(0, r"c:\Onix\Onix")

from onix import app
from OnixWeb.addons.models import PessoaJuridica, PessoaFisica, City, ThreadingCounter, Users, db
from sqlalchemy import or_
from OnixWeb.rpautomation.prefeituras.MT_1 import MainExecution_Juridica_Padrao, MainExecution_Fisica_Padrao

Ano = 2026
Mes = 8
EmpresaExec = 2
# Nome unico por execucao -- antes era "MainThread" fixo, que colidia
# com o lote do SEFAZ-MT (mesmo nome usado em run_lote_completo_sefaz.py)
# e misturava os arquivos de ambos na mesma pasta/zip. Ver conversa de
# 02/09/2026.
NOME_THREAD = f"LOTE-PVA-{Ano}{Mes:02d}-{datetime.now().strftime('%Y%m%d%H%M%S')}"

with app.app_context():
    usuario_exec = Users.query.filter_by(username='FISCAL').first()
    cidade = City.query.filter_by(name="Primavera do Leste").first()

    def ativos_pva(Modelo):
        return [p.id for p in (Modelo.query
            .join(City)
            .filter(Modelo.id_empresa == EmpresaExec, Modelo.active == True)
            .filter(City.id == cidade.id)
            .filter(or_(Modelo.pref_enc_tomado == True, Modelo.pref_enc_prestado == True,
                        Modelo.pref_guia_issqn == True, Modelo.pref_rel_tomado == True,
                        Modelo.pref_rel_prestado == True, Modelo.pref_nfe_tomado == True,
                        Modelo.pref_nfe_prestado == True))
            .all())]

    ids_juridica = ativos_pva(PessoaJuridica)
    ids_fisica = ativos_pva(PessoaFisica)
    print(f"Juridica: {len(ids_juridica)} | Fisica: {len(ids_fisica)}", flush=True)

    ThreadingCounter.query.filter_by(thread_name=NOME_THREAD).delete()
    tc = ThreadingCounter(
        thread_name=NOME_THREAD,
        orgao_exec='PREFEITURA',
        tipo_exec='AUTOMACAO',
        user_exec=usuario_exec.username if usuario_exec else None,
        id_empresa=EmpresaExec,
        data_exec=datetime.now(),
        nome_arquivo=f"LOTE PVA {Mes:02d}-{Ano}",
        percentil=0,
    )
    db.session.add(tc)
    db.session.commit()

threading.current_thread().name = NOME_THREAD

listaParametros = {
    'enc_taken': False,
    'enc_provided': False,
    'taken': False,
    'provided': False,
    'issqn': False,
    'nfe_taken': False,
    'nfe_provided': True,  # notas prestadas (PDF+XML) -- validado ao vivo em 01/09/2026
}

print("Iniciando Juridica (PVA)...", flush=True)
try:
    MainExecution_Juridica_Padrao(ids_juridica, listaParametros, EmpresaExec, Ano, Mes)
except Exception as e:
    print(f"ERRO em Juridica PVA: {e}", flush=True)

print("Iniciando Fisica (PVA)...", flush=True)
try:
    MainExecution_Fisica_Padrao(ids_fisica, listaParametros, EmpresaExec, Ano, Mes)
except Exception as e:
    print(f"ERRO em Fisica PVA: {e}", flush=True)

with app.app_context():
    ThreadingCounter.query.filter_by(thread_name=NOME_THREAD).update({"percentil": 100})
    db.session.commit()

pasta_lote = rf"c:\Onix\Onix\OnixWeb\rpautomation\transactionFiles\{NOME_THREAD}"
if os.path.exists(pasta_lote):
    shutil.make_archive(pasta_lote, 'zip', pasta_lote)
    print(f"Zip final criado: {pasta_lote}.zip", flush=True)

print(f"LOTE PVA (PRESTADOS) FINALIZADO. Historico/download em: /fetchlog-{NOME_THREAD}", flush=True)
