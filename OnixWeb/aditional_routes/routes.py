# -*- encoding: utf-8 -*-
import os
import hashlib
import json
import threading
from datetime import datetime
from time import sleep

import pytz
from flask import render_template, redirect, request, url_for, flash, make_response, send_file, jsonify
from jinja2 import TemplateNotFound
from flask_login import (
    current_user,
    login_user,
    logout_user, login_required
)
from sqlalchemy import func, or_
from sqlalchemy.orm import joinedload

from OnixWeb import db, login_manager, csrf
from OnixWeb.addons.agendamentos import scheduler, agendamentoAddSchenduler
from OnixWeb.addons.util import get_segment, log_message
from OnixWeb.aditional_routes import blueprint
from OnixWeb.addons.models import Users, Empresas, PessoaJuridica, City, PessoaFisica, ThreadingCounter, logData, UF, \
    AgendamentosRPA
from OnixWeb.rpautomation.prefeituras import MT_1
from OnixWeb.rpautomation.sefaz import MT

basedir = os.path.abspath('')
root_path = os.path.abspath('')

CUSTOM_DB_PATH = None
CUSTOM_ROOT_PATH = None

def get_root_path():
    global CUSTOM_ROOT_PATH
    if CUSTOM_ROOT_PATH:
        return CUSTOM_ROOT_PATH
    return root_path


def checkOnOff(x):
    if x == 'on':
        return True
    else:
        return False


def montarParametrosReenvio(rota, tipo_pessoa, tipo, listaPessoas, listaParametros,
                            competenciaAno, competenciaMes, estado=None, id_cidade=None):
    """Serializa tudo que uma automação (SEFAZ ou Prefeitura) precisa pra
    ser disparada de novo -- guardado em ThreadingCounter.parametros_json
    pro botão "Reenviar" no Histórico de Execuções. Antes disso existir,
    uma execução que travasse cedo (ex: crash do chromedriver) perdia pra
    sempre quais clientes/período tinham sido selecionados -- só existia
    no corpo do POST da tela, nunca persistido em lugar nenhum (achado ao
    vivo 14/09/2026, com 4 execuções travadas sem como saber o que eram)."""
    return json.dumps({
        'rota': rota,  # 'sefaz' | 'prefeitura'
        'estado': estado,
        'id_cidade': id_cidade,
        'tipo_pessoa': tipo_pessoa,  # 'Fisica' | 'Juridica'
        'tipo': tipo,  # 'padrao' | 'expecifico'
        'listaPessoas': listaPessoas,
        'listaParametros': listaParametros,
        'competenciaAno': competenciaAno,
        'competenciaMes': competenciaMes,
    })


@blueprint.app_context_processor
def processorDadosAdicionais():
    def agora():
        agora = datetime.now()
        fuso_horario = pytz.timezone("America/Cuiaba")
        agora = fuso_horario.localize(agora)
        return agora

    def listCity():
        city = []
        CT = City.query.filter_by(active=1).all()
        for c in CT:
            city.append(
                {
                    "id": c.id,
                    "name": c.name_uf
                }
            )
        return city

    def CityTable():
        city = City.query.filter_by(active=1).all()
        return city

    def UFTable():
        uf = UF.query.all()
        return uf

    def EmpresasCidadePrefeituras(id_cidade):
        empresas = (PessoaJuridica.query
                    .filter_by(id_city=id_cidade, id_empresa=current_user.empresa.id, active=True)
                    .filter(PessoaJuridica.password != '')
                    .filter(or_(PessoaJuridica.pref_enc_tomado == True,
                                PessoaJuridica.pref_enc_prestado == True,
                                PessoaJuridica.pref_guia_issqn == True,
                                PessoaJuridica.pref_rel_tomado == True,
                                PessoaJuridica.pref_rel_prestado == True,
                                PessoaJuridica.pref_nfe_tomado == True,
                                PessoaJuridica.pref_nfe_prestado == True))
                    .all())
        return empresas

    def FisicasCidadePrefeituras(id_cidade):
        fisicas = (PessoaFisica.query
                   .filter_by(id_city=id_cidade, id_empresa=current_user.empresa.id, active=True)
                   .filter(PessoaFisica.password != '')
                   .filter(or_(PessoaFisica.pref_enc_tomado == True,
                               PessoaFisica.pref_enc_prestado == True,
                               PessoaFisica.pref_guia_issqn == True,
                               PessoaFisica.pref_rel_tomado == True,
                               PessoaFisica.pref_rel_prestado == True,
                               PessoaFisica.pref_nfe_tomado == True,
                               PessoaFisica.pref_nfe_prestado == True))
                   .all())
        return fisicas

    def EmpresasEstadoSefaz(id_uf):
        uf = UF.query.filter_by(id=id_uf).first()
        empresas = (PessoaJuridica.query
                    .join(City)
                    .options(joinedload(PessoaJuridica.city))
                    .filter(PessoaJuridica.id_empresa == current_user.empresa.id,
                            PessoaJuridica.active == True)
                    .filter(City.uf == uf.uf)
                    .filter(or_(PessoaJuridica.sefaz_nfe_saida == True,
                                PessoaJuridica.sefaz_nfe_entrada == True,
                                PessoaJuridica.sefaz_cte_emitido == True,
                                PessoaJuridica.sefaz_cte_tomado == True,
                                PessoaJuridica.sefaz_nfce == True))
                    .all())
        return empresas

    def FisicasEstadoSefaz(id_uf):
        uf = UF.query.filter_by(id=id_uf).first()
        fisicas = (PessoaFisica.query
                   .join(City)
                   .options(joinedload(PessoaFisica.city))
                   .filter(PessoaFisica.id_empresa == current_user.empresa.id,
                           PessoaFisica.active == True)
                   .filter(City.uf == uf.uf)
                   .filter(or_(PessoaFisica.sefaz_nfe_saida == True,
                               PessoaFisica.sefaz_nfe_entrada == True,
                               PessoaFisica.sefaz_cte_emitido == True,
                               PessoaFisica.sefaz_cte_tomado == True,
                               PessoaFisica.sefaz_nfce == True))
                   .all())
        print(fisicas)
        return fisicas

    def dadosAgendamento(id_agendamento):
        agendamento = AgendamentosRPA.query.filter_by(id=id_agendamento).first()
        return agendamento

    def getJob(id_agendamento):
        try:
            job = scheduler.get_job(f'{id_agendamento}')
        except Exception:
            job = []
        return job

    return dict(listCity=listCity,
                CityTable=CityTable,
                EmpresasCidadePrefeituras=EmpresasCidadePrefeituras,
                FisicasCidadePrefeituras=FisicasCidadePrefeituras,
                UFTable=UFTable,
                EmpresasEstadoSefaz=EmpresasEstadoSefaz,
                FisicasEstadoSefaz=FisicasEstadoSefaz,
                dadosAgendamento=dadosAgendamento,
                getJob=getJob,
                agora=agora)


