import sys, threading, time, os
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
    sys.stderr.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
except Exception:
    pass
sys.path.insert(0, r"c:\Onix\Onix")

from datetime import datetime, date
from onix import app
from OnixWeb.addons.models import PessoaJuridica, PessoaFisica, City, UF, Users, ThreadingCounter, logData, db
from sqlalchemy import or_
from OnixWeb.rpautomation.sefaz.MT import MainExecution_Juridica_Padrao, MainExecution_Fisica_Padrao

Ano = 2026
Mes = 8
TAMANHO_BLOCO = 25  # login novo a cada bloco -- se travar (excecao nao
# pega em algum lugar do codigo), perde so esse bloco, nao o resto todo

# Nome unico por EXECUCAO DO SCRIPT (nao por bloco) -- antes usava
# "MainThread" fixo, que colidia com os lotes do PVA (mesmo nome usado
# em run_lote_completo_pva.py/run_pva_fisica.py) e misturava os arquivos
# de ambos na mesma pasta/zip. Ver conversa de 02/09/2026.
NOME_THREAD_LOTE = f"LOTE-SEFAZ-MT-{Ano}{Mes:02d}-{datetime.now().strftime('%Y%m%d%H%M%S')}"

with app.app_context():
    user = Users.query.filter_by(username='FISCAL').first()
    id_empresa = user.id_empresa
    uf = UF.query.filter_by(uf='MT').first()

    # Pula quem ja foi processado com sucesso desde o INICIO DESTE LOTE
    # (nao "hoje" pelo relogio -- date.today() vira a meia-noite e um
    # lote que atravessa a virada do dia passa a contar so as
    # conclusoes depois da meia-noite, reprocessando tudo que ja tinha
    # sido feito antes dela. Confirmado ao vivo em 02/09/2026: a
    # empresa 652 - INTEGRA CONSULTORIA AGRONOMICA LTDA foi reprocessada
    # 5x por causa disso). Fixo em 01/09/2026 00:00, inicio real da
    # competencia 08/2026 sendo processada.
    inicio_hoje = datetime(2026, 9, 1, 0, 0, 0)
    ja_feitos = set()
    logs_ok = logData.query.filter(
        logData.log_title.like('PROCESSOS - %'),
        logData.log_desc.like('Processos finalizados%'),
        logData.data >= inicio_hoje,
    ).all()
    for l in logs_ok:
        ja_feitos.add(l.log_title[len('PROCESSOS - '):])
    print(f"Ja concluidas hoje (serao puladas): {len(ja_feitos)}", flush=True)

    ids_juridica = [e.id for e in (PessoaJuridica.query
                .join(City)
                .filter(PessoaJuridica.id_empresa == id_empresa, PessoaJuridica.active == True)
                .filter(City.uf == uf.uf)
                .filter(or_(PessoaJuridica.sefaz_nfe_saida == True,
                            PessoaJuridica.sefaz_nfe_entrada == True,
                            PessoaJuridica.sefaz_cte_emitido == True,
                            PessoaJuridica.sefaz_cte_tomado == True,
                            PessoaJuridica.sefaz_nfce == True))
                .all()) if e.name not in ja_feitos]

    ids_fisica = [f.id for f in (PessoaFisica.query
               .join(City)
               .filter(PessoaFisica.id_empresa == id_empresa, PessoaFisica.active == True)
               .filter(City.uf == uf.uf)
               .filter(or_(PessoaFisica.sefaz_nfe_saida == True,
                           PessoaFisica.sefaz_nfe_entrada == True,
                           PessoaFisica.sefaz_cte_emitido == True,
                           PessoaFisica.sefaz_cte_tomado == True,
                           PessoaFisica.sefaz_nfce == True))
               .all()) if f.name not in ja_feitos]

    print(f"Restam: Juridica {len(ids_juridica)} | Fisica {len(ids_fisica)}", flush=True)


def em_blocos(lista, tamanho):
    for i in range(0, len(lista), tamanho):
        yield lista[i:i + tamanho]


def rodar_com_blocos(nome_fase, ids, MainExecutionFunc):
    total_blocos = (len(ids) + TAMANHO_BLOCO - 1) // TAMANHO_BLOCO
    nome_thread = NOME_THREAD_LOTE
    threading.current_thread().name = nome_thread
    for i, bloco in enumerate(em_blocos(ids, TAMANHO_BLOCO), start=1):
        with app.app_context():
            ThreadingCounter.query.filter_by(thread_name=nome_thread).delete()
            db.session.add(ThreadingCounter(
                thread_name=nome_thread,
                orgao_exec='SEFAZ',
                tipo_exec='AUTOMACAO',
                user_exec=user.username,
                id_empresa=id_empresa,
                data_exec=datetime.now(),
                nome_arquivo=f"LOTE SEFAZ-MT {Mes:02d}-{Ano}",
                percentil=round((i - 1) / total_blocos * 100),
            ))
            db.session.commit()

        print(f"=== {nome_fase} bloco {i}/{total_blocos} ({len(bloco)} empresas) ===", flush=True)
        try:
            MainExecutionFunc(bloco, 2, Ano, Mes)
        except Exception as e:
            print(f"ERRO no bloco {i} de {nome_fase}: {e}", flush=True)
            print(f"Pulando pro proximo bloco (login novo).", flush=True)
        time.sleep(3)


print("Iniciando Juridica (em blocos)...", flush=True)
rodar_com_blocos("Juridica", ids_juridica, MainExecution_Juridica_Padrao)

print("Iniciando Fisica (em blocos)...", flush=True)
rodar_com_blocos("Fisica", ids_fisica, MainExecution_Fisica_Padrao)

with app.app_context():
    ThreadingCounter.query.filter_by(thread_name=NOME_THREAD_LOTE).update({"percentil": 100})
    db.session.commit()

import shutil
pasta_lote = rf"c:\Onix\Onix\OnixWeb\rpautomation\transactionFiles\{NOME_THREAD_LOTE}"
if os.path.exists(pasta_lote):
    shutil.make_archive(pasta_lote, 'zip', pasta_lote)
    print(f"Zip final criado: {pasta_lote}.zip", flush=True)

print(f"LOTE COMPLETO FINALIZADO. Historico/download em: /fetchlog-{NOME_THREAD_LOTE}", flush=True)