@blueprint.route('/param-cad-pessoajuridica', methods=['GET', 'POST'])
@login_required
def param_cad_pessoajuridica():
    segment = get_segment(request)
    if request.method == 'GET':
        ''
    elif request.method == 'POST' and 'salvarAlteracoes' in request.form:
        try:
            checagemCNPJ = (PessoaJuridica.query
                            .filter_by(
                cnpj_cpf=request.form.get('cnpj_cpf').replace('.', '').replace('/', '').replace('-', ''))
                            .filter(PessoaJuridica.id != request.form.get('id'))
                            .first())
            checagemIE = (PessoaJuridica.query
                          .filter(PessoaJuridica.ie != '')
                          .filter_by(ie=request.form.get('ie'))
                          .filter(PessoaJuridica.id != request.form.get('id'))
                          .first())
            if checagemIE:
                raise Exception('IE#Duplicated')
            if checagemCNPJ:
                raise Exception('CNPJ#Duplicated')

            cadastro = PessoaJuridica.query.filter_by(id=request.form.get('id'),
                                                      id_empresa=current_user.empresa.id).first()
            cadastro.id_empresa = current_user.empresa.id
            cadastro.name = request.form.get('name')
            cadastro.cnpj_cpf = request.form.get('cnpj_cpf').replace('.', '').replace('/', '').replace('-', '')
            cadastro.ie = request.form.get('ie')
            cadastro.password = request.form.get('password')
            cadastro.id_city = int(request.form.get('city'))

            cadastro.pref_enc_tomado = checkOnOff(request.form.get('pref_enc_tomado'))
            cadastro.pref_enc_prestado = checkOnOff(request.form.get('pref_enc_prestado'))
            cadastro.pref_guia_issqn = checkOnOff(request.form.get('pref_guia_issqn'))
            cadastro.pref_rel_tomado = checkOnOff(request.form.get('pref_rel_tomado'))
            cadastro.pref_rel_prestado = checkOnOff(request.form.get('pref_rel_prestado'))
            cadastro.pref_nfe_tomado = checkOnOff(request.form.get('pref_nfe_tomado'))
            cadastro.pref_nfe_prestado = checkOnOff(request.form.get('pref_nfe_prestado'))
            cadastro.sefaz_nfe_saida = checkOnOff(request.form.get('sefaz_nfe_saida'))
            cadastro.sefaz_nfe_entrada = checkOnOff(request.form.get('sefaz_nfe_entrada'))
            cadastro.sefaz_cte_emitido = checkOnOff(request.form.get('sefaz_cte_emitido'))
            cadastro.sefaz_cte_tomado = checkOnOff(request.form.get('sefaz_cte_tomado'))
            cadastro.sefaz_nfce = checkOnOff(request.form.get('sefaz_nfce'))
            cadastro.active = checkOnOff(request.form.get('active'))
            cadastro.active_mensal = checkOnOff(request.form.get('active_mensal'))

            db.session.commit()
            flash([f"Alterações salvas com sucesso!", "OK", "", "mensagem"],
                  [f"Sucesso", "success"],
                  )
        except Exception as e:
            db.session.rollback()
            if 'CNPJ#Duplicated' in str(e):
                flash([f"Já existe um cadastro com esse CNPJ.", "OK", "", "mensagem"],
                      [f"Cadastro Duplicado", "error"],
                      )
            elif 'IE#Duplicated' in str(e):
                flash([f"Já existe um cadastro com essa IE.", "OK", "", "mensagem"],
                      [f"Cadastro Duplicado", "error"],
                      )
            else:
                flash([f"Erro ao salvar informações no banco de dados.", "OK", "", "mensagem"],
                      [f"Erro de BD", "error"],
                      )

    elif request.method == 'POST' and 'addCadastro' in request.form:
        try:
            checagemCNPJ = (PessoaJuridica.query
                            .filter(PessoaJuridica.id_empresa == current_user.empresa.id)
                            .filter_by(
                cnpj_cpf=request.form.get('cnpj_cpf').replace('.', '').replace('/', '').replace('-', ''))
                            .first())
            checagemIE = (PessoaJuridica.query
                          .filter(PessoaJuridica.id_empresa == current_user.empresa.id)
                          .filter(PessoaJuridica.ie != '')
                          .filter_by(ie=request.form.get('ie'))
                          .first())
            if checagemIE:
                raise Exception('IE#Duplicated')
            if checagemCNPJ:
                raise Exception('CNPJ#Duplicated')
            NewCad = PessoaJuridica()
            NewCad.id_empresa = current_user.empresa.id
            NewCad.name = request.form.get('name')
            NewCad.cnpj_cpf = request.form.get('cnpj_cpf').replace('.', '').replace('/', '').replace('-', '')
            NewCad.ie = request.form.get('ie')
            NewCad.password = request.form.get('password')
            NewCad.id_city = int(request.form.get('city'))

            NewCad.pref_enc_tomado = checkOnOff(request.form.get('pref_enc_tomado'))
            NewCad.pref_enc_prestado = checkOnOff(request.form.get('pref_enc_prestado'))
            NewCad.pref_guia_issqn = checkOnOff(request.form.get('pref_guia_issqn'))
            NewCad.pref_rel_tomado = checkOnOff(request.form.get('pref_rel_tomado'))
            NewCad.pref_rel_prestado = checkOnOff(request.form.get('pref_rel_prestado'))
            NewCad.pref_nfe_tomado = checkOnOff(request.form.get('pref_nfe_tomado'))
            NewCad.pref_nfe_prestado = checkOnOff(request.form.get('pref_nfe_prestado'))
            NewCad.sefaz_nfe_saida = checkOnOff(request.form.get('sefaz_nfe_saida'))
            NewCad.sefaz_nfe_entrada = checkOnOff(request.form.get('sefaz_nfe_entrada'))
            NewCad.sefaz_cte_emitido = checkOnOff(request.form.get('sefaz_cte_emitido'))
            NewCad.sefaz_cte_tomado = checkOnOff(request.form.get('sefaz_cte_tomado'))
            NewCad.sefaz_nfce = checkOnOff(request.form.get('sefaz_nfce'))
            NewCad.active = checkOnOff(request.form.get('active'))
            NewCad.active_mensal = checkOnOff(request.form.get('active_mensal'))

            db.session.add(NewCad)
            db.session.commit()
            flash([f"Cadastro adicionado com sucesso!", "OK", "", "mensagem"],
                  [f"Sucesso", "success"],
                  )
        except Exception as e:
            print(e)
            db.session.rollback()
            if 'CNPJ#Duplicated' in str(e):
                flash([f"Já existe um cadastro com esse CNPJ.", "OK", "", "mensagem"],
                      [f"Cadastro Duplicado", "error"],
                      )
            elif 'IE#Duplicated' in str(e):
                flash([f"Já existe um cadastro com essa IE.", "OK", "", "mensagem"],
                      [f"Cadastro Duplicado", "error"],
                      )
            else:
                flash([f"Erro ao salvar informações no banco de dados.", "OK", "", "mensagem"],
                      [f"Erro de BD", "error"],
                      )

    elif request.method == 'POST' and 'deletarCadastro' in request.form:
        try:
            delCad = PessoaJuridica.query.filter_by(id=request.form.get('deletarCadastro'),
                                                    id_empresa=current_user.empresa.id).first()
            db.session.delete(delCad)
            db.session.commit()
            flash([f"Cadastro deletado com sucesso!", "OK", "", "mensagem"],
                  [f"Sucesso", "success"],
                  )
        except Exception as e:
            print(e)
            db.session.rollback()
            flash([f"Erro ao salvar informações no banco de dados.", "OK", "", "mensagem"],
                  [f"Erro de BD", "error"],
                  )

    JuridicaRDA = (PessoaJuridica.query
                   .filter_by(id_empresa=current_user.empresa.id)
                   .all())
    return render_template('sistemas/RPAS/parametrizacoes/cadastros/pessoajuridica.html',
                           segment=segment,
                           JuridicaRDA=JuridicaRDA)


@blueprint.route('/fetchEditJuridica', methods=['POST'])
@login_required
def fetchEditJuridica():
    response = make_response()
    segment = get_segment(request)
    dados = request.get_json()
    edit = PessoaJuridica.query.filter_by(id=dados[0], id_empresa=current_user.empresa.id).first()
    response.data = render_template('sistemas/RPAS/parametrizacoes/cadastros/modals/modal_rda_edit.html',
                                    segment=segment,
                                    cadEdit=edit)
    response.headers['style'] = 'notice1'
    response.headers['title'] = 'Alterando Empresa!'
    response.headers['message'] = f'empresa {edit.name} esta sendo alterada!'
    return response


@blueprint.route('/fetchDelJuridica', methods=['POST'])
@login_required
def fetchDelJuridica():
    response = make_response()
    segment = get_segment(request)
    dados = request.get_json()
    delet = PessoaJuridica.query.filter_by(id=dados[0], id_empresa=current_user.empresa.id).first()
    response.data = render_template('sistemas/RPAS/parametrizacoes/cadastros/modals/modal_rda_del.html',
                                    segment=segment,
                                    cadDel=delet)
    response.headers['style'] = 'warning1'
    response.headers['title'] = 'Deletando Empresa!'
    response.headers['message'] = f'empresa {delet.name} esta sendo deletada!'
    return response


@blueprint.route('/param-cad-pessoafisica', methods=['GET', 'POST'])
@login_required
def param_cad_pessoafisica():
    segment = get_segment(request)
    if request.method == 'GET':
        ''
    elif request.method == 'POST' and 'salvarAlteracoes' in request.form:
        try:
            checagemIE = (PessoaFisica.query
                          .filter(PessoaFisica.id_empresa == current_user.empresa.id)
                          .filter(PessoaFisica.ie != '')
                          .filter_by(ie=request.form.get('ie'))
                          .filter(PessoaFisica.id != request.form.get('id'))
                          .first())
            if checagemIE:
                raise Exception('IE#Duplicated')

            cadastro = PessoaFisica.query.filter_by(id=request.form.get('id'),
                                                    id_empresa=current_user.empresa.id).first()
            cadastro.id_empresa = current_user.empresa.id
            cadastro.name = request.form.get('name')
            cadastro.cnpj_cpf = request.form.get('cnpj_cpf').replace('.', '').replace('/', '').replace('-', '')
            cadastro.ie = request.form.get('ie')
            cadastro.password = request.form.get('password')
            cadastro.id_city = int(request.form.get('city'))

            cadastro.pref_enc_tomado = checkOnOff(request.form.get('pref_enc_tomado'))
            cadastro.pref_enc_prestado = checkOnOff(request.form.get('pref_enc_prestado'))
            cadastro.pref_guia_issqn = checkOnOff(request.form.get('pref_guia_issqn'))
            cadastro.pref_rel_tomado = checkOnOff(request.form.get('pref_rel_tomado'))
            cadastro.pref_rel_prestado = checkOnOff(request.form.get('pref_rel_prestado'))
            cadastro.pref_nfe_tomado = checkOnOff(request.form.get('pref_nfe_tomado'))
            cadastro.pref_nfe_prestado = checkOnOff(request.form.get('pref_nfe_prestado'))
            cadastro.sefaz_nfe_saida = checkOnOff(request.form.get('sefaz_nfe_saida'))
            cadastro.sefaz_nfe_entrada = checkOnOff(request.form.get('sefaz_nfe_entrada'))
            cadastro.sefaz_cte_emitido = checkOnOff(request.form.get('sefaz_cte_emitido'))
            cadastro.sefaz_cte_tomado = checkOnOff(request.form.get('sefaz_cte_tomado'))
            cadastro.sefaz_nfce = checkOnOff(request.form.get('sefaz_nfce'))
            cadastro.active = checkOnOff(request.form.get('active'))
            cadastro.active_mensal = checkOnOff(request.form.get('active_mensal'))

            db.session.commit()
            flash([f"Alterações salvas com sucesso!", "OK", "", "mensagem"],
                  [f"Sucesso", "success"],
                  )
        except Exception as e:
            db.session.rollback()
            if 'IE#Duplicated' in str(e):
                flash([f"Já existe um cadastro com essa IE.", "OK", "", "mensagem"],
                      [f"Cadastro Duplicado", "error"],
                      )
            else:
                flash([f"Erro ao salvar informações no banco de dados.", "OK", "", "mensagem"],
                      [f"Erro de BD", "error"],
                      )

    elif request.method == 'POST' and 'addCadastro' in request.form:
        try:
            checagemIE = (PessoaFisica.query
                          .filter(PessoaFisica.id_empresa == current_user.empresa.id)
                          .filter(PessoaFisica.ie != '')
                          .filter_by(ie=request.form.get('ie'))
                          .first())
            if checagemIE:
                raise Exception('IE#Duplicated')

            NewCad = PessoaFisica()
            NewCad.id_empresa = current_user.empresa.id
            NewCad.name = request.form.get('name')
            NewCad.cnpj_cpf = request.form.get('cnpj_cpf').replace('.', '').replace('/', '').replace('-', '')
            NewCad.ie = request.form.get('ie')
            NewCad.password = request.form.get('password')
            NewCad.id_city = int(request.form.get('city'))

            NewCad.pref_enc_tomado = checkOnOff(request.form.get('pref_enc_tomado'))
            NewCad.pref_enc_prestado = checkOnOff(request.form.get('pref_enc_prestado'))
            NewCad.pref_guia_issqn = checkOnOff(request.form.get('pref_guia_issqn'))
            NewCad.pref_rel_tomado = checkOnOff(request.form.get('pref_rel_tomado'))
            NewCad.pref_rel_prestado = checkOnOff(request.form.get('pref_rel_prestado'))
            NewCad.pref_nfe_tomado = checkOnOff(request.form.get('pref_nfe_tomado'))
            NewCad.pref_nfe_prestado = checkOnOff(request.form.get('pref_nfe_prestado'))
            NewCad.sefaz_nfe_saida = checkOnOff(request.form.get('sefaz_nfe_saida'))
            NewCad.sefaz_nfe_entrada = checkOnOff(request.form.get('sefaz_nfe_entrada'))
            NewCad.sefaz_cte_emitido = checkOnOff(request.form.get('sefaz_cte_emitido'))
            NewCad.sefaz_cte_tomado = checkOnOff(request.form.get('sefaz_cte_tomado'))
            NewCad.sefaz_nfce = checkOnOff(request.form.get('sefaz_nfce'))
            NewCad.active = checkOnOff(request.form.get('active'))
            NewCad.active_mensal = checkOnOff(request.form.get('active_mensal'))

            db.session.add(NewCad)
            db.session.commit()
            flash([f"Cadastro adicionado com sucesso!", "OK", "", "mensagem"],
                  [f"Sucesso", "success"],
                  )
        except Exception as e:
            print(e)
            db.session.rollback()
            if 'IE#Duplicated' in str(e):
                flash([f"Já existe um cadastro com essa IE.", "OK", "", "mensagem"],
                      [f"Cadastro Duplicado", "error"],
                      )
            else:
                flash([f"Erro ao salvar informações no banco de dados.", "OK", "", "mensagem"],
                      [f"Erro de BD", "error"],
                      )

    elif request.method == 'POST' and 'deletarCadastro' in request.form:
        try:
            delCad = PessoaFisica.query.filter_by(id=request.form.get('deletarCadastro'),
                                                  id_empresa=current_user.empresa.id).first()
            db.session.delete(delCad)
            db.session.commit()
            flash([f"Cadastro deletado com sucesso!", "OK", "", "mensagem"],
                  [f"Sucesso", "success"],
                  )
        except Exception as e:
            print(e)
            db.session.rollback()
            flash([f"Erro ao salvar informações no banco de dados.", "OK", "", "mensagem"],
                  [f"Erro de BD", "error"],
                  )

    FisicaRDA = (PessoaFisica.query
                 .filter_by(id_empresa=current_user.empresa.id)
                 .all())
    return render_template('sistemas/RPAS/parametrizacoes/cadastros/pessoafisica.html',
                           segment=segment,
                           FisicaRDA=FisicaRDA)


@blueprint.route('/fetchEditFisica', methods=['POST'])
@login_required
def fetchEditFisica():
    response = make_response()
    segment = get_segment(request)
    dados = request.get_json()
    edit = PessoaFisica.query.filter_by(id=dados[0], id_empresa=current_user.empresa.id).first()
    response.data = render_template('sistemas/RPAS/parametrizacoes/cadastros/modals/modal_rda_edit.html',
                                    segment=segment,
                                    cadEdit=edit)
    response.headers['style'] = 'notice1'
    response.headers['title'] = 'Alterando Pessoa Física!'
    response.headers['message'] = f'Pessoa fisica {edit.name} esta sendo alterada!'
    return response


@blueprint.route('/fetchDelFisica', methods=['POST'])
@login_required
def fetchDelFisica():
    response = make_response()
    segment = get_segment(request)
    dados = request.get_json()
    delet = PessoaFisica.query.filter_by(id=dados[0], id_empresa=current_user.empresa.id).first()
    response.data = render_template('sistemas/RPAS/parametrizacoes/cadastros/modals/modal_rda_del.html',
                                    segment=segment,
                                    cadDel=delet)
    response.headers['style'] = 'warning1'
    response.headers['title'] = 'Deletando Pessoa Física!'
    response.headers['message'] = f'Pessoa física {delet.name} esta sendo deletada!'
    return response


@blueprint.route('/param-cad-acessos', methods=['GET', 'POST'])
@login_required
def param_cad_acessos():
    segment = get_segment(request)
    Empresa = Empresas.query.filter_by(id=current_user.empresa.id).first()
    if request.method == 'GET':
        ''
    if request.method == 'POST' and 'altPasswordEmpresa' in request.form:
        if request.form.get('newPassEmp1') == request.form.get('newPassEmp2'):
            Empresa.chave_acesso = request.form.get('newPassEmp1')
            db.session.commit()
            flash([f"Alteração Realizada.", "OK", "", "mensagem"],
                  [f"Sucesso", "success"],
                  )
        else:
            flash([f"Alteração não realizada, verifique se as duas senhas são iguais.", "OK", "", "mensagem"],
                  [f"Atenção", "warning"],
                  )
    elif request.method == 'POST' and 'altPasswordContabilista' in request.form:
        if request.form.get('newPassContabilista1') == request.form.get('newPassContabilista2'):
            Empresa.senha_contabilista = request.form.get('newPassContabilista1')
            db.session.commit()
            flash([f"Alteração Realizada.", "OK", "", "mensagem"],
                  [f"Sucesso", "success"],
                  )
        else:
            flash([f"Alteração não realizada, verifique se as duas senhas são iguais.", "OK", "", "mensagem"],
                  [f"Atenção", "warning"],
                  )

    return render_template('sistemas/RPAS/parametrizacoes/cadastros/acessos.html',
                           segment=segment,
                           Empresa=Empresa)


@blueprint.route('/autom-rpas-prefeituras-<estado>-<id_cidade>', methods=['GET', 'POST'])
@login_required
def autom_rpas_prefeituras(estado, id_cidade):
    segment = get_segment(request)
    cidade = City.query.filter(City.id == id_cidade, City.uf == estado).first()
    paramTipoPessoa = ''
    SemParametros = False
    if request.method == 'GET':
        ''
    elif request.method == 'POST' and ('PessoaJuridica' in request.form or 'PessoaFisica' in request.form):
        if 'PessoaJuridica' in request.form:
            paramTipoPessoa = 'Juridica'
        if 'PessoaFisica' in request.form:
            paramTipoPessoa = 'Fisica'
    elif request.method == 'POST' and 'execPrefeituras' in request.form:
        competenciaMes = int(request.form.get('competencia').split('-')[0])
        competenciaAno = int(request.form.get('competencia').split('-')[1])
        codigo_unico = hashlib.sha256(os.urandom(16)).hexdigest()
        newThreadLogid = ThreadingCounter()
        newThreadLogid.thread_name = f"{codigo_unico}"
        newThreadLogid.orgao_exec = 'PREFEITURA'
        newThreadLogid.tipo_exec = 'AUTOMACAO'
        newThreadLogid.user_exec = current_user.username
        newThreadLogid.id_empresa = current_user.empresa.id
        newThreadLogid.data_exec = datetime.now()
        newThreadLogid.nome_arquivo = current_user.empresa.nome.split()[0].upper()

        threadDataLog = logData()
        threadDataLog.thread_name = f"{codigo_unico}"
        threadDataLog.log_title = 'Iniciando...'
        threadDataLog.log_desc = 'RPA iniciado.'
        threadDataLog.cnpj_cpf = 'BOT'
        threadDataLog.data = datetime.now()
        threadDataLog.tipo = 'BOT'
        threadDataLog.bg_tipo = 'primary-gradient'
        threadDataLog.status = 'SUCESSO'
        threadDataLog.bg_status = 'success-gradient'

        db.session.add(newThreadLogid)
        db.session.add(threadDataLog)
        db.session.commit()

        tipo_pessoa = request.form.get('tipo_pessoa')
        tipo = request.form.get('tipo')
        listaPessoas = list(request.form.get('selecao').split(','))
        if tipo == 'padrao':  # PADRAO
            # MainExecution_Fisica_Padrao/Juridica_Padrao em MT_1.py (prefeitura)
            # esperam 5 args (listaPessoas, listaParametros, EmpresaExec, Ano, Mes)
            # -- listaParametros nunca era montado/passado aqui, dava
            # TypeError: missing 1 required positional argument 'Mes' assim que a
            # thread rodava (bug pre-existente, achado ao verificar a correção do
            # portal novo de Primavera do Leste em 01/09/2026). "Padrao" = todos os
            # tipos de documento, então tudo True.
            listaParametrosPadrao = {
                'enc_taken': True,
                'enc_provided': True,
                'issqn': True,
                'taken': True,
                'provided': True,
                'nfe_taken': True,
                'nfe_provided': True,
            }
            newThreadLogid.parametros_json = montarParametrosReenvio(
                'prefeitura', tipo_pessoa, tipo, listaPessoas, listaParametrosPadrao,
                competenciaAno, competenciaMes, estado=estado, id_cidade=id_cidade)
            db.session.commit()
            if tipo_pessoa == 'Fisica':
                callExec = getattr(globals()[estado + '_' + id_cidade], 'MainExecution_Fisica_Padrao', None)
                if callExec is not None and callable(callExec):
                    t = threading.Thread(target=callExec,
                                         name=f"{codigo_unico}",
                                         args=(listaPessoas,
                                               listaParametrosPadrao,
                                               current_user.id_empresa,
                                               competenciaAno,
                                               competenciaMes))
                    t.start()

                    flash([f"Automação iniciada.", "OK", "", "mensagem"],
                          [f"Sucesso", "success"],
                          )

            elif tipo_pessoa == 'Juridica':
                callExec = getattr(globals()[estado + '_' + id_cidade], 'MainExecution_Juridica_Padrao',
                                   None)
                if callExec is not None and callable(callExec):
                    t = threading.Thread(target=callExec,
                                         name=f"{codigo_unico}",
                                         args=(listaPessoas,
                                               listaParametrosPadrao,
                                               current_user.id_empresa,
                                               competenciaAno,
                                               competenciaMes))
                    t.start()

                    flash([f"Automação iniciada.", "OK", "", "mensagem"],
                          [f"Sucesso", "success"],
                          )
            else:
                flash(
                    [f"Automação não iniciada, automação para a cidade não encontrada.", "OK", "", "mensagem"],
                    [f"Atenção", "error"],
                )

            return redirect(url_for('aditional_blueprint.fetchlog', logname=codigo_unico))
        elif tipo == 'expecifico':  # EXPECIFICO
            listaParametros = {
                'enc_taken': checkOnOff(request.form.get('enc_taken')),
                'enc_provided': checkOnOff(request.form.get('enc_provided')),
                'issqn': checkOnOff(request.form.get('issqn')),
                'taken': checkOnOff(request.form.get('taken')),
                'provided': checkOnOff(request.form.get('provided')),
                'nfe_taken': checkOnOff(request.form.get('nfe_taken')),
                'nfe_provided': checkOnOff(request.form.get('nfe_provided')),
            }
            newThreadLogid.parametros_json = montarParametrosReenvio(
                'prefeitura', tipo_pessoa, tipo, listaPessoas, listaParametros,
                competenciaAno, competenciaMes, estado=estado, id_cidade=id_cidade)
            db.session.commit()
            if tipo_pessoa == 'Fisica':
                callExec = getattr(globals()[estado + '_' + id_cidade], 'MainExecution_Fisica_Expecifico', None)
                if callExec is not None and callable(callExec):
                    t = threading.Thread(target=callExec,
                                         name=f"{codigo_unico}",
                                         args=(listaPessoas,
                                               listaParametros,
                                               current_user.id_empresa,
                                               competenciaAno,
                                               competenciaMes))
                    t.start()

                    flash([f"Automação iniciada.", "OK", "", "mensagem"],
                          [f"Sucesso", "success"],
                          )

            elif tipo_pessoa == 'Juridica':
                callExec = getattr(globals()[estado + '_' + id_cidade], 'MainExecution_Juridica_Expecifico',
                                   None)
                if callExec is not None and callable(callExec):
                    t = threading.Thread(target=callExec,
                                         name=f"{codigo_unico}",
                                         args=(listaPessoas,
                                               listaParametros,
                                               current_user.id_empresa,
                                               competenciaAno,
                                               competenciaMes))
                    t.start()

                    flash([f"Automação iniciada.", "OK", "", "mensagem"],
                          [f"Sucesso", "success"],
                          )
            else:
                flash(
                    [f"Automação não iniciada, automação para a cidade não encontrada.", "OK", "", "mensagem"],
                    [f"Atenção", "error"],
                )

            return redirect(url_for('aditional_blueprint.fetchlog', logname=codigo_unico))

    return render_template('sistemas/RPAS/automacoes/prefeituras.html',
                           segment=segment,
                           estado=estado,
                           cidade=cidade,
                           paramTipoPessoa=paramTipoPessoa,
                           SemParametro=SemParametros)


@blueprint.route('fetchlog-<logname>', methods=['GET', 'POST'])
@login_required
def fetchlog(logname):
    segment = get_segment(request)
    response = make_response()
    ThreadFind = ThreadingCounter.query.filter_by(thread_name=logname).first()
    if 'baixarArquivo' in request.form and request.method == 'POST':
        if ThreadFind:
            if ThreadFind.id_empresa == current_user.empresa.id:
                arquivo = f"{ThreadFind.thread_name}" + ".zip"
                nome_arquivo = F'{ThreadFind.nome_arquivo} - {ThreadFind.data_exec.strftime("%d-%m-%Y %H:%M:%S")}' + ".zip"
                caminho_arquivo = f'{get_root_path()}/OnixWeb/rpautomation/transactionFiles/' + arquivo
                response_download = make_response(
                    send_file(caminho_arquivo, download_name=nome_arquivo, as_attachment=True))
                response_download.headers['Cache-Control'] = 'no-cache, no-store, must-revalidate'
                return response_download
            else:
                return render_template('errors/page-404.html'), 404
        else:
            return render_template('errors/page-404.html'), 404
    else:
        if ThreadFind:
            if ThreadFind.id_empresa == current_user.empresa.id:
                if request.method == 'GET':
                    Logs = (logData.query
                            .filter_by(thread_name=logname)
                            .options(joinedload(logData.thread))
                            .all())
                    return render_template('sistemas/RPAS/automacoes/logViewer.html',
                                           segment=segment,
                                           Logs=Logs,
                                           Thread=ThreadFind)
                elif request.method == 'POST':
                    Logs = (logData.query
                            .filter_by(thread_name=logname)
                            .options(joinedload(logData.thread))
                            .all())
                    response.data = render_template('sistemas/RPAS/automacoes/logFetch.html',
                                                    segment=segment,
                                                    Logs=Logs,
                                                    Thread=ThreadFind)
                    return response
            else:
                return render_template('errors/page-404.html'), 404
        else:
            return render_template('errors/page-404.html'), 404


@blueprint.route('/historico-execucoes', methods=['GET'])
@login_required
def historico_execucoes():
    segment = get_segment(request)

    execucoes = (ThreadingCounter.query
                 .filter_by(id_empresa=current_user.empresa.id)
                 .order_by(ThreadingCounter.id.desc())
                 .limit(300)
                 .all())

    for execucao in execucoes:
        caminho_zip = os.path.join(
            get_root_path(), 'OnixWeb', 'rpautomation', 'transactionFiles',
            f"{execucao.thread_name}.zip",
        )
        execucao.tem_zip = os.path.exists(caminho_zip)

    # Quantos clientes deram ERRO em cada execução (botão "Falhas" no histórico).
    nomes = [e.thread_name for e in execucoes]
    erros = dict(db.session.query(logData.thread_name, func.count(func.distinct(logData.cnpj_cpf)))
                 .filter(logData.thread_name.in_(nomes), logData.status == 'ERRO', logData.cnpj_cpf != 'BOT')
                 .group_by(logData.thread_name).all()) if nomes else {}
    for execucao in execucoes:
        execucao.qtd_falhas = erros.get(execucao.thread_name, 0)

    return render_template('sistemas/RPAS/automacoes/historico.html',
                           segment=segment,
                           Execucoes=execucoes)


@blueprint.route('/reenviar-execucao-<int:exec_id>', methods=['POST'])
@login_required
def reenviar_execucao(exec_id):
    """Dispara de novo uma automação a partir dos parâmetros salvos em
    ThreadingCounter.parametros_json (ver montarParametrosReenvio acima).
    Cria uma execução NOVA (thread/id novos) em vez de tentar reanimar a
    antiga -- mais simples e mesmo padrão das automações normais; a antiga
    fica no histórico do jeito que travou, como registro. Pode ser clicado
    de novo quantas vezes precisar se cair de novo (ex: crash pontual do
    Chrome) -- cada clique é uma tentativa independente."""
    origem = ThreadingCounter.query.get(exec_id)
    if not origem or origem.id_empresa != current_user.empresa.id:
        return render_template('errors/page-404.html'), 404

    if not origem.parametros_json:
        flash(["Essa execução é anterior ao registro automático de parâmetros -- não dá pra reenviar sozinho, refaça pela tela.", "OK", "", "mensagem"],
              ["Atenção", "warning"])
        return redirect(url_for('aditional_blueprint.historico_execucoes'))

    params = json.loads(origem.parametros_json)
    rota = params.get('rota')
    estado = params.get('estado')
    id_cidade = params.get('id_cidade')
    tipo_pessoa = params.get('tipo_pessoa')
    tipo = params.get('tipo')
    listaPessoas = params.get('listaPessoas')
    listaParametros = params.get('listaParametros')
    competenciaAno = params.get('competenciaAno')
    competenciaMes = params.get('competenciaMes')

    codigo_unico = hashlib.sha256(os.urandom(16)).hexdigest()
    newThreadLogid = ThreadingCounter()
    newThreadLogid.thread_name = f"{codigo_unico}"
    newThreadLogid.orgao_exec = origem.orgao_exec
    newThreadLogid.tipo_exec = 'AUTOMACAO'
    newThreadLogid.user_exec = current_user.username
    newThreadLogid.id_empresa = current_user.empresa.id
    newThreadLogid.data_exec = datetime.now()
    newThreadLogid.nome_arquivo = current_user.empresa.nome.split()[0].upper()
    newThreadLogid.parametros_json = origem.parametros_json

    threadDataLog = logData()
    threadDataLog.thread_name = f"{codigo_unico}"
    threadDataLog.log_title = 'Iniciando... (reenvio)'
    threadDataLog.log_desc = f'RPA reenviado a partir da execução #{origem.id}.'
    threadDataLog.cnpj_cpf = 'BOT'
    threadDataLog.data = datetime.now()
    threadDataLog.tipo = 'BOT'
    threadDataLog.bg_tipo = 'primary-gradient'
    threadDataLog.status = 'SUCESSO'
    threadDataLog.bg_status = 'success-gradient'

    db.session.add(newThreadLogid)
    db.session.add(threadDataLog)
    db.session.commit()

    nome_funcao = f'MainExecution_{tipo_pessoa}_{"Padrao" if tipo == "padrao" else "Expecifico"}'
    modulo = None
    if rota == 'sefaz' and estado:
        modulo = globals().get(estado)
    elif rota == 'prefeitura' and estado and id_cidade:
        modulo = globals().get(f'{estado}_{id_cidade}')

    callExec = getattr(modulo, nome_funcao, None) if modulo is not None else None

    if callExec is not None and callable(callExec):
        if rota == 'sefaz' and tipo == 'padrao':
            # MainExecution_*_Padrao da SEFAZ nao recebe listaParametros
            # (ver rota /autom-rpas-sefaz-* acima, mesma assinatura).
            args = (listaPessoas, current_user.id_empresa, competenciaAno, competenciaMes)
        else:
            args = (listaPessoas, listaParametros, current_user.id_empresa, competenciaAno, competenciaMes)

        t = threading.Thread(target=callExec, name=f"{codigo_unico}", args=args)
        t.start()

        flash([f"Reenvio iniciado.", "OK", "", "mensagem"], [f"Sucesso", "success"])
    else:
        flash([f"Não consegui localizar a automação original ({rota}/{estado or ''}{('/' + id_cidade) if id_cidade else ''}) para reenviar.", "OK", "", "mensagem"],
              [f"Atenção", "error"])

    return redirect(url_for('aditional_blueprint.fetchlog', logname=codigo_unico))


def _pessoa_por_documento(cnpj_cpf, id_empresa):
    """CNPJ (14) -> PessoaJuridica, CPF (11) -> PessoaFisica; None se não achar."""
    modelo = PessoaFisica if len(cnpj_cpf) == 11 else PessoaJuridica
    return modelo.query.filter_by(id_empresa=id_empresa, cnpj_cpf=cnpj_cpf).first()


@blueprint.route('/falhas-execucao-<int:exec_id>', methods=['GET', 'POST'])
@login_required
def falhas_execucao(exec_id):
    """Clientes que deram ERRO numa execução, com o motivo, e reexecução só deles.

    Agrupamento/classificação em OnixWeb/rpa/falhas.py. Reexecução: só SEFAZ (MT),
    uma execução nova por tipo de pessoa, ligando só os documentos que falharam.
    "Login manual" marcado = a execução espera alguém logar no navegador."""
    from OnixWeb.rpa.falhas import agrupar_falhas, parametros_reexecucao

    origem = ThreadingCounter.query.get(exec_id)
    if not origem or origem.id_empresa != current_user.empresa.id:
        return render_template('errors/page-404.html'), 404

    logs = logData.query.filter_by(thread_name=origem.thread_name).order_by(logData.id).all()
    falhas, erros_gerais = agrupar_falhas(logs)
    for f in falhas:
        pessoa = _pessoa_por_documento(f.cnpj_cpf, current_user.empresa.id)
        f.id_pessoa = pessoa.id if pessoa else None
    pode_reexecutar = (origem.orgao_exec or '').upper() == 'SEFAZ'

    if request.method == 'POST' and pode_reexecutar:
        escolhidos = set(request.form.getlist('cliente'))
        competencia = request.form.get('competencia', '')  # formato do <input type=month>: AAAA-MM
        try:
            competenciaAno, competenciaMes = (int(x) for x in competencia.split('-'))
        except ValueError:
            flash(["Informe a competência.", "OK", "", "mensagem"], ["Atenção", "warning"])
            return redirect(url_for('aditional_blueprint.falhas_execucao', exec_id=exec_id))
        login_manual = checkOnOff(request.form.get('login_manual'))

        iniciadas = []
        for tipo_pessoa in ('Juridica', 'Fisica'):
            grupo = [f for f in falhas if f.tipo_pessoa == tipo_pessoa
                     and f.id_pessoa and f.cnpj_cpf in escolhidos]
            if not grupo:
                continue
            listaPessoas = [str(f.id_pessoa) for f in grupo]
            listaParametros = parametros_reexecucao({t for f in grupo for t in f.tipos})
            if not any(listaParametros.values()):
                continue
            callExec = getattr(MT, f'MainExecution_{tipo_pessoa}_Expecifico', None)
            if not callable(callExec):
                continue

            codigo_unico = hashlib.sha256(os.urandom(16)).hexdigest()
            nova = ThreadingCounter()
            nova.thread_name = codigo_unico
            nova.orgao_exec = 'SEFAZ'
            nova.tipo_exec = 'AUTOMACAO'
            nova.user_exec = current_user.username
            nova.id_empresa = current_user.empresa.id
            nova.data_exec = datetime.now()
            nova.nome_arquivo = current_user.empresa.nome.split()[0].upper()
            nova.parametros_json = montarParametrosReenvio(
                'sefaz', tipo_pessoa, 'expecifico', listaPessoas, listaParametros,
                competenciaAno, competenciaMes, estado='MT')
            log_ini = logData()
            log_ini.thread_name = codigo_unico
            log_ini.log_title = 'Iniciando... (falhas)'
            log_ini.log_desc = f'Reexecução das falhas da execução #{origem.id} ({len(listaPessoas)} clientes).'
            log_ini.cnpj_cpf = 'BOT'
            log_ini.data = datetime.now()
            log_ini.tipo = 'BOT'
            log_ini.bg_tipo = 'primary-gradient'
            log_ini.status = 'SUCESSO'
            log_ini.bg_status = 'success-gradient'
            db.session.add(nova)
            db.session.add(log_ini)
            db.session.commit()

            if login_manual:
                MT.LOGIN_MANUAL_THREADS.add(codigo_unico)
            threading.Thread(target=callExec, name=codigo_unico,
                             args=(listaPessoas, listaParametros, current_user.id_empresa,
                                   competenciaAno, competenciaMes)).start()
            iniciadas.append(f"{len(listaPessoas)} {'PJ' if tipo_pessoa == 'Juridica' else 'PF'}")

        if iniciadas:
            flash([f"Reexecução iniciada: {', '.join(iniciadas)}.", "OK", "", "mensagem"], ["Sucesso", "success"])
            return redirect(url_for('aditional_blueprint.historico_execucoes'))
        flash(["Nenhum cliente selecionado (ou sem cadastro no Onix).", "OK", "", "mensagem"], ["Atenção", "warning"])

    hoje = datetime.now()
    mes_anterior = f"{hoje.year if hoje.month > 1 else hoje.year - 1}-{(hoje.month - 2) % 12 + 1:02d}"
    competencia_padrao = mes_anterior
    if origem.parametros_json:
        p = json.loads(origem.parametros_json)
        if p.get('competenciaAno') and p.get('competenciaMes'):
            competencia_padrao = f"{int(p['competenciaAno'])}-{int(p['competenciaMes']):02d}"

    return render_template('sistemas/RPAS/automacoes/falhas.html',
                           segment=get_segment(request),
                           Execucao=origem,
                           Falhas=falhas,
                           ErrosGerais=erros_gerais,
                           PodeReexecutar=pode_reexecutar,
                           CompetenciaPadrao=competencia_padrao)


@blueprint.route('/autom-rpas-sefaz-<estado>', methods=['GET', 'POST'])
@login_required
def autom_rpas_sefaz(estado):
    segment = get_segment(request)
    estadoView = UF.query.filter_by(uf=estado, active_sefaz=True).first()
    paramTipoPessoa = ''
    if request.method == 'GET':
        ''
    elif request.method == 'POST' and ('PessoaJuridica' in request.form or 'PessoaFisica' in request.form):
        if 'PessoaJuridica' in request.form:
            paramTipoPessoa = 'Juridica'
        if 'PessoaFisica' in request.form:
            paramTipoPessoa = 'Fisica'
    elif request.method == 'POST' and 'execSefaz' in request.form:
        competenciaMes = int(request.form.get('competencia').split('-')[0])
        competenciaAno = int(request.form.get('competencia').split('-')[1])
        codigo_unico = hashlib.sha256(os.urandom(16)).hexdigest()
        newThreadLogid = ThreadingCounter()
        newThreadLogid.thread_name = f"{codigo_unico}"
        newThreadLogid.orgao_exec = 'SEFAZ'
        newThreadLogid.tipo_exec = 'AUTOMACAO'
        newThreadLogid.user_exec = current_user.username
        newThreadLogid.id_empresa = current_user.empresa.id
        newThreadLogid.data_exec = datetime.now()
        newThreadLogid.nome_arquivo = current_user.empresa.nome.split()[0].upper()

        threadDataLog = logData()
        threadDataLog.id_thread = f"{codigo_unico}"
        threadDataLog.log_title = 'Iniciando...'
        threadDataLog.log_desc = 'RPA iniciado.'
        threadDataLog.cnpj_cpf = 'BOT'
        threadDataLog.data = datetime.now()
        threadDataLog.tipo = 'BOT'
        threadDataLog.bg_tipo = 'primary-gradient'
        threadDataLog.status = 'SUCESSO'
        threadDataLog.bg_status = 'success-gradient'

        db.session.add(newThreadLogid)
        db.session.add(threadDataLog)
        db.session.commit()

        tipo_pessoa = request.form.get('tipo_pessoa')
        tipo = request.form.get('tipo')
        listaPessoas = list(request.form.get('selecao').split(','))
        # "Login manual" marcado na tela: a execução espera a pessoa logar no navegador
        # (ver LOGIN_MANUAL_THREADS em rpautomation/sefaz/MT.py).
        if checkOnOff(request.form.get('login_manual')):
            modulo_estado = globals().get(estado)
            if modulo_estado is not None and hasattr(modulo_estado, 'LOGIN_MANUAL_THREADS'):
                modulo_estado.LOGIN_MANUAL_THREADS.add(f"{codigo_unico}")
        if tipo == 'padrao':  # PADRAO
            newThreadLogid.parametros_json = montarParametrosReenvio(
                'sefaz', tipo_pessoa, tipo, listaPessoas, None,
                competenciaAno, competenciaMes, estado=estado)
            db.session.commit()
            if tipo_pessoa == 'Fisica':
                callExec = getattr(globals()[estado], 'MainExecution_Fisica_Padrao', None)
                if callExec is not None and callable(callExec):
                    t = threading.Thread(target=callExec,
                                         name=f"{codigo_unico}",
                                         args=(listaPessoas,
                                               current_user.id_empresa,
                                               competenciaAno,
                                               competenciaMes))
                    t.start()

                    flash([f"Automação iniciada.", "OK", "", "mensagem"],
                          [f"Sucesso", "success"],
                          )

            elif tipo_pessoa == 'Juridica':
                callExec = getattr(globals()[estado], 'MainExecution_Juridica_Padrao',
                                   None)
                if callExec is not None and callable(callExec):
                    t = threading.Thread(target=callExec,
                                         name=f"{codigo_unico}",
                                         args=(listaPessoas,
                                               current_user.id_empresa,
                                               competenciaAno,
                                               competenciaMes))
                    t.start()

                    flash([f"Automação iniciada.", "OK", "", "mensagem"],
                          [f"Sucesso", "success"],
                          )
            else:
                flash(
                    [f"Automação não iniciada, automação para o estado não encontrada.", "OK", "", "mensagem"],
                    [f"Atenção", "error"],
                )
            return redirect(url_for('aditional_blueprint.fetchlog', logname=codigo_unico))
        elif tipo == 'expecifico':  # EXPECIFICO
            listaParametros = {
                'nfe_saida': checkOnOff(request.form.get('nfe_saida')),
                'nfe_entrada': checkOnOff(request.form.get('nfe_entrada')),
                'cte_emissor': checkOnOff(request.form.get('cte_emissor')),
                'cte_tomador': checkOnOff(request.form.get('cte_tomador')),
                'nfce_emitida': checkOnOff(request.form.get('nfce_emitida')),
            }
            newThreadLogid.parametros_json = montarParametrosReenvio(
                'sefaz', tipo_pessoa, tipo, listaPessoas, listaParametros,
                competenciaAno, competenciaMes, estado=estado)
            db.session.commit()
            if tipo_pessoa == 'Fisica':
                callExec = getattr(globals()[estado], 'MainExecution_Fisica_Expecifico', None)
                if callExec is not None and callable(callExec):
                    t = threading.Thread(target=callExec,
                                         name=f"{codigo_unico}",
                                         args=(listaPessoas,
                                               listaParametros,
                                               current_user.id_empresa,
                                               competenciaAno,
                                               competenciaMes))
                    t.start()

                    flash([f"Automação iniciada.", "OK", "", "mensagem"],
                          [f"Sucesso", "success"],
                          )

            elif tipo_pessoa == 'Juridica':
                callExec = getattr(globals()[estado], 'MainExecution_Juridica_Expecifico',
                                   None)
                if callExec is not None and callable(callExec):
                    t = threading.Thread(target=callExec,
                                         name=f"{codigo_unico}",
                                         args=(listaPessoas,
                                               listaParametros,
                                               current_user.id_empresa,
                                               competenciaAno,
                                               competenciaMes))
                    t.start()

                    flash([f"Automação iniciada.", "OK", "", "mensagem"],
                          [f"Sucesso", "success"],
                          )
            else:
                flash(
                    [f"Automação não iniciada, automação para o estado não encontrada.", "OK", "", "mensagem"],
                    [f"Atenção", "error"],
                )
            return redirect(url_for('aditional_blueprint.fetchlog', logname=codigo_unico))

    return render_template('sistemas/RPAS/automacoes/sefaz.html',
                           segment=segment,
                           estado=estadoView,
                           paramTipoPessoa=paramTipoPessoa)


@blueprint.route('/param-cad-agendamentos', methods=['GET', 'POST'])
@login_required
def param_cad_agendamentos():
    segment = get_segment(request)
    if request.method == 'GET':
        ''
    if request.method == 'POST' and 'addAgendamento' in request.form:
        data_agenda = request.form.get('data_agenda')
        data_normalized = datetime.strptime(data_agenda, '%Y-%m-%dT%H:%M:%S')
        data_to_datetime = data_normalized.strftime('%Y-%m-%d %H:%M:%S')
        data_to_datetime = datetime.strptime(data_to_datetime, '%Y-%m-%d %H:%M:%S')
        if data_to_datetime:
            Data_Cadastro = datetime.now()
            Agendamento = AgendamentosRPA()
            Agendamento.id_empresa = current_user.empresa.id
            Agendamento.user_agendamento = current_user.username
            Agendamento.data_cadastro = Data_Cadastro
            Agendamento.tipo_agendamento = request.form.get('tipo_agendamento')
            Agendamento.cd_ufcidade_agendamento = request.form.get('cd_ufcidade_agendamento')
            Agendamento.data_primeiro_agendamento = data_to_datetime
            Agendamento.processos_inclusos = str(request.form.getlist('processos_inclusos')).replace("'", '"')
            Agendamento.tipo_pessoa_agendamento = request.form.get('tipo_pessoa_agendamento')
            Agendamento.in_repeat = checkOnOff(request.form.get('in_repeat'))
            Agendamento.in_comp_atual = checkOnOff(request.form.get('in_comp_atual'))
            Agendamento.status = 'Aguardando Execução'
            Agendamento.active = 1
            Agendamento.path_receiver = request.form.get('path_receiver')

            db.session.add(Agendamento)
            db.session.commit()

            AgendamentoRecemCadastrado = AgendamentosRPA.query.filter_by(data_cadastro=Data_Cadastro,
                                                                         user_agendamento=current_user.username).first()
            agendamentoAddSchenduler(AgendamentoRecemCadastrado.id)

            flash(
                [f"Agendamento cadastrado com sucesso.", "OK", "", "mensagem"],
                [f"Sucesso", "success"],
            )
        else:
            flash(
                [f"O dia e hora informado não pode ser igual a dia e hora atual, agendamento não foi cadastrado.", "OK",
                 "", "mensagem"],
                [f"Atenção", "warning"],
            )
    elif request.method == 'POST' and 'delAgendamento' in request.form:
        Agendamento = AgendamentosRPA.query.filter_by(id=request.form.get('delAgendamento'),
                                                      id_empresa=current_user.empresa.id).first()
        try:
            scheduler.remove_job(f"{Agendamento.id}")
        except Exception:
            'Job removido anteriormente, ignora.'
        db.session.delete(Agendamento)
        db.session.commit()

        flash(
            [f"Agendamento removido com sucesso.", "OK", "", "mensagem"],
            [f"Sucesso", "success"],
        )
    elif request.method == 'POST' and 'altAgeHorario' in request.form:
        Agendamento = AgendamentosRPA.query.filter_by(id=request.form.get('ageid'),
                                                      id_empresa=current_user.empresa.id).first()
        Agendamento.data_primeiro_agendamento = Agendamento.data_primeiro_agendamento.replace(
            hour=int(request.form.get('novohorario')[0:2]), minute=int(request.form.get('novohorario')[3:5]))
        try:
            scheduler.remove_job(f"{Agendamento.id}")
        except Exception:
            'Job removido anteriormente, ignora.'
        db.session.commit()
        try:
            agendamentoAddSchenduler(Agendamento.id)
            flash(
                [f"Horário de Agendamento alterado com sucesso.", "OK", "", "mensagem"],
                [f"Sucesso", "success"],
            )
        except Exception as e:
            print(e)
            flash(
                [f"Horário de Agendamento não alterado.", "OK", "", "mensagem"],
                [f"Atenção", "warning"],
            )



    agendamentosEmpresa = AgendamentosRPA.query.filter_by(id_empresa=current_user.empresa.id).all()
    return render_template('sistemas/RPAS/parametrizacoes/cadastros/agendamentos.html',
                           segment=segment,
                           Agendamentos=agendamentosEmpresa)


@blueprint.route('/scheduled_jobs', methods=['GET', 'POST'])
@login_required
def param_scheduled_jobs():
    SchedulerJobs = scheduler.get_jobs()
    segment = get_segment(request)
    if request.method == 'GET':
        return render_template('admin/scheduled_jobs.html',
                               segment=segment,
                               SchedulerJobs=SchedulerJobs)


@blueprint.route('/fetchEditAgeHo', methods=['POST'])
@login_required
def fetchEditAgeHo():
    response = make_response()
    segment = get_segment(request)
    dados = request.get_json()
    edit = AgendamentosRPA.query.filter_by(id=dados[0], id_empresa=current_user.empresa.id).first()
    response.data = render_template(
        'sistemas/RPAS/parametrizacoes/cadastros/modals/modal_agendamento_alterarhorario.html',
        segment=segment,
        editAgeHour=edit)
    response.headers['style'] = 'notice1'
    response.headers['title'] = 'Alterando Horário!'
    response.headers['message'] = f'O agendamento {edit.id} esta sendo alterado!'
    return response


@blueprint.route('/api/empresas', methods=['GET'])
def api_empresas():
    try:
        from flask_login import current_user

        # Filtra: ativo (active=1) E com pelo menos um processo SEFAZ habilitado
        sefaz_filter = or_(
            PessoaJuridica.sefaz_nfe_saida   == True,
            PessoaJuridica.sefaz_nfe_entrada  == True,
            PessoaJuridica.sefaz_cte_emitido  == True,
            PessoaJuridica.sefaz_cte_tomado   == True,
            PessoaJuridica.sefaz_nfce         == True,
        )
        query_pj = PessoaJuridica.query.filter(
            PessoaJuridica.active == True,
            sefaz_filter
        )
        if current_user and current_user.is_authenticated:
            query_pj = query_pj.filter_by(id_empresa=current_user.empresa.id)
        empresas_pj = query_pj.all()

        sefaz_filter_pf = or_(
            PessoaFisica.sefaz_nfe_saida   == True,
            PessoaFisica.sefaz_nfe_entrada  == True,
            PessoaFisica.sefaz_cte_emitido  == True,
            PessoaFisica.sefaz_cte_tomado   == True,
            PessoaFisica.sefaz_nfce         == True,
        )
        query_pf = PessoaFisica.query.filter(
            PessoaFisica.active == True,
            sefaz_filter_pf
        )
        if current_user and current_user.is_authenticated:
            query_pf = query_pf.filter_by(id_empresa=current_user.empresa.id)
        empresas_pf = query_pf.all()
        
        lista = []
        for emp in empresas_pj:
            lista.append({
                "id": emp.id,
                "cnpj": emp.cnpj_cpf,
                "name": emp.name,
                "ie": emp.ie,
                "tipo": "PJ",
                "sefaz_nfe_saida": emp.sefaz_nfe_saida,
                "sefaz_nfe_entrada": emp.sefaz_nfe_entrada,
                "sefaz_cte_emitido": emp.sefaz_cte_emitido,
                "sefaz_cte_tomado": emp.sefaz_cte_tomado,
                "sefaz_nfce": emp.sefaz_nfce
            })
            
        for emp in empresas_pf:
            lista.append({
                "id": emp.id,
                "cnpj": emp.cnpj_cpf,
                "name": emp.name,
                "ie": emp.ie,
                "tipo": "PF",
                "sefaz_nfe_saida": emp.sefaz_nfe_saida,
                "sefaz_nfe_entrada": emp.sefaz_nfe_entrada,
                "sefaz_cte_emitido": emp.sefaz_cte_emitido,
                "sefaz_cte_tomado": emp.sefaz_cte_tomado,
                "sefaz_nfce": emp.sefaz_nfce
            })
            
        return jsonify({"success": True, "empresas": lista})
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500


@blueprint.route('/api/salvar-comprovante', methods=['POST'])
@csrf.exempt
def api_salvar_comprovante():
    try:
        dados = request.get_json()
        cnpj = dados.get('cnpj')
        process = dados.get('process')
        month = dados.get('month')
        year = dados.get('year')
        filename = dados.get('filename')
        base64_data = dados.get('base64Data')
        run_id = dados.get('runId', 'ExtensionRun')
        tipo = dados.get('tipo')

        if ',' in base64_data:
            base64_data = base64_data.split(',')[1]

        import base64
        file_bytes = base64.b64decode(base64_data)

        # Get company name and folder type
        tipo_pasta = "FISCAL PJ"
        empresa = PessoaJuridica.query.filter_by(cnpj_cpf=cnpj).first()
        if empresa:
            nome_empresa = empresa.name
            tipo_pasta = "FISCAL PJ"
        else:
            empresa_pf = PessoaFisica.query.filter_by(cnpj_cpf=cnpj).first()
            if empresa_pf:
                nome_empresa = empresa_pf.name
                tipo_pasta = "RURAL"
            else:
                nome_empresa = cnpj
                if tipo == 'PF' or len(cnpj) == 11:
                    tipo_pasta = "RURAL"
                else:
                    tipo_pasta = "FISCAL PJ"

        # Target directory structure
        month_str = str(month).zfill(2)
        pasta_destino = os.path.join(get_root_path(), 'OnixWeb', 'rpautomation', 'transactionFiles', run_id, nome_empresa, tipo_pasta, str(year), month_str, "Relatórios")
        os.makedirs(pasta_destino, exist_ok=True)

        target_path = os.path.join(pasta_destino, filename)
        with open(target_path, 'wb') as f:
            f.write(file_bytes)

        return jsonify({"success": True, "message": f"Comprovante salvo com sucesso em {target_path}"})
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500


@blueprint.route('/api/registrar-download', methods=['POST'])
@csrf.exempt
def api_registrar_download():
    try:
        dados = request.get_json()
        cnpj = dados.get('cnpj')
        process = dados.get('process')
        month = dados.get('month')
        year = dados.get('year')
        filename = dados.get('filename') # relative path (e.g. "OnixDownloads/...")
        run_id = dados.get('runId', 'ExtensionRun')
        tipo = dados.get('tipo')

        import os
        downloads_dir = os.path.join(os.path.expanduser('~'), 'Downloads')
        source_path = os.path.join(downloads_dir, filename.replace('/', os.sep))

        # Get company name and folder type
        tipo_pasta = "FISCAL PJ"
        empresa = PessoaJuridica.query.filter_by(cnpj_cpf=cnpj).first()
        if empresa:
            nome_empresa = empresa.name
            tipo_pasta = "FISCAL PJ"
        else:
            empresa_pf = PessoaFisica.query.filter_by(cnpj_cpf=cnpj).first()
            if empresa_pf:
                nome_empresa = empresa_pf.name
                tipo_pasta = "RURAL"
            else:
                nome_empresa = cnpj
                if tipo == 'PF' or len(cnpj) == 11:
                    tipo_pasta = "RURAL"
                else:
                    tipo_pasta = "FISCAL PJ"

        # Target directory matching original MT.py structure
        month_str = str(month).zfill(2)
        pasta_destino = os.path.join(get_root_path(), 'OnixWeb', 'rpautomation', 'transactionFiles', run_id, nome_empresa, tipo_pasta, str(year), month_str, "Relatórios")
        os.makedirs(pasta_destino, exist_ok=True)

        # Map target filename based on process to match original MT.py outputs perfectly!
        ext = os.path.splitext(source_path)[1] # e.g. .xlsx or .xls or .zip
        target_name = "Relatorio" + ext
        if process == 'nfe_saida':
            target_name = "Sefaz-Saidas" + ext
        elif process == 'nfe_entrada':
            target_name = "Sefaz-Entradas" + ext
        elif process == 'cte_emissor':
            target_name = "CT-e Emissor" + ext
        elif process == 'cte_tomador':
            target_name = "CT-e Tomador" + ext
        elif process == 'nfce':
            target_name = "NFCe Emitidas" + ext

        target_path = os.path.join(pasta_destino, target_name)

        # Wait and move file
        import shutil
        import time
        moved = False
        for _ in range(30): # Wait up to 30 seconds for chrome download to finish
            if os.path.exists(source_path) and os.path.getsize(source_path) > 0:
                try:
                    # Clean target path if it already exists
                    if os.path.exists(target_path):
                        os.remove(target_path)
                    shutil.move(source_path, target_path)
                    moved = True
                    break
                except Exception as move_err:
                    print("Move error, retrying...", move_err)
            time.sleep(1)

        if moved:
            # ── Tratamento especial do ZIP NFCe (replica MT.py exec_NFCE) ────────────
            if process == 'nfce' and ext.lower() == '.zip':
                try:
                    import zipfile
                    import glob as glob_mod

                    # Passo 1: remover planilhas antigas antes de extrair (MT.py faz isso)
                    for old_f in (glob_mod.glob(os.path.join(pasta_destino, '*.xls')) +
                                  glob_mod.glob(os.path.join(pasta_destino, '*.xlsx'))):
                        bn = os.path.basename(old_f)
                        if 'Planilha' in bn or 'NFCe Emitidas' in bn:
                            try:
                                os.remove(old_f)
                            except Exception:
                                pass

                    # Passo 2: extrair ZIP para pasta de destino
                    with zipfile.ZipFile(target_path, 'r') as zip_ref:
                        zip_ref.extractall(pasta_destino)

                    # Passo 3: deletar o ZIP (já extraído — MT.py não mantém o zip)
                    if os.path.exists(target_path):
                        os.remove(target_path)

                    # Passo 4: encontrar a planilha extraída e renomear para "NFCe Emitidas.xls"
                    # Busca recursiva para cobrir ZIPs com subpastas internas
                    # Padrão MT.py: NomeParcialPlanilha = 'Planilha'
                    extracted_renamed = False
                    candidatos = (
                        glob_mod.glob(os.path.join(pasta_destino, '**', '*.xls'),  recursive=True) +
                        glob_mod.glob(os.path.join(pasta_destino, '**', '*.xlsx'), recursive=True)
                    )
                    for arq_p in candidatos:
                        bn = os.path.basename(arq_p)
                        if 'Planilha' in bn or 'ConsultaNFCe' in bn or 'NFCeEmitida' in bn:
                            novo_nome = os.path.join(pasta_destino, 'NFCe Emitidas.xls')
                            if os.path.exists(novo_nome):
                                os.remove(novo_nome)
                            shutil.move(arq_p, novo_nome)
                            extracted_renamed = True
                            break

                    if extracted_renamed:
                        return jsonify({
                            "success": True,
                            "message": f"NFCe ZIP extraído e planilha salva como 'NFCe Emitidas.xls' em {pasta_destino}"
                        })
                    else:
                        # ZIP extraído mas planilha não encontrada pelo padrão esperado
                        # Registrar quais arquivos foram extraídos para diagnóstico
                        restantes = [os.path.basename(f) for f in
                                     glob_mod.glob(os.path.join(pasta_destino, '**', '*.*'), recursive=True)]
                        print(f"[NFCe] ZIP extraído mas planilha não localizada. Arquivos em pasta: {restantes}")
                        return jsonify({
                            "success": True,
                            "message": f"ZIP extraído mas planilha não renomeada. Arquivos presentes: {restantes}"
                        })

                except Exception as zip_err:
                    print(f"[NFCe] Erro ao processar ZIP: {zip_err}")
                    # Manter o ZIP em caso de erro para diagnóstico manual
                    return jsonify({"success": False, "error": f"Erro ao extrair ZIP NFCe: {str(zip_err)}"}), 500

            return jsonify({"success": True, "message": f"Arquivo sincronizado com sucesso em {target_path}"})
        else:
            return jsonify({"success": False, "error": f"Arquivo não encontrado em {source_path}"}), 404
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500


@blueprint.route('/api/iniciar-rpa', methods=['POST'])
@csrf.exempt
def api_iniciar_rpa():
    try:
        dados = request.get_json()
        run_id = dados.get('runId')
        
        # Add or reset in ThreadingCounter
        counter = ThreadingCounter.query.filter_by(thread_name=run_id).first()
        if not counter:
            counter = ThreadingCounter()
            counter.thread_name = run_id
            counter.percentil = 5
            db.session.add(counter)
        else:
            counter.percentil = 5
        db.session.commit()

        # Add initial log entry matching Selenium script logs
        data = logData()
        data.thread_name = run_id
        data.log_title = "RPA INICIADO"
        data.log_desc = "Automação iniciada via Extensão Chrome Manifest V3 (Bypass WAF)."
        data.cnpj_cpf = "BOT"
        data.data = datetime.now()
        data.tipo = "BOT"
        data.bg_tipo = "primary-gradient"
        data.status = "SUCESSO"
        data.bg_status = "success-gradient"
        db.session.add(data)
        db.session.commit()

        return jsonify({"success": True, "message": "Fila iniciada e registrada no banco de dados."})
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500


@blueprint.route('/api/log-rpa', methods=['POST'])
@csrf.exempt
def api_log_rpa():
    try:
        dados = request.get_json()
        run_id = dados.get('runId')
        log_title = dados.get('log_title')
        log_desc = dados.get('log_desc')
        cnpj_cpf = dados.get('cnpj_cpf', 'BOT')
        tipo = dados.get('tipo', 'BOT')
        bg_tipo = dados.get('bg_tipo', 'primary-gradient')
        status = dados.get('status', 'SUCESSO')
        bg_status = dados.get('bg_status', 'success-gradient')

        data = logData()
        data.thread_name = run_id
        data.log_title = log_title
        data.log_desc = log_desc
        data.cnpj_cpf = cnpj_cpf
        data.data = datetime.now()
        data.tipo = tipo
        data.bg_tipo = bg_tipo
        data.status = status
        data.bg_status = bg_status
        db.session.add(data)
        db.session.commit()

        return jsonify({"success": True})
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500


@blueprint.route('/api/update-progress', methods=['POST'])
@csrf.exempt
def api_update_progress():
    try:
        dados = request.get_json()
        run_id = dados.get('runId')
        percentil = dados.get('percentil')

        counter = ThreadingCounter.query.filter_by(thread_name=run_id).first()
        if counter:
            counter.percentil = int(percentil)
            db.session.commit()
        return jsonify({"success": True})
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500


@blueprint.route('/api/finalizar-rpa', methods=['POST'])
@csrf.exempt
def api_finalizar_rpa():
    try:
        dados = request.get_json()
        run_id = dados.get('runId')

        # Zip transactionFiles/{run_id} folder to transactionFiles/{run_id}.zip
        caminho_pasta = os.path.join(get_root_path(), 'OnixWeb', 'rpautomation', 'transactionFiles', run_id)
        
        # Check if directory exists
        if os.path.exists(caminho_pasta):
            import shutil
            # Make zip file C:\Onix\Onix\OnixWeb\rpautomation\transactionFiles\{run_id}.zip
            shutil.make_archive(caminho_pasta, 'zip', caminho_pasta)
            
            # Clean up unzipped folder
            shutil.rmtree(caminho_pasta, ignore_errors=True)

        # Update ThreadingCounter to 100
        counter = ThreadingCounter.query.filter_by(thread_name=run_id).first()
        if counter:
            counter.percentil = 100
            db.session.commit()

        # Add final log entry
        data = logData()
        data.thread_name = run_id
        data.log_title = "RPA FINALIZADO"
        data.log_desc = "Fila e processos concluídos. Arquivo ZIP de relatórios gerado e disponível!"
        data.cnpj_cpf = "BOT"
        data.data = datetime.now()
        data.tipo = "BOT"
        data.bg_tipo = "primary-gradient"
        data.status = "SUCESSO"
        data.bg_status = "success-gradient"
        db.session.add(data)
        db.session.commit()

        return jsonify({"success": True, "message": f"Fila concluída e ZIP gerado para a execução {run_id}."})
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500


@blueprint.route('/api/configurar-servidor', methods=['POST'])
@csrf.exempt
def api_configurar_servidor():
    try:
        from flask import current_app
        from sqlalchemy import create_engine
        
        dados = request.get_json()
        db_path = dados.get('dbPath')
        custom_root = dados.get('rootPath')
        
        global CUSTOM_DB_PATH, CUSTOM_ROOT_PATH
        
        response_messages = []
        
        if db_path:
            db_path = db_path.strip()
            abs_db_path = os.path.abspath(db_path)
            new_uri = 'sqlite:///' + abs_db_path
            
            # Atualizar URI da base de dados do Flask
            current_app.config['SQLALCHEMY_DATABASE_URI'] = new_uri
            
            # Desconectar conexões antigas do banco
            db.engine.dispose()
            
            # Recriar engine e vincular à sessão
            db.engine = create_engine(new_uri)
            db.session.remove()
            db.session.configure(bind=db.engine)
            
            # Garantir existência de tabelas caso seja nova base
            db.create_all()
            
            CUSTOM_DB_PATH = abs_db_path
            response_messages.append(f"Banco alterado para: {abs_db_path}")
            
        if custom_root:
            custom_root = custom_root.strip()
            abs_root = os.path.abspath(custom_root)
            os.makedirs(abs_root, exist_ok=True)
            CUSTOM_ROOT_PATH = abs_root
            response_messages.append(f"Pasta alterada para: {abs_root}")
            
        db_current = CUSTOM_DB_PATH if CUSTOM_DB_PATH else current_app.config['SQLALCHEMY_DATABASE_URI'].replace('sqlite:///', '')
        root_current = CUSTOM_ROOT_PATH if CUSTOM_ROOT_PATH else os.path.abspath('')
        
        return jsonify({
            "success": True, 
            "message": " | ".join(response_messages) if response_messages else "Configurações sincronizadas.",
            "dbPath": os.path.abspath(db_current),
            "rootPath": os.path.abspath(root_current)
        })
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500


@blueprint.route('/api/configurar-servidor', methods=['GET'])
def api_obter_configuracao():
    try:
        from flask import current_app
        global CUSTOM_DB_PATH, CUSTOM_ROOT_PATH
        
        db_current = CUSTOM_DB_PATH if CUSTOM_DB_PATH else current_app.config['SQLALCHEMY_DATABASE_URI'].replace('sqlite:///', '')
        root_current = CUSTOM_ROOT_PATH if CUSTOM_ROOT_PATH else os.path.abspath('')
        
        return jsonify({
            "success": True,
            "dbPath": os.path.abspath(db_current),
            "rootPath": os.path.abspath(root_current)
        })
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500


# ---------------------------------------------------------------- Leitor de XML (Reforma Tributária: CBS / CST / cClassTrib)
# Lê os XML que serão importados (NF-e, NFC-e, CT-e, NFS-e; .xml ou .zip), separa por empresa e mostra CBS destacada,
# CST e cClassTrib de exceção. A lógica está em OnixWeb/addons/xml_reforma.py (funções puras, testadas em tests/test_xml_reforma.py).
# O resultado fica só na memória do servidor (por usuário, 1 hora) para a exportação em Excel; nada vai para o banco.
import io as _io
import secrets as _secrets
import time as _time
from decimal import Decimal as _Decimal

try:
    from OnixWeb.addons import xml_reforma as _xr
    _XR_ERRO = ""
except Exception as _e_xr:   # lxml/openpyxl ausentes não podem impedir o Onix inteiro de subir
    _xr = None
    _XR_ERRO = str(_e_xr)

_XML_REFORMA_RESULTADOS = {}
_XML_REFORMA_LOCK = threading.Lock()
_XML_REFORMA_MAX_GUARDADOS = 20
_XML_REFORMA_TTL_S = 3600
_XML_REFORMA_MAX_TOTAL_BYTES = 300 * 1024 * 1024
_XML_REFORMA_MAX_ARQUIVOS = 20000


@blueprint.record_once
def _xml_reforma_config(state):
    # Enviar uma pasta inteira manda um "campo" por arquivo; o padrão do Werkzeug (MAX_FORM_PARTS=1000) derrubaria pastas grandes
    # com 413 antes de a view rodar (o CSRFProtect lê o formulário primeiro). Só sobe o limite, nunca reduz um valor já configurado.
    atual = state.app.config.get("MAX_FORM_PARTS")
    if atual is None or atual < _XML_REFORMA_MAX_ARQUIVOS:
        state.app.config["MAX_FORM_PARTS"] = _XML_REFORMA_MAX_ARQUIVOS


def _xml_reforma_guardar(uid, resultado):
    agora = _time.time()
    with _XML_REFORMA_LOCK:
        for k in [k for k, v in _XML_REFORMA_RESULTADOS.items() if agora - v["ts"] > _XML_REFORMA_TTL_S]:
            _XML_REFORMA_RESULTADOS.pop(k, None)
        while len(_XML_REFORMA_RESULTADOS) >= _XML_REFORMA_MAX_GUARDADOS:
            _XML_REFORMA_RESULTADOS.pop(min(_XML_REFORMA_RESULTADOS, key=lambda k: _XML_REFORMA_RESULTADOS[k]["ts"]), None)
        token = _secrets.token_urlsafe(16)
        _XML_REFORMA_RESULTADOS[token] = {"uid": uid, "ts": agora, "resultado": resultado}
    return token


def _fmt_brl(valor):
    try:
        texto = f"{_Decimal(valor):,.2f}"
    except Exception:
        return "0,00"
    return texto.replace(",", "X").replace(".", ",").replace("X", ".")


@blueprint.route('/xml-reforma', methods=['GET', 'POST'])
@login_required
def xml_reforma_view():
    if _xr is None:
        return f"Leitor de XML indisponível neste servidor: {_XR_ERRO}. Instale lxml e openpyxl no ambiente do Onix.", 503
    segment = get_segment(request)
    resultado, token, aviso = None, None, None
    form = {"agrupar_por": "emitente", "padrao": "000/000001"}
    if request.method == 'POST':
        form["agrupar_por"] = "participante" if request.form.get("agrupar_por") == "participante" else "emitente"
        form["padrao"] = (request.form.get("padrao") or "000/000001").strip()
        arquivos, total = [], 0
        for f in request.files.getlist("arquivos"):
            nome = "/".join(p for p in (f.filename or "").replace("\\", "/").split("/") if p not in ("", ".", ".."))[-200:]
            if not nome:
                continue
            conteudo = f.read()
            total += len(conteudo)
            if total > _XML_REFORMA_MAX_TOTAL_BYTES:
                aviso = "Os arquivos passam de 300 MB no total. Envie em partes (ou em .zip menores)."
                arquivos = []
                break
            arquivos.append((nome, conteudo))
        if not arquivos and not aviso:
            aviso = "Selecione ao menos um arquivo .xml ou .zip."
        if arquivos:
            resultado = _xr.analisar(arquivos, agrupar_por=form["agrupar_por"], padrao=_xr.parse_padrao(form["padrao"]))
            token = _xml_reforma_guardar(current_user.id, resultado)
            log_message()
            print(f"[xml-reforma] arquivos={resultado['resumo']['arquivos']} documentos={resultado['resumo']['documentos']} "
                  f"empresas={resultado['resumo']['empresas']}")
    return render_template('sistemas/RPAS/automacoes/xml_reforma.html',
                           segment=segment, resultado=resultado, token=token, aviso=aviso, form=form,
                           fmt_brl=_fmt_brl, formatar_doc=_xr.formatar_doc, rotulo_alerta=_xr.ROTULO_ALERTA)


@blueprint.route('/xml-reforma-exportar/<token>', methods=['GET'])
@login_required
def xml_reforma_exportar(token):
    if _xr is None:
        return "Leitor de XML indisponível neste servidor.", 503
    with _XML_REFORMA_LOCK:
        guardado = _XML_REFORMA_RESULTADOS.get(token)
    if not guardado or guardado["uid"] != current_user.id:
        flash("Essa análise expirou. Envie os XML de novo.", "warning")
        return redirect(url_for('aditional_blueprint.xml_reforma_view'))
    dados = _xr.exportar_xlsx(guardado["resultado"])
    nome = f"xml_reforma_{datetime.now().strftime('%Y%m%d_%H%M%S')}.xlsx"
    return send_file(_io.BytesIO(dados), as_attachment=True, download_name=nome,
                     mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
