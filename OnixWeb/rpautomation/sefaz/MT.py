import shutil
import threading
from typing import List, Any

from selenium_stealth import stealth
from selenium import webdriver
from selenium.common import NoSuchElementException, ElementNotInteractableException, TimeoutException, \
 WebDriverException
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.select import Select
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.common.by import By
from time import sleep, time
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.common.alert import Alert
from selenium.webdriver.support.wait import WebDriverWait
from sqlalchemy.orm import joinedload
from datetime import datetime, timedelta
import glob
from selenium.webdriver.common.action_chains import ActionChains
from selenium.webdriver.common.desired_capabilities import DesiredCapabilities

import os
import json
import zipfile
import subprocess
import uuid

from OnixWeb.addons.OnixSender import SendRPAData
# from apps.authentication.models import Companies, ReportsRefreshControl, FilesParameters
# from apps.configs.globals import Globals
from OnixWeb.addons.appscontext import *

from OnixWeb.addons.models import PessoaJuridica, logData, ThreadingCounter, PessoaFisica, Empresas, AgendamentosRPA, \
    City, UF
from OnixWeb.addons.util import log_message, verify_downloaded, limpar_pasta

import base64
from PIL import Image
import cv2
from io import BytesIO
import easyocr
import re

import sys

os.environ["PYTHONUTF8"] = "1"
os.environ["PYTHONIOENCODING"] = "utf-8"

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass


root_path = os.path.abspath('')
USAR_LOGIN_MANUAL_SEFAZ = False
USAR_CERTIFICADO_SEFAZ = True
# Trecho de texto que identifica a linha certa no diálogo nativo "Selecione
# um certificado" do Windows -- usado por selecionar_certificado_via_uia().
# Sempre o mesmo certificado (Contaudi), independente da empresa cujo
# documento está sendo buscado.
CERTIFICADO_DIGITAL_NOME = "CONTAUDI"

# --- CONFIGURAÇÕES DE ESTABILIZAÇÃO SEFAZ ---
AUTO_FALLBACK_LOGIN_MANUAL = True
SEFAZ_PAUSAR_CLOUDFLARED_DURANTE_RPA = False
SEFAZ_RESETAR_PROXY_PROCESSO = True
SEFAZ_DIAGNOSTICAR_REDE = True

_OCR_READER = None
_ocr_lock = threading.Lock()


def run_subprocess_seguro(cmd, timeout=10, shell=True, text=True):
 """
 Executa subprocess sem quebrar por UnicodeDecodeError no Windows.
 Use esta função sempre que precisar de subprocess.run com capture_output/text=True.
 """
 try:
  return subprocess.run(
   cmd,
   shell=shell,
   capture_output=True,
   text=text,
   encoding="utf-8",
   errors="replace",
   timeout=timeout
  )
 except UnicodeDecodeError as e:
  print(f"UnicodeDecodeError ignorado em subprocess: {e}")
  return None
 except Exception as e:
  print(f"Erro em subprocess: {e}")
  return None


def get_ocr_reader():
    global _OCR_READER
    if _OCR_READER is None:
        try:
            # Tenta inicializar com GPU
            _OCR_READER = easyocr.Reader(['pt'], gpu=True)
        except Exception:
            try:
                # Fallback para CPU
                _OCR_READER = easyocr.Reader(['pt'], gpu=False)
            except Exception as e:
                print(f"Erro ao inicializar EasyOCR: {e}")
    return _OCR_READER



def pasta_tem_arquivos_validos(caminho_pasta) -> bool:
    if not os.path.exists(caminho_pasta):
        return False
    for r, dirs, files in os.walk(caminho_pasta):
        for file in files:
            lower_file = file.lower()
            if lower_file.endswith('.crdownload') or lower_file.endswith('.tmp'):
                continue
            if file.startswith('~') or file.startswith('.'):
                continue
            return True
    return False


def pagina_tem_erro_conexao(driver) -> bool:
    try:
        title = (driver.title or "").strip()
        current_url = driver.current_url or ""
        if current_url.startswith("chrome-error://"):
            return True
        
        # Procura conteúdo de erro na tag body
        body_element = driver.find_elements(By.TAG_NAME, 'body')
        body_text = ""
        if body_element:
            body_text = (body_element[0].text or "").strip()
            
        error_indicators = [
            "ERR_CONNECTION_RESET",
            "ERR_TIMED_OUT",
            "ERR_CONNECTION_CLOSED",
            "ERR_CONNECTION_REFUSED",
            "DNS_PROBE_FINISHED",
            "This site can't be reached",
            "Não é possível acessar esse site",
            "não pode ser acessado",
            "Connection was reset"
        ]
        for indicator in error_indicators:
            if indicator.lower() in title.lower() or indicator.lower() in body_text.lower():
                return True
        return False
    except Exception:
        return True


def diagnosticar_estado_pagina(driver, nome_thread, contexto) -> None:
    try:
        debug_dir = r"C:\Onix\Onix\debug_sefaz"
        os.makedirs(debug_dir, exist_ok=True)
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        
        # Salva o código HTML
        html_path = os.path.join(debug_dir, f"pagina_{contexto}_{timestamp}_{nome_thread}.html")
        try:
            html_content = driver.page_source
            with open(html_path, "w", encoding="utf-8") as f:
                f.write(html_content)
        except Exception as e:
            print(f"Erro ao salvar HTML da pagina: {e}")
            
        # Salva screenshot
        img_path = os.path.join(debug_dir, f"pagina_{contexto}_{timestamp}_{nome_thread}.png")
        try:
            driver.save_screenshot(img_path)
        except Exception as e:
            print(f"Erro ao salvar screenshot da pagina: {e}")
            
        # Loga no OnixWeb se disponível
        try:
            includeLogData(
                nome_thread,
                f"DIAGNOSTICO PAGINA - {contexto}",
                f"URL atual: {driver.current_url or 'N/A'}. Title: {driver.title or 'N/A'}. Arquivos salvos em debug_sefaz.",
                "BOT",
                "SEFAZ",
                "danger-gradient",
                "ERRO",
                "danger-gradient"
            )
        except Exception:
            pass
    except Exception as e:
        print(f"Erro no diagnostico da pagina: {e}")


def _aguardar_download_consulta_xls(pasta, limite_s=8):
    """Espera o .xls da consulta (ConsultaNFeEmitidasRecebidas) terminar de baixar em vez de
    dormir um tempo fixo: sai assim que o arquivo aparece, sem .crdownload e com tamanho
    estavel; no maximo limite_s (o mesmo tempo fixo de antes)."""
    fim = time() + limite_s
    anterior = -1
    while time() < fim:
        sleep(0.5)
        try:
            baixando = glob.glob(os.path.join(pasta, '*.crdownload'))
            xls = [f for f in glob.glob(os.path.join(pasta, '*.xls')) if 'ConsultaNFeEmitidasRecebidas' in f]
            if xls and not baixando:
                tam = sum(os.path.getsize(f) for f in xls)
                if tam > 0 and tam == anterior:
                    return
                anterior = tam
        except Exception:
            pass


class SefazParar(BaseException):
    """Encerra o lote inteiro (bloqueio da SEFAZ ou travamentos seguidos). BaseException de
    proposito: os `except Exception` por empresa nao engolem."""


_falhas_url_seguidas = 0
# Execuções disparadas pela tela com "Login manual" marcado (nome da thread). Nelas o
# Onix abre a página de login e ESPERA a pessoa entrar -- não tenta logar sozinho.
LOGIN_MANUAL_THREADS = set()
LOGIN_MANUAL_TIMEOUT_S = 15 * 60
_houve_falha_empresa = False
MAX_FALHAS_URL_SEGUIDAS = 3
# ritmo mais lento (01/12/2026): intervalo minimo entre aberturas de pagina na SEFAZ
_ultima_abertura_url = 0.0
MIN_INTERVALO_URL_S = 20


def _checar_bloqueio_sefaz(driver):
    """Tela 'Requisicao Bloqueada' da SEFAZ: para na primeira, sem insistir (01/12/2026)."""
    try:
        html = driver.page_source
    except Exception:
        return
    if 'Requisição Bloqueada' in html or 'proteção contra acessos automatizados' in html:
        with open(os.path.join(root_path, '_sefaz_bloqueio.txt'), 'a', encoding='utf-8') as f:
            f.write(f'{datetime.now():%Y-%m-%d %H:%M:%S} bloqueio detectado\n')
        raise SefazParar('SEFAZ exibiu "Requisição Bloqueada" -- lote encerrado.')


def abrir_url_sefaz(driver, url, nome_thread='BOT', tentativas=3, timeout=45) -> bool:
    # Reduzido de 5 para 3 tentativas em 01/10/2026 -- o backoff crescente
    # (ate ~90s por tentativa) fazia uma pagina que ja estava morta gastar
    # ~4min so tentando de novo antes de cair pro fallback de aba nova.
    # So afeta o caminho de falha (sucesso continua na 1a tentativa igual).
    global _falhas_url_seguidas, _ultima_abertura_url
    import random
    _espera = _ultima_abertura_url + MIN_INTERVALO_URL_S + random.uniform(0, 5) - time()
    if _espera > 0:
        sleep(_espera)
    _ultima_abertura_url = time()
    print(f"Abrindo URL SEFAZ: {url} (tentativa/timeout: {tentativas}/{timeout})")
    for tent in range(1, tentativas + 1):
        try:
            driver.set_page_load_timeout(timeout)
            driver.get(url)
            wait = random.uniform(4.0, 7.0)
            print(f"  Esperando ate {wait:.1f}s para F5 JS challenge assentar...")
            # espera adaptativa: a pagina do desafio do F5 e um stub sem formulario; assim que a
            # pagina real (readyState completo e com formulario) aparece em duas leituras seguidas,
            # segue. O teto continua sendo o tempo aleatorio de antes, entao o pior caso nao muda.
            _fim = time() + wait
            sleep(1.5)
            _ok_seguidos = 0
            while time() < _fim:
                try:
                    _pronta = driver.execute_script(
                        "return document.readyState === 'complete' && document.forms.length > 0;")
                except Exception:
                    _pronta = False
                _ok_seguidos = _ok_seguidos + 1 if _pronta else 0
                if _ok_seguidos >= 2:
                    break
                sleep(0.5)
            
            # Verifica erros de conexão do Chrome
            if pagina_tem_erro_conexao(driver):
                backoff = min(15 * tent, 60) + random.uniform(5, 15)
                print(f"Erro de conexao detectado na tentativa {tent} para a URL: {url}. Backoff de {backoff:.0f}s...")
                diagnosticar_estado_pagina(driver, nome_thread, f"erro_conexao_tentativa_{tent}")
                if tent < tentativas:
                    sleep(backoff)
                    continue
                return False
            
            _checar_bloqueio_sefaz(driver)
            # Página carregada com sucesso
            _falhas_url_seguidas = 0
            return True
        except TimeoutException:
            backoff = min(20 * tent, 90) + random.uniform(5, 15)
            print(f"TimeoutException ao carregar a página na tentativa {tent}. Backoff de {backoff:.0f}s...")
            try:
                driver.execute_script("window.stop();")
            except Exception:
                pass
            diagnosticar_estado_pagina(driver, nome_thread, f"timeout_tentativa_{tent}")
            if tent < tentativas:
                sleep(backoff)
                continue
        except WebDriverException as we:
            backoff = min(20 * tent, 90) + random.uniform(5, 15)
            print(f"WebDriverException ao carregar a página na tentativa {tent}: {str(we)[:80]}. Backoff de {backoff:.0f}s...")
            diagnosticar_estado_pagina(driver, nome_thread, f"webdriver_erro_tentativa_{tent}")
            if tent < tentativas:
                sleep(backoff)
                continue
        except Exception as e:
            print(f"Erro desconhecido ao carregar a página na tentativa {tent}: {e}")
            if tent < tentativas:
                sleep(5.0)
                continue

    # Todas as tentativas normais falharam. O driver é criado uma única
    # vez pro lote inteiro (MainExecution_* não recria por empresa), então
    # se o renderer da aba atual travou de vez (confirmado ao vivo em
    # 01/09/2026: "Timed out receiving message from renderer" no log do
    # chromedriver, página visualmente parada no mesmo estado por vários
    # minutos, get/screenshot/current_url respondendo mas Navigate nunca
    # completando), continuar tentando na mesma aba não adianta -- o resto
    # do lote inteiro ficaria preso. Chrome cria um processo de renderer
    # novo por aba, então abrir uma aba nova (mantendo a mesma sessão/
    # perfil/certificado, não precisa relogar) é a recuperação mais barata
    # antes de desistir de vez.
    try:
        print("Todas as tentativas falharam -- tentando recuperar com uma aba nova (renderer pode ter travado)...")
        handles_antigos = driver.window_handles
        driver.switch_to.new_window('tab')
        for h in handles_antigos:
            try:
                driver.switch_to.window(h)
                driver.close()
            except Exception:
                pass
        driver.switch_to.window(driver.window_handles[-1])

        driver.set_page_load_timeout(timeout)
        driver.get(url)
        sleep(random.uniform(4.0, 7.0))
        if not pagina_tem_erro_conexao(driver):
            _checar_bloqueio_sefaz(driver)
            print("Recuperado com aba nova.")
            _falhas_url_seguidas = 0
            return True
    except Exception as e:
        print(f"Recuperação com aba nova também falhou: {e}")

    _falhas_url_seguidas += 1
    if _falhas_url_seguidas >= MAX_FALHAS_URL_SEGUIDAS:
        raise SefazParar(f"{_falhas_url_seguidas} páginas seguidas sem carregar -- lote encerrado.")
    return False


def resolver_captcha_base64(base64_link, nome_thread=None) -> str | None:
    try:
        if base64_link.startswith('data:image/png;base64,'):
            base64_link = base64_link.replace('data:image/png;base64,', '')
        missing_padding = len(base64_link) % 4
        if missing_padding:
            base64_link += '=' * (4 - missing_padding)
        image_data = base64.b64decode(base64_link)
        
        debug_dir = r"C:\Onix\Onix\debug_sefaz"
        os.makedirs(debug_dir, exist_ok=True)
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        
        # Salva original em debug
        orig_name = f"captcha_orig_{timestamp}_{nome_thread or 'BOT'}.png"
        orig_path = os.path.join(debug_dir, orig_name)
        with open(orig_path, "wb") as f:
            f.write(image_data)
            
        # Converte para OpenCV
        image = Image.open(BytesIO(image_data))
        temp_name = f"captcha_temp_{nome_thread or 'BOT'}.png"
        temp_path = os.path.join(debug_dir, temp_name)
        image.save(temp_path, 'PNG')
        
        img = cv2.imread(temp_path)
        if img is None:
            return None
            
        img_gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        
        # Variantes para OCR
        img_v1 = cv2.medianBlur(img_gray, 3)
        img_v2 = cv2.resize(img_gray, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
        img_v2 = cv2.adaptiveThreshold(img_v2, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 11, 2)
        _, img_v3 = cv2.threshold(img_gray, 127, 255, cv2.THRESH_BINARY)
        
        variantes = [
            ("v1_median", img_v1),
            ("v2_adaptive", img_v2),
            ("v3_threshold", img_v3)
        ]
        
        reader = get_ocr_reader()
        if not reader:
            print("EasyOCR Reader nao carregado.")
            return None
            
        for var_name, var_img in variantes:
            var_path = os.path.join(debug_dir, f"captcha_{var_name}_{nome_thread or 'BOT'}.png")
            cv2.imwrite(var_path, var_img)
            
            with _ocr_lock:
                resultado = reader.readtext(var_path)
                
            if resultado:
                text = "".join([res[1] for res in resultado])
                recaptcha = re.sub(r'[^a-zA-Z0-9]', '', text.lower().strip())
                if len(recaptcha) == 4:
                    success_name = f"captcha_success_{timestamp}_{nome_thread or 'BOT'}.png"
                    cv2.imwrite(os.path.join(debug_dir, success_name), var_img)
                    return recaptcha
        return None
    except Exception as e:
        print(f"Erro ao resolver_captcha_base64: {e}")
        return None


def diagnosticar_rede_sefaz(nome_thread=None) -> dict:
 debug_dir = r"C:\Onix\Onix\debug_sefaz"
 os.makedirs(debug_dir, exist_ok=True)
 timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
 out_file = os.path.join(debug_dir, f"rede_{timestamp}.txt")

 def run_cmd(title, cmd):
  try:
   res = run_subprocess_seguro(
    cmd,
    shell=True,
    text=True,
    timeout=10
   )

   if res is None:
    return f"=== {title} ===\nErro: subprocess retornou None\n\n"

   stdout = res.stdout or ""
   stderr = res.stderr or ""

   return (
    f"=== {title} ===\n"
    f"RETURN CODE: {res.returncode}\n"
    f"STDOUT:\n{stdout}\n"
    f"STDERR:\n{stderr}\n\n"
   )
  except Exception as e:
   return f"=== {title} ===\nErro: {e}\n\n"

 content = f"DIAGNOSTICO DE REDE SEFAZ - {datetime.now()}\n"
 content += f"Thread: {nome_thread or 'BOT'}\n\n"

 content += run_cmd(
  "Servicos Cloudflare",
  "powershell -NoProfile -ExecutionPolicy Bypass -Command \"Get-Service | Where-Object {$_.Name -like '*cloud*' -or $_.DisplayName -like '*Cloudflare*'}\""
 )
 content += run_cmd(
  "Processos Cloudflared/WARP",
  "powershell -NoProfile -ExecutionPolicy Bypass -Command \"Get-Process -Name cloudflared, warp-svc, warp-cli -ErrorAction SilentlyContinue\""
 )
 content += run_cmd(
  "Proxy WinHTTP",
  "netsh winhttp show proxy"
 )

 content += "=== Variaveis de Ambiente Proxy ===\n"
 for var in ["HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY"]:
  content += f"{var}: {os.environ.get(var, 'Nao definida')}\n"
 content += "\n"

 content += run_cmd(
  "DNS IPv4",
  "powershell -NoProfile -ExecutionPolicy Bypass -Command \"Get-DnsClientServerAddress -AddressFamily IPv4\""
 )
 content += run_cmd(
  "Adaptadores de Rede",
  "powershell -NoProfile -ExecutionPolicy Bypass -Command \"Get-NetAdapter\""
 )
 content += run_cmd(
  "Rotas de IP",
  "route print"
 )
 content += run_cmd(
  "TCP Test 443 SEFAZ",
  "powershell -NoProfile -ExecutionPolicy Bypass -Command \"Test-NetConnection www.sefaz.mt.gov.br -Port 443\""
 )
 content += run_cmd(
  "Curl SEFAZ HEAD",
  "curl.exe -I -v https://www.sefaz.mt.gov.br/acesso/pages/paginainicial.xhtml"
 )

 try:
  with open(out_file, "w", encoding="utf-8", errors="replace") as f:
   f.write(content)
  print(f"Diagnóstico de rede salvo em {out_file}")
 except Exception as e:
  print(f"Erro ao salvar arquivo de diagnostico de rede: {e}")

 return {"status": "ok", "path": out_file}


def preparar_rede_para_sefaz(nome_thread=None) -> dict:
 estado = {
  "cloudflared_was_running": False,
  "original_env": {}
 }

 print("Preparando rede para SEFAZ-MT...")

 # 1. Registrar variáveis de proxy no processo e limpar
 for var in ["HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY"]:
  if var in os.environ:
   estado["original_env"][var] = os.environ[var]
   if SEFAZ_RESETAR_PROXY_PROCESSO:
    del os.environ[var]
    print(f"Variavel de processo {var} limpa.")

 # 2. Resetar WinHTTP proxy
 if SEFAZ_RESETAR_PROXY_PROCESSO:
  try:
   res = run_subprocess_seguro(
    "netsh winhttp reset proxy",
    shell=True,
    text=True,
    timeout=10
   )
   if res:
    print("WinHTTP Proxy resetado para direto.")
    if res.stderr:
     print(f"WinHTTP stderr: {res.stderr}")
   else:
    print("WinHTTP Proxy resetado/ignorado sem retorno.")
  except Exception as e:
   print(f"Erro ao resetar proxy WinHTTP: {e}")

 # 3. Diagnóstico antes
 if SEFAZ_DIAGNOSTICAR_REDE:
  try:
   diagnosticar_rede_sefaz(nome_thread)
  except Exception as e:
   print(f"Erro ao diagnosticar rede: {e}")

 # 4. Pausar cloudflared se configurado
 if SEFAZ_PAUSAR_CLOUDFLARED_DURANTE_RPA:
  try:
   chk = run_subprocess_seguro(
    "powershell -NoProfile -ExecutionPolicy Bypass -Command \"(Get-Service -Name cloudflared -ErrorAction SilentlyContinue).Status\"",
    shell=True,
    text=True,
    timeout=10
   )

   if chk and "Running" in (chk.stdout or ""):
    estado["cloudflared_was_running"] = True
    print("Serviço cloudflared esta rodando. Tentando parar...")

    stop_res = run_subprocess_seguro(
     "powershell -NoProfile -ExecutionPolicy Bypass -Command \"Stop-Service -Name cloudflared -ErrorAction SilentlyContinue\"",
     shell=True,
     text=True,
     timeout=15
    )

    if stop_res:
     print(f"Stop-Service stdout: {stop_res.stdout} stderr: {stop_res.stderr}")

  except Exception as e:
   print(f"Erro ao verificar/parar servico cloudflared: {e}")

  try:
   chk_proc = run_subprocess_seguro(
    "powershell -NoProfile -ExecutionPolicy Bypass -Command \"Get-Process -Name cloudflared -ErrorAction SilentlyContinue\"",
    shell=True,
    text=True,
    timeout=10
   )

   if chk_proc and (chk_proc.stdout or "").strip():
    print("Processo cloudflared.exe em execucao. Matando processo...")
    run_subprocess_seguro(
     "taskkill /f /im cloudflared.exe",
     shell=True,
     text=True,
     timeout=10
    )
    estado["cloudflared_was_running"] = True

  except Exception as e:
   print(f"Erro ao matar processo cloudflared.exe: {e}")

 return estado


def restaurar_rede_pos_sefaz(estado_anterior, nome_thread=None) -> None:
 print("Restaurando rede pos SEFAZ-MT...")
 if not estado_anterior:
  return

 # 1. Restaurar proxy no processo
 original_env = estado_anterior.get("original_env", {})
 for var, val in original_env.items():
  os.environ[var] = val
  print(f"Variavel de processo {var} restaurada.")

 # 2. Restaurar cloudflared se estava rodando
 if SEFAZ_PAUSAR_CLOUDFLARED_DURANTE_RPA and estado_anterior.get("cloudflared_was_running"):
  try:
   print("Religando servico cloudflared...")

   start_res = run_subprocess_seguro(
    "powershell -NoProfile -ExecutionPolicy Bypass -Command \"Start-Service -Name cloudflared -ErrorAction SilentlyContinue\"",
    shell=True,
    text=True,
    timeout=15
   )

   if start_res:
    print(f"Start-Service stdout: {start_res.stdout} stderr: {start_res.stderr}")

  except Exception as e:
   print(f"Erro ao religar servico cloudflared: {e}")


def includeLogData(threadName, log_title, log_desc, cnpj_cpf, tipo, bg_tipo, status, bg_status):
    with app.app_context():
        data = logData()
        data.thread_name = threadName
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


def setPercentilProcesso(threadName, percentil):
    with app.app_context():
        threadToUpdate = ThreadingCounter.query.filter_by(thread_name=threadName).first()
        threadToUpdate.percentil = percentil
        db.session.commit()


def checkParamPadrao(TipoPessoa, idPessoa):
    with app.app_context():
        if TipoPessoa == 'PJ':
            Pessoa = PessoaJuridica.query.filter_by(id=idPessoa).first()
        elif TipoPessoa == 'PF':
            Pessoa = PessoaFisica.query.filter_by(id=idPessoa).first()

    return {
        'nfe_saida': bool(Pessoa.sefaz_nfe_saida),
        'nfe_entrada': bool(Pessoa.sefaz_nfe_entrada),
        'cte_emissor': bool(Pessoa.sefaz_cte_emitido),
        'cte_tomador': bool(Pessoa.sefaz_cte_tomado),
        'nfce_emitida': bool(Pessoa.sefaz_nfce),
    }


def exec_LOGIN_MANUAL(driver, nome_thread, timeout=300, login_url=None):
 """
 Abre a tela de login da SEFAZ e aguarda o usuário autenticar manualmente.
 Útil para evitar captcha/OCR/bloqueio em Selenium.
 """
 includeLogData(
  nome_thread,
  'LOGIN MANUAL - SEFAZ',
  'Aguardando login manual na SEFAZ. Faça o login no navegador aberto.',
  'BOT',
  'SEFAZ',
  'warning-gradient',
  'ATENÇÃO',
  'warning-gradient'
 )

 login_url = login_url or 'https://www.sefaz.mt.gov.br/acesso/pages/login/login.xhtml'

 try:
  abrir_url_sefaz(driver, login_url, nome_thread)
 except Exception:
  pass

 inicio = time()

 while time() - inicio < timeout:
  try:
   current_url = driver.current_url or ''

   # Critério 1: URL da página inicial logada
   if 'paginainicial.xhtml' in current_url:
    includeLogData(
     nome_thread,
     'LOGIN MANUAL - SEFAZ',
     'Login manual detectado com sucesso.',
     'BOT',
     'SEFAZ',
     'warning-gradient',
     'SUCESSO',
     'success-gradient'
    )
    return True

   # Critério 2: algum elemento conhecido pós-login
   try:
    body_text = driver.find_element(By.TAG_NAME, 'body').text or ''
    if 'Sair' in body_text or 'Página Inicial' in body_text or 'Bem-vindo' in body_text:
     includeLogData(
      nome_thread,
      'LOGIN MANUAL - SEFAZ',
      'Login manual detectado por conteúdo da página.',
      'BOT',
      'SEFAZ',
      'warning-gradient',
      'SUCESSO',
      'success-gradient'
     )
     return True
   except Exception:
    pass

  except WebDriverException:
   raise

  sleep(2)

 includeLogData(
  nome_thread,
  'LOGIN MANUAL - SEFAZ',
  f'Timeout aguardando login manual após {timeout} segundos.',
  'BOT',
  'SEFAZ',
  'danger-gradient',
  'ERRO',
  'danger-gradient'
 )

 return False


def dadosLoginSefaz(EmpresaExec):
    with app.app_context():
        Empresa = Empresas.query.filter_by(id=EmpresaExec).first()

    return {'login': Empresa.login_contabilista, 'senha': Empresa.senha_contabilista}


def MainExecution_Juridica_Expecifico(listaPessoas, listaParametros, EmpresaExec, Ano, Mes):
 from selenium.common.exceptions import WebDriverException

 thread_atual = threading.current_thread()
 nome_thread = thread_atual.name
 caminho_pasta = os.path.join(root_path, fr'OnixWeb\rpautomation\transactionFiles\{nome_thread}')
 dados = dadosPessoasPJ(listaPessoas, EmpresaExec)
 dadosLogin = dadosLoginSefaz(EmpresaExec)
 listaLen = len(listaPessoas)
 percentilProcesso = 80
 percentilPorPessoa = int(percentilProcesso / listaLen) if listaLen else 0
 percentilInicial = 5
 setPercentilProcesso(nome_thread, percentilInicial)

 estado_rede = {}
 driver = None
 try:
  estado_rede = preparar_rede_para_sefaz(nome_thread)
  
  # ########## INICIA O DRIVER E CONFIGURA PARA EXECUÇÃO UNICA ##########
  driver = IniciarDriver(nome_thread=nome_thread)
  
  # ########## REALIZA O LOGIN UNICO SEFAZ ###########
  if USAR_LOGIN_MANUAL_SEFAZ:
   logado = exec_LOGIN_MANUAL(driver, nome_thread, timeout=300)
  else:
   logado = exec_LOGIN(driver, nome_thread, dadosLogin['login'], dadosLogin['senha'])

  if logado:
   for pessoa in dados:
    tipo_exec = 'PJ'

    includeLogData(
     nome_thread,
     f'PROCESSOS - {pessoa["name"]}',
     'Iniciando processos para a empresa...',
     'BOT',
     'BOT',
     'primary-gradient',
     'SUCESSO',
     'success-gradient'
    )

    # RETRY POR PESSOA (se o Chrome/Driver cair, recria + reloga e repete a mesma pessoa)
    max_tentativas_pessoa = 2
    for tentativa in range(1, max_tentativas_pessoa + 1):
     try:
      name_company = pessoa['name']
      id_company = pessoa['id']
      username = pessoa['username']
      ie = pessoa['ie']

      # ########### DADOS DE ANO E MES DA EXECUÇÃO ###########
      anoExec = f'{Ano}'
      mesExec = f'0{Mes}' if len(str(Mes)) == 1 else f'{Mes}'

      # ########## VERIFICA PASTA TEMPORARIA ##########
      nome_empresa = f"{name_company}"
      pastaArquivos = os.path.join(
       caminho_pasta, nome_empresa, "FISCAL PJ", anoExec, mesExec, "Relatórios"
      )
      os.makedirs(pastaArquivos, exist_ok=True)

      driver.execute_cdp_cmd(
       'Page.setDownloadBehavior',
       {'behavior': 'allow', 'downloadPath': rf'{pastaArquivos}'}
      )

      # ######### EXECUTA ESCOLHAS APOS LOGADO ########
      if listaParametros['nfe_saida']:
       exec_NFE_SAIDA(
        driver=driver,
        nome_thread=nome_thread,
        tipo_exec=tipo_exec,
        name_company=name_company,
        cnpj_cpf=username,
        idDoc=username,
        execMes=mesExec,
        execAno=anoExec,
        pastaArquivos=pastaArquivos
       )
      if listaParametros['nfe_entrada']:
       exec_NFE_ENTRADA(
        driver=driver,
        nome_thread=nome_thread,
        tipo_exec=tipo_exec,
        name_company=name_company,
        cnpj_cpf=username,
        idDoc=username,
        execMes=mesExec,
        execAno=anoExec,
        pastaArquivos=pastaArquivos
       )

      if listaParametros['cte_emissor']:
       exec_CTE_EMISSOR(
        driver=driver,
        nome_thread=nome_thread,
        tipo_exec=tipo_exec,
        name_company=name_company,
        cnpj_cpf=username,
        idDoc=username,
        execMes=mesExec,
        execAno=anoExec,
        pastaArquivos=pastaArquivos
       )

      if listaParametros['cte_tomador']:
       exec_CTE_TOMADOR(
        driver=driver,
        nome_thread=nome_thread,
        tipo_exec=tipo_exec,
        name_company=name_company,
        cnpj_cpf=username,
        idDoc=username,
        execMes=mesExec,
        execAno=anoExec,
        pastaArquivos=pastaArquivos
       )

      if listaParametros['nfce_emitida']:
       exec_NFCE(
        driver=driver,
        nome_thread=nome_thread,
        name_company=name_company,
        cnpj_cpf=username,
        ie=ie,
        execMes=mesExec,
        execAno=anoExec,
        pastaArquivos=pastaArquivos
       )

      sleep(1)
      limpar_pasta(pastaArquivos)

      print(f'Processo Finalizado para: ({id_company}) {name_company}')
      includeLogData(
       nome_thread,
       f'PROCESSOS - {pessoa["name"]}',
       'Processos finalizados para a pessoa...',
       'BOT',
       'BOT',
       'primary-gradient',
       'SUCESSO',
       'success-gradient'
      )
      setPercentilProcesso(nome_thread, percentilInicial + percentilPorPessoa)
      percentilInicial = percentilInicial + percentilPorPessoa

      # sucesso -> sai do retry desta pessoa
      break

     except WebDriverException as e:
      includeLogData(
       nome_thread,
       f'DRIVER CAIU - {pessoa["name"]}',
       f'Chrome/Driver caiu (tentativa {tentativa}/{max_tentativas_pessoa}). Recriando driver e relogando...',
       f'{pessoa.get("username", "BOT")}',
       'RPA',
       'danger-gradient',
       'ERRO',
       'danger-gradient'
      )

      # encerra driver antigo (se ainda existir)
      try:
       driver.quit()
      except Exception:
       pass

      if tentativa < max_tentativas_pessoa:
       driver = IniciarDriver(nome_thread=nome_thread)
       logado = exec_LOGIN(driver, nome_thread, dadosLogin['login'], dadosLogin['senha'])
       if not logado:
        raise
       continue

      # estourou tentativas -> propaga erro
      raise

  # ########## ZIPA OS ARQUIVOS PARA DISPONIBILIZAR LINK E REMOVE A PASTA ######
  try:
   if pasta_tem_arquivos_validos(caminho_pasta):
    shutil.make_archive(caminho_pasta, 'zip', caminho_pasta)
    includeLogData(
     nome_thread,
     f'ARQUIVO FINAL',
     'Arquivo gerado e disponível!',
     'BOT',
     'BOT',
     'primary-gradient',
     'SUCESSO',
     'success-gradient'
    )
   else:
    includeLogData(
     nome_thread,
     f'ARQUIVO FINAL',
     'Nenhum arquivo gerado. ZIP não será criado.',
     'BOT',
     'BOT',
     'warning-gradient',
     'ATENÇÃO',
     'warning-gradient'
    )
   setPercentilProcesso(nome_thread, 100)
  except Exception:
   includeLogData(
    nome_thread,
    f'ARQUIVO FINAL',
    'Erro ao gerar arquivo!',
    'BOT',
    'RPA',
    'primary-gradient',
    'ERRO',
    'danger'
   )

 finally:
  sleep(3)
  if driver:
   try:
    driver.quit()
   except Exception:
    pass
  try:
   restaurar_rede_pos_sefaz(estado_rede, nome_thread)
  except Exception as e:
   print(f"Erro ao restaurar rede: {e}")


def MainExecution_Juridica_Padrao(listaPessoas, EmpresaExec, Ano, Mes):
    thread_atual = threading.current_thread()
    nome_thread = thread_atual.name
    caminho_pasta = os.path.join(root_path, fr'OnixWeb\rpautomation\transactionFiles\{nome_thread}')
    dados = dadosPessoasPJ(listaPessoas, EmpresaExec)
    dadosLogin = dadosLoginSefaz(EmpresaExec)
    listaLen = len(listaPessoas)
    percentilProcesso = 80
    percentilPorPessoa = int(percentilProcesso / listaLen) if listaLen else 0
    percentilInicial = 5
    setPercentilProcesso(nome_thread, percentilInicial)

    estado_rede = {}
    driver = None
    try:
        estado_rede = preparar_rede_para_sefaz(nome_thread)
        '########## INICIA O DRIVER E CONFIGURA PARA EXECUÇÃO UNICA ##########'
        driver = IniciarDriver(nome_thread=nome_thread)
        '########## REALIZA O LOGIN UNICO SEFAZ ###########'
        logado = exec_LOGIN(driver, nome_thread, dadosLogin['login'], dadosLogin['senha'])

        if logado:
            for pessoa in dados:
                includeLogData(nome_thread,
                               f'PROCESSOS - {pessoa["name"]}',
                               'Iniciando processos para a empresa...',
                               'BOT',
                               'BOT',
                               'primary-gradient',
                               'SUCESSO',
                               'success-gradient')

                # RETRY POR PESSOA -- se o Chrome/Driver cair no meio do
                # processamento (WebDriverException, inclusive
                # StaleElementReferenceException/TimeoutException), recria o
                # driver e reloga em vez de deixar propagar e matar a THREAD
                # DO LOTE INTEIRO (o driver é único, compartilhado por todas
                # as pessoas). Confirmado ao vivo em 01/09/2026:
                # MainExecution_Juridica_Expecifico já tinha essa proteção
                # (porta o mesmo padrão), Padrao não -- foi exatamente a
                # falta dela que interrompeu um lote real de 742 empresas
                # depois de só 10 processadas (stale element reference sem
                # retry). Diferente do Expecifico, esgotar as tentativas
                # aqui só PULA a pessoa (não propaga) -- um lote desse
                # tamanho não pode parar inteiro por causa de uma pessoa.
                max_tentativas_pessoa = 2
                for tentativa in range(1, max_tentativas_pessoa + 1):
                 try:
                    name_company = pessoa['name']
                    id_company = pessoa['id']
                    username = pessoa['username']
                    ie = pessoa['ie']
                    tipo_exec = 'PJ'
                    listaParametros = checkParamPadrao(tipo_exec, id_company)

                    '########### DADOS DE ANO E MES DA EXECUÇÃO ###########'
                    anoExec = f'{Ano}'
                    if len(str(Mes)) == 1:
                        mesExec = f'0{Mes}'
                    else:
                        mesExec = f'{Mes}'

                    '########## VERIFICA PASTA TEMPORARIA ##########'
                    nome_empresa = f"{name_company}"
                    pastaArquivos = os.path.join(caminho_pasta, nome_empresa, "FISCAL PJ", anoExec, mesExec, "Relatórios")
                    if not os.path.exists(pastaArquivos):
                        os.makedirs(pastaArquivos)

                    driver.execute_cdp_cmd('Page.setDownloadBehavior',
                                           {'behavior': 'allow', 'downloadPath': rf'{pastaArquivos}'})

                    '######### EXECUTA ESCOLHAS APOS LOGADO ########'
                    if listaParametros['nfe_saida']:
                        exec_NFE_SAIDA(driver=driver,
                                       nome_thread=nome_thread,
                                       tipo_exec=tipo_exec,
                                       name_company=name_company,
                                       cnpj_cpf=username,
                                       idDoc=username,
                                       execMes=mesExec,
                                       execAno=anoExec,
                                       pastaArquivos=pastaArquivos)
                    if listaParametros['nfe_entrada']:
                        exec_NFE_ENTRADA(driver=driver,
                                         nome_thread=nome_thread,
                                         tipo_exec=tipo_exec,
                                         name_company=name_company,
                                         cnpj_cpf=username,
                                         idDoc=username,
                                         execMes=mesExec,
                                         execAno=anoExec,
                                         pastaArquivos=pastaArquivos)

                    if listaParametros['cte_emissor']:
                        exec_CTE_EMISSOR(driver=driver,
                                         nome_thread=nome_thread,
                                         tipo_exec=tipo_exec,
                                         name_company=name_company,
                                         cnpj_cpf=username,
                                         idDoc=username,
                                         execMes=mesExec,
                                         execAno=anoExec,
                                         pastaArquivos=pastaArquivos)

                    if listaParametros['cte_tomador']:
                        exec_CTE_TOMADOR(driver=driver,
                                         nome_thread=nome_thread,
                                         tipo_exec=tipo_exec,
                                         name_company=name_company,
                                         cnpj_cpf=username,
                                         idDoc=username,
                                         execMes=mesExec,
                                         execAno=anoExec,
                                         pastaArquivos=pastaArquivos)

                    if listaParametros['nfce_emitida']:
                        exec_NFCE(driver=driver,
                                  nome_thread=nome_thread,
                                  name_company=name_company,
                                  cnpj_cpf=username,
                                  ie=ie,
                                  execMes=mesExec,
                                  execAno=anoExec,
                                  pastaArquivos=pastaArquivos)
                    sleep(1)
                    limpar_pasta(pastaArquivos)

                    print(f'Processo Finalizado para: ({id_company}) {name_company}')
                    includeLogData(nome_thread,
                                   f'PROCESSOS - {pessoa["name"]}',
                                   'Processos finalizados para a pessoa...',
                                   'BOT',
                                   'BOT',
                                   'primary-gradient',
                                   'SUCESSO',
                                   'success-gradient')
                    setPercentilProcesso(nome_thread, percentilInicial + percentilPorPessoa)
                    percentilInicial = percentilInicial + percentilPorPessoa
                    break
                 except WebDriverException as e:
                    includeLogData(
                        nome_thread,
                        f'DRIVER CAIU - {pessoa["name"]}',
                        f'Chrome/Driver caiu (tentativa {tentativa}/{max_tentativas_pessoa}). Recriando driver e relogando...',
                        f'{pessoa.get("username", "BOT")}',
                        'RPA',
                        'danger-gradient',
                        'ERRO',
                        'danger-gradient'
                    )
                    try:
                        driver.quit()
                    except Exception:
                        pass
                    if tentativa < max_tentativas_pessoa:
                        driver = IniciarDriver(nome_thread=nome_thread)
                        logado = exec_LOGIN(driver, nome_thread, dadosLogin['login'], dadosLogin['senha'])
                        if not logado:
                            print(f"Nao conseguiu relogar apos driver cair -- pulando {pessoa['name']}.")
                            break
                        continue
                    print(f"Pulando {pessoa['name']} apos {max_tentativas_pessoa} tentativas: {e}")

        '########## ZIPA OS ARQUIVOS PARA DISPONIBILIZAR LINK E REMOVE A PASTA ######'
        try:
            if pasta_tem_arquivos_validos(caminho_pasta):
                shutil.make_archive(caminho_pasta, 'zip', caminho_pasta)
                includeLogData(nome_thread,
                               f'ARQUIVO FINAL',
                               'Arquivo gerado e disponível!',
                               'BOT',
                               'BOT',
                               'primary-gradient',
                               'SUCESSO',
                               'success-gradient')
            else:
                includeLogData(nome_thread,
                               f'ARQUIVO FINAL',
                               'Nenhum arquivo gerado. ZIP não será criado.',
                               'BOT',
                               'BOT',
                               'warning-gradient',
                               'ATENÇÃO',
                               'warning-gradient')
            setPercentilProcesso(nome_thread, 100)
        except Exception as e:
            includeLogData(nome_thread,
                           f'ARQUIVO FINAL',
                           'Erro ao gerar arquivo!',
                           'BOT',
                           'RPA',
                           'primary-gradient',
                           'ERRO',
                           'danger')

    finally:
        '########## FINALIZA O DRIVER APOS REALIZAR O PROCESSO DE TODAS AS EMPRESAS, EM UM UNICO DRIVER #########'
        sleep(3)
        if driver:
            try:
                driver.quit()
            except Exception:
                pass
        try:
            restaurar_rede_pos_sefaz(estado_rede, nome_thread)
        except Exception as e:
            print(f"Erro ao restaurar rede: {e}")


def MainExecution_Fisica_Expecifico(listaPessoas, listaParametros, EmpresaExec, Ano, Mes):
    thread_atual = threading.current_thread()
    nome_thread = thread_atual.name
    caminho_pasta = os.path.join(root_path, fr'OnixWeb\rpautomation\transactionFiles\{nome_thread}')
    dados = dadosPessoasPF(listaPessoas, EmpresaExec)
    dadosLogin = dadosLoginSefaz(EmpresaExec)
    listaLen = len(listaPessoas)
    percentilProcesso = 80
    percentilPorPessoa = int(percentilProcesso / listaLen) if listaLen else 0
    percentilInicial = 5
    setPercentilProcesso(nome_thread, percentilInicial)

    estado_rede = {}
    driver = None
    try:
        estado_rede = preparar_rede_para_sefaz(nome_thread)
        '########## INICIA O DRIVER E CONFIGURA PARA EXECUÇÃO UNICA ##########'
        driver = IniciarDriver(nome_thread=nome_thread)
        '########## REALIZA O LOGIN UNICO SEFAZ ###########'
        if USAR_LOGIN_MANUAL_SEFAZ:
            logado = exec_LOGIN_MANUAL(driver, nome_thread, timeout=300)
        else:
            logado = exec_LOGIN(driver, nome_thread, dadosLogin['login'], dadosLogin['senha'])

        if logado:
            for pessoa in dados:
                tipo_exec = 'PF'
                includeLogData(nome_thread,
                               f'PROCESSOS - {pessoa["name"]}',
                               'Iniciando processos para a pessoa...',
                               'BOT',
                               'BOT',
                               'primary-gradient',
                               'SUCESSO',
                               'success-gradient')

                name_company = pessoa['name']
                id_company = pessoa['id']
                username = pessoa['username']
                ie = pessoa['ie']

                '########### DADOS DE ANO E MES DA EXECUÇÃO ###########'
                anoExec = f'{Ano}'
                if len(str(Mes)) == 1:
                    mesExec = f'0{Mes}'
                else:
                    mesExec = f'{Mes}'

                '########## VERIFICA PASTA TEMPORARIA ##########'
                nome_empresa = f"{name_company}"
                pastaArquivos = os.path.join(caminho_pasta, nome_empresa, "RURAL", anoExec, mesExec,
                                             "Relatórios")
                if not os.path.exists(pastaArquivos):
                    os.makedirs(pastaArquivos)

                driver.execute_cdp_cmd('Page.setDownloadBehavior',
                                       {'behavior': 'allow', 'downloadPath': rf'{pastaArquivos}'})

                '######### EXECUTA ESCOLHAS APOS LOGADO ########'
                if listaParametros['nfe_saida']:
                    exec_NFE_SAIDA(driver=driver,
                                   nome_thread=nome_thread,
                                   tipo_exec=tipo_exec,
                                   name_company=name_company,
                                   cnpj_cpf=username,
                                   idDoc=ie,
                                   execMes=mesExec,
                                   execAno=anoExec,
                                   pastaArquivos=pastaArquivos)
                if listaParametros['nfe_entrada']:
                    exec_NFE_ENTRADA(driver=driver,
                                     nome_thread=nome_thread,
                                     tipo_exec=tipo_exec,
                                     name_company=name_company,
                                     cnpj_cpf=username,
                                     idDoc=ie,
                                     execMes=mesExec,
                                     execAno=anoExec,
                                     pastaArquivos=pastaArquivos)

                if listaParametros['cte_emissor']:
                    exec_CTE_EMISSOR(driver=driver,
                                     nome_thread=nome_thread,
                                     tipo_exec=tipo_exec,
                                     name_company=name_company,
                                     cnpj_cpf=username,
                                     idDoc=ie,
                                     execMes=mesExec,
                                     execAno=anoExec,
                                     pastaArquivos=pastaArquivos)

                if listaParametros['cte_tomador']:
                    exec_CTE_TOMADOR(driver=driver,
                                     nome_thread=nome_thread,
                                     tipo_exec=tipo_exec,
                                     name_company=name_company,
                                     cnpj_cpf=username,
                                     idDoc=username,
                                     execMes=mesExec,
                                     execAno=anoExec,
                                     pastaArquivos=pastaArquivos)

                if listaParametros['nfce_emitida']:
                    exec_NFCE(driver=driver,
                              nome_thread=nome_thread,
                              name_company=name_company,
                              cnpj_cpf=username,
                              ie=ie,
                              execMes=mesExec,
                              execAno=anoExec,
                              pastaArquivos=pastaArquivos)

                sleep(1)
                limpar_pasta(pastaArquivos)

                print(f'Processo Finalizado para: ({id_company}) {name_company}')
                includeLogData(nome_thread,
                               f'PROCESSOS - {pessoa["name"]}',
                               'Processos finalizados para a pessoa...',
                               'BOT',
                               'BOT',
                               'primary-gradient',
                               'SUCESSO',
                               'success-gradient')
                setPercentilProcesso(nome_thread, percentilInicial + percentilPorPessoa)
                percentilInicial = percentilInicial + percentilPorPessoa

        '########## ZIPA OS ARQUIVOS PARA DISPONIBILIZAR LINK E REMOVE A PASTA ######'
        try:
            if pasta_tem_arquivos_validos(caminho_pasta):
                shutil.make_archive(caminho_pasta, 'zip', caminho_pasta)
                includeLogData(nome_thread,
                               f'ARQUIVO FINAL',
                               'Arquivo gerado e disponível!',
                               'BOT',
                               'BOT',
                               'primary-gradient',
                               'SUCESSO',
                               'success-gradient')
            else:
                includeLogData(nome_thread,
                               f'ARQUIVO FINAL',
                               'Nenhum arquivo gerado. ZIP não será criado.',
                               'BOT',
                               'BOT',
                               'warning-gradient',
                               'ATENÇÃO',
                               'warning-gradient')
            setPercentilProcesso(nome_thread, 100)
        except Exception as e:
            includeLogData(nome_thread,
                           f'ARQUIVO FINAL',
                           'Erro ao gerar arquivo!',
                           'BOT',
                           'RPA',
                           'primary-gradient',
                           'ERRO',
                           'danger')

    finally:
        '########## FINALIZA O DRIVER APOS REALIZAR O PROCESSO DE TODAS AS EMPRESAS, EM UM UNICO DRIVER #########'
        sleep(3)
        if driver:
            try:
                driver.quit()
            except Exception:
                pass
        try:
            restaurar_rede_pos_sefaz(estado_rede, nome_thread)
        except Exception as e:
            print(f"Erro ao restaurar rede: {e}")


def MainExecution_Fisica_Padrao(listaPessoas, EmpresaExec, Ano, Mes):
    thread_atual = threading.current_thread()
    nome_thread = thread_atual.name
    caminho_pasta = os.path.join(root_path, fr'OnixWeb\rpautomation\transactionFiles\{nome_thread}')
    dados = dadosPessoasPF(listaPessoas, EmpresaExec)
    dadosLogin = dadosLoginSefaz(EmpresaExec)
    listaLen = len(listaPessoas)
    percentilProcesso = 80
    percentilPorPessoa = int(percentilProcesso / listaLen) if listaLen else 0
    percentilInicial = 5
    setPercentilProcesso(nome_thread, percentilInicial)

    estado_rede = {}
    driver = None
    try:
        estado_rede = preparar_rede_para_sefaz(nome_thread)
        '########## INICIA O DRIVER E CONFIGURA PARA EXECUÇÃO UNICA ##########'
        driver = IniciarDriver(nome_thread=nome_thread)
        '########## REALIZA O LOGIN UNICO SEFAZ ###########'
        logado = exec_LOGIN(driver, nome_thread, dadosLogin['login'], dadosLogin['senha'])

        if logado:
            for pessoa in dados:
                includeLogData(nome_thread,
                               f'PROCESSOS - {pessoa["name"]}',
                               'Iniciando processos para a pessoa...',
                               'BOT',
                               'BOT',
                               'primary-gradient',
                               'SUCESSO',
                               'success-gradient')

                # RETRY POR PESSOA -- mesma protecao portada pra
                # MainExecution_Juridica_Padrao (ver comentario la, commit
                # de 01/09/2026): se o Chrome/Driver cair no meio do
                # processamento, recria o driver e reloga em vez de matar a
                # thread do lote inteiro. Esgotar as tentativas so PULA a
                # pessoa, nao propaga.
                max_tentativas_pessoa = 2
                for tentativa in range(1, max_tentativas_pessoa + 1):
                 try:
                    name_company = pessoa['name']
                    id_company = pessoa['id']
                    username = pessoa['username']
                    ie = pessoa['ie']
                    tipo_exec = 'PF'
                    listaParametros = checkParamPadrao(tipo_exec, id_company)

                    '########### DADOS DE ANO E MES DA EXECUÇÃO ###########'
                    anoExec = f'{Ano}'
                    if len(str(Mes)) == 1:
                        mesExec = f'0{Mes}'
                    else:
                        mesExec = f'{Mes}'

                    '########## VERIFICA PASTA TEMPORARIA ##########'
                    nome_empresa = f"{name_company}"
                    pastaArquivos = os.path.join(caminho_pasta, nome_empresa, "RURAL", anoExec, mesExec,
                                                 "Relatórios")
                    if not os.path.exists(pastaArquivos):
                        os.makedirs(pastaArquivos)

                    driver.execute_cdp_cmd('Page.setDownloadBehavior',
                                           {'behavior': 'allow', 'downloadPath': rf'{pastaArquivos}'})

                    '######### EXECUTA ESCOLHAS APOS LOGADO ########'
                    if listaParametros['nfe_saida']:
                        exec_NFE_SAIDA(driver=driver,
                                       nome_thread=nome_thread,
                                       tipo_exec=tipo_exec,
                                       name_company=name_company,
                                       cnpj_cpf=username,
                                       idDoc=ie,
                                       execMes=mesExec,
                                       execAno=anoExec,
                                       pastaArquivos=pastaArquivos)
                    if listaParametros['nfe_entrada']:
                        exec_NFE_ENTRADA(driver=driver,
                                         nome_thread=nome_thread,
                                         tipo_exec=tipo_exec,
                                         name_company=name_company,
                                         cnpj_cpf=username,
                                         idDoc=ie,
                                         execMes=mesExec,
                                         execAno=anoExec,
                                         pastaArquivos=pastaArquivos)

                    if listaParametros['cte_emissor']:
                        exec_CTE_EMISSOR(driver=driver,
                                         nome_thread=nome_thread,
                                         tipo_exec=tipo_exec,
                                         name_company=name_company,
                                         cnpj_cpf=username,
                                         idDoc=ie,
                                         execMes=mesExec,
                                         execAno=anoExec,
                                         pastaArquivos=pastaArquivos)

                    if listaParametros['cte_tomador']:
                        exec_CTE_TOMADOR(driver=driver,
                                         nome_thread=nome_thread,
                                         tipo_exec=tipo_exec,
                                         name_company=name_company,
                                         cnpj_cpf=username,
                                         idDoc=username,
                                         execMes=mesExec,
                                         execAno=anoExec,
                                         pastaArquivos=pastaArquivos)

                    if listaParametros['nfce_emitida']:
                        exec_NFCE(driver=driver,
                                  nome_thread=nome_thread,
                                  name_company=name_company,
                                  cnpj_cpf=username,
                                  ie=ie,
                                  execMes=mesExec,
                                  execAno=anoExec,
                                  pastaArquivos=pastaArquivos)

                    sleep(1)
                    limpar_pasta(pastaArquivos)

                    print(f'Processo Finalizado para: ({id_company}) {name_company}')
                    includeLogData(nome_thread,
                                   f'PROCESSOS - {pessoa["name"]}',
                                   'Processos finalizados para a pessoa...',
                                   'BOT',
                                   'BOT',
                                   'primary-gradient',
                                   'SUCESSO',
                                   'success-gradient')
                    setPercentilProcesso(nome_thread, percentilInicial + percentilPorPessoa)
                    percentilInicial = percentilInicial + percentilPorPessoa
                    break
                 except WebDriverException as e:
                    includeLogData(
                        nome_thread,
                        f'DRIVER CAIU - {pessoa["name"]}',
                        f'Chrome/Driver caiu (tentativa {tentativa}/{max_tentativas_pessoa}). Recriando driver e relogando...',
                        f'{pessoa.get("username", "BOT")}',
                        'RPA',
                        'danger-gradient',
                        'ERRO',
                        'danger-gradient'
                    )
                    try:
                        driver.quit()
                    except Exception:
                        pass
                    if tentativa < max_tentativas_pessoa:
                        driver = IniciarDriver(nome_thread=nome_thread)
                        logado = exec_LOGIN(driver, nome_thread, dadosLogin['login'], dadosLogin['senha'])
                        if not logado:
                            print(f"Nao conseguiu relogar apos driver cair -- pulando {pessoa['name']}.")
                            break
                        continue
                    print(f"Pulando {pessoa['name']} apos {max_tentativas_pessoa} tentativas: {e}")

        '########## ZIPA OS ARQUIVOS PARA DISPONIBILIZAR LINK E REMOVE A PASTA ######'
        try:
            if pasta_tem_arquivos_validos(caminho_pasta):
                shutil.make_archive(caminho_pasta, 'zip', caminho_pasta)
                includeLogData(nome_thread,
                               f'ARQUIVO FINAL',
                               'Arquivo gerado e disponível!',
                               'BOT',
                               'BOT',
                               'primary-gradient',
                               'SUCESSO',
                               'success-gradient')
            else:
                includeLogData(nome_thread,
                               f'ARQUIVO FINAL',
                               'Nenhum arquivo gerado. ZIP não será criado.',
                               'BOT',
                               'BOT',
                               'warning-gradient',
                               'ATENÇÃO',
                               'warning-gradient')
            setPercentilProcesso(nome_thread, 100)
        except Exception as e:
            includeLogData(nome_thread,
                           f'ARQUIVO FINAL',
                           'Erro ao gerar arquivo!',
                           'BOT',
                           'RPA',
                           'primary-gradient',
                           'ERRO',
                           'danger')

    finally:
        '########## FINALIZA O DRIVER APOS REALIZAR O PROCESSO DE TODAS AS EMPRESAS, EM UM UNICO DRIVER #########'
        sleep(3)
        if driver:
            try:
                driver.quit()
            except Exception:
                pass
        try:
            restaurar_rede_pos_sefaz(estado_rede, nome_thread)
        except Exception as e:
            print(f"Erro ao restaurar rede: {e}")


def _shard_execucao():
    """Execucao em paralelo: ONIX_SHARD="k/n" faz este processo cuidar so das empresas com
    id % n == k (cada processo com seu proprio Chrome e seu proprio arquivo de resume).
    Sem a variavel, comportamento normal (todas as empresas)."""
    try:
        k, n = os.environ.get('ONIX_SHARD', '').split('/')
        k, n = int(k), int(n)
        if n > 1 and 0 <= k < n:
            return k, n
    except Exception:
        pass
    return None


def _arquivo_resume_agendamento(idAgendamento):
    shard = _shard_execucao()
    sufixo = f'_s{shard[0]}' if shard else ''
    return os.path.join(root_path, f'_resume_agendamento_{idAgendamento}{sufixo}.json')


def _carregar_empresas_ja_feitas(idAgendamento):
    """Le o progresso salvo de hoje para esse agendamento (se existir e for de hoje).

    Achado em 01/10/2026: sem isso, toda queda (crash, internet, etc.) faz o
    lote reprocessar as 512 empresas do zero -- com a SEFAZ instavel, isso
    faz o agendamento nunca chegar ao fim. Agora cada empresa concluida com
    sucesso fica marcada aqui, e a proxima tentativa pula direto pro que
    falta.
    """
    caminhos = [_arquivo_resume_agendamento(idAgendamento)]
    if _shard_execucao():
        # em paralelo, tambem conta o que a execucao nao-paralela ja tinha feito
        caminhos.append(os.path.join(root_path, f'_resume_agendamento_{idAgendamento}.json'))
    feitas = set()
    for caminho in caminhos:
        try:
            with open(caminho, 'r', encoding='utf-8') as f:
                dados_resume = json.load(f)
            if dados_resume.get('data') == datetime.now().strftime('%Y-%m-%d'):
                feitas |= set(dados_resume.get('done_ids', []))
        except Exception:
            pass
    return feitas


def _marcar_empresa_feita_resume(idAgendamento, id_company, done_ids_cache):
    done_ids_cache.add(id_company)
    caminho = _arquivo_resume_agendamento(idAgendamento)
    try:
        with open(caminho, 'w', encoding='utf-8') as f:
            json.dump({'data': datetime.now().strftime('%Y-%m-%d'),
                       'done_ids': sorted(done_ids_cache)}, f)
    except Exception as e:
        print(f"Nao consegui salvar progresso de resume: {e}")


def _limpar_resume_agendamento(idAgendamento):
    caminho = _arquivo_resume_agendamento(idAgendamento)
    try:
        if os.path.exists(caminho):
            os.remove(caminho)
    except Exception:
        pass


def _registrar_falha_parcial_documento(idAgendamento, id_company, name_company, tipo_documento):
    """Registra que um documento especifico de uma empresa nao foi conseguido
    mesmo apos esgotar os retries (ex: CTe Emissor deu timeout de download).

    A empresa ainda conta como "feita" pro resume geral (os outros documentos
    dela podem ter dado certo), mas essa lista permite no futuro reprocessar
    só o que faltou, em vez de reprocessar a empresa inteira ou simplesmente
    perder esse dado.
    """
    if idAgendamento is None or id_company is None:
        return
    caminho = os.path.join(root_path, f'_falhas_parciais_agendamento_{idAgendamento}.json')
    registro = {'data': datetime.now().strftime('%Y-%m-%d'), 'falhas': []}
    try:
        with open(caminho, 'r', encoding='utf-8') as f:
            existente = json.load(f)
        if existente.get('data') == registro['data']:
            registro = existente
    except Exception:
        pass
    registro['falhas'].append({
        'id_company': id_company,
        'name_company': name_company,
        'tipo_documento': tipo_documento,
        'hora': datetime.now().strftime('%H:%M:%S'),
    })
    try:
        with open(caminho, 'w', encoding='utf-8') as f:
            json.dump(registro, f, ensure_ascii=False)
    except Exception as e:
        print(f"Nao consegui salvar falha parcial: {e}")


def MainExecution_Agendamentos(idAgendamento, idEstado):
    with app.app_context():
        dadosAgendamento = AgendamentosRPA.query.filter_by(id=idAgendamento).first()
        dadosAgendamento.status = 'Em Execução'
        db.session.commit()

        if dadosAgendamento.tipo_pessoa_agendamento == 'PJ':
            uf = UF.query.filter_by(id=idEstado).first()
            DPbd = (PessoaJuridica.query
                    .join(City)
                    .options(joinedload(PessoaJuridica.city))
                    .filter(PessoaJuridica.id_empresa == dadosAgendamento.id_empresa,
                            PessoaJuridica.active_mensal == True,
                            PessoaJuridica.active == True)
                    .filter(City.uf == uf.uf)
                    .all())
        elif dadosAgendamento.tipo_pessoa_agendamento == 'PF':
            uf = UF.query.filter_by(id=idEstado).first()
            DPbd = (PessoaFisica.query
                    .join(City)
                    .options(joinedload(PessoaFisica.city))
                    .filter(PessoaFisica.id_empresa == dadosAgendamento.id_empresa,
                            PessoaFisica.active_mensal == True,
                            PessoaFisica.active == True)
                    .filter(City.uf == uf.uf)
                    .all())

        ParametrosAgendamento: list[Any] = []
        for i in dadosAgendamento.processos_inclusos[1:-1].split('", "'):
            ParametrosAgendamento.append(i.replace('"', ''))

        listaPessoas = []
        for pessoa in DPbd:
            listaPessoas.append(pessoa.id)
        EmpresaExec = dadosAgendamento.id_empresa
        DataExecucao = datetime.now()

        if dadosAgendamento.in_comp_atual:
            MesExecucao = DataExecucao.month
            AnoExecucao = DataExecucao.year
        else:
            if DataExecucao.month == 1:
                MesExecucao = 12
                AnoExecucao = DataExecucao.year - 1
            else:
                MesExecucao = DataExecucao.month - 1
                AnoExecucao = DataExecucao.year

        thread_atual = threading.current_thread()
        nome_thread = thread_atual.name
        caminho_pasta = os.path.join(root_path, fr'OnixWeb\rpautomation\transactionFiles\{nome_thread}')

        dados = []
        desc = ''

        if dadosAgendamento.tipo_pessoa_agendamento == 'PJ':
            dados = dadosPessoasPJ(listaPessoas, EmpresaExec)
            desc = 'pessoa jurídica'
        elif dadosAgendamento.tipo_pessoa_agendamento == 'PF':
            dados = dadosPessoasPF(listaPessoas, EmpresaExec)
            desc = 'pessoa física'

        total_empresas_agendamento = len(dados)
        empresas_ja_feitas = _carregar_empresas_ja_feitas(idAgendamento)
        if empresas_ja_feitas:
            dados = [p for p in dados if p['id'] not in empresas_ja_feitas]
            print(f"Retomando Agendamento {idAgendamento}: {len(empresas_ja_feitas)} ja feitas hoje, "
                  f"{len(dados)} restantes de {total_empresas_agendamento}.")

        shard = _shard_execucao()
        if shard:
            dados = [p for p in dados if p['id'] % shard[1] == shard[0]]
            print(f"Shard {shard[0]}/{shard[1]}: {len(dados)} empresas para este processo.")

        listaLen = len(listaPessoas)
        percentilProcesso = 80
        percentilPorPessoa = int(percentilProcesso / listaLen) if listaLen else 0
        percentilInicial = 5
        setPercentilProcesso(nome_thread, percentilInicial)

        estado_rede = {}
        driver = None
        try:
            estado_rede = preparar_rede_para_sefaz(nome_thread)
            '########## INICIA O DRIVER E CONFIGURA PARA EXECUÇÃO UNICA ##########'
            driver = IniciarDriver(nome_thread=nome_thread)
            '########## REALIZA O LOGIN UNICO SEFAZ ###########'
            dadosLogin = dadosLoginSefaz(EmpresaExec)
            logado = exec_LOGIN(driver, nome_thread, dadosLogin['login'], dadosLogin['senha'])

            if logado:
                counter = len(empresas_ja_feitas)
                print(f'Total empresas: {total_empresas_agendamento} - Agendamento {dadosAgendamento.id} - Thread: {nome_thread}')
                for pessoa in dados:

                    includeLogData(nome_thread,
                                   f'PROCESSOS - {pessoa["name"]}',
                                   f'Iniciando processos para a {desc}...',
                                   'BOT',
                                   'BOT',
                                   'primary-gradient',
                                   'SUCESSO',
                                   'success-gradient')

                    name_company = pessoa['name']
                    id_company = pessoa['id']
                    username = pessoa['username']
                    ie = pessoa['ie']

                    listaParametros = []
                    if dadosAgendamento.tipo_pessoa_agendamento == 'PJ':
                        tipo_exec = 'PJ'
                        listaParametros = checkParamPadrao('PJ', id_company)
                    elif dadosAgendamento.tipo_pessoa_agendamento == 'PF':
                        tipo_exec = 'PF'
                        listaParametros = checkParamPadrao('PF', id_company)

                    '########### DADOS DE ANO E MES DA EXECUÇÃO ###########'
                    anoExec = f'{AnoExecucao}'
                    if len(str(MesExecucao)) == 1:
                        mesExec = f'0{MesExecucao}'
                    else:
                        mesExec = f'{MesExecucao}'

                    '########## VERIFICA PASTA TEMPORARIA ##########'
                    if dadosAgendamento.tipo_pessoa_agendamento == 'PJ':
                        nome_empresa = f"{name_company}"
                    elif dadosAgendamento.tipo_pessoa_agendamento == 'PF':
                        nome_empresa = f"{name_company}"

                    if dadosAgendamento.tipo_pessoa_agendamento == 'PF':
                        pastaArquivos = os.path.join(caminho_pasta, nome_empresa, "RURAL", anoExec, mesExec,
                                                     "Relatórios")
                    else:
                        pastaArquivos = os.path.join(caminho_pasta, nome_empresa, "FISCAL PJ", anoExec, mesExec,
                                                     "Relatórios")

                    try:
                        os.makedirs(pastaArquivos, exist_ok=True)
                        print(f"✅ Estrutura de pastas criada: {pastaArquivos}")
                    except Exception as e:
                        print(f"❌ Erro ao criar estrutura de pastas: {str(e)}")
                        raise

                    driver.execute_cdp_cmd('Page.setDownloadBehavior',
                                           {'behavior': 'allow', 'downloadPath': rf'{pastaArquivos}'})

                    '######### EXECUTA ESCOLHAS APOS LOGADO ########'
                    empresa_ok = True
                    try:
                        if listaParametros['nfe_saida'] and 'sefaz_nfe_saida' in ParametrosAgendamento:
                            exec_NFE_SAIDA(driver=driver,
                                           nome_thread=nome_thread,
                                           tipo_exec=tipo_exec,
                                           name_company=name_company,
                                           cnpj_cpf=username,
                                           idDoc=username if dadosAgendamento.tipo_pessoa_agendamento == 'PJ' else ie,
                                           execMes=mesExec,
                                           execAno=anoExec,
                                           pastaArquivos=pastaArquivos)
                        if listaParametros['nfe_entrada'] and 'sefaz_nfe_entrada' in ParametrosAgendamento:
                            exec_NFE_ENTRADA(driver=driver,
                                             nome_thread=nome_thread,
                                             tipo_exec=tipo_exec,
                                             name_company=name_company,
                                             cnpj_cpf=username,
                                             idDoc=username if dadosAgendamento.tipo_pessoa_agendamento == 'PJ' else ie,
                                             execMes=mesExec,
                                             execAno=anoExec,
                                             pastaArquivos=pastaArquivos)

                        if listaParametros['cte_emissor'] and 'sefaz_cte_emitido' in ParametrosAgendamento:
                            exec_CTE_EMISSOR(driver=driver,
                                             nome_thread=nome_thread,
                                             tipo_exec=tipo_exec,
                                             name_company=name_company,
                                             cnpj_cpf=username,
                                             idDoc=username if dadosAgendamento.tipo_pessoa_agendamento == 'PJ' else ie,
                                             execMes=mesExec,
                                             execAno=anoExec,
                                             pastaArquivos=pastaArquivos,
                                             idAgendamento=idAgendamento,
                                             id_company=id_company)

                        if listaParametros['cte_tomador'] and 'sefaz_cte_tomado' in ParametrosAgendamento:
                            exec_CTE_TOMADOR(driver=driver,
                                             nome_thread=nome_thread,
                                             tipo_exec=tipo_exec,
                                             name_company=name_company,
                                             cnpj_cpf=username,
                                             idDoc=username,
                                             execMes=mesExec,
                                             execAno=anoExec,
                                             pastaArquivos=pastaArquivos,
                                             idAgendamento=idAgendamento,
                                             id_company=id_company)

                        if listaParametros['nfce_emitida'] and 'sefaz_nfce' in ParametrosAgendamento:
                             exec_NFCE(driver=driver,
                                       nome_thread=nome_thread,
                                       name_company=name_company,
                                       cnpj_cpf=username,
                                       ie=ie,
                                       execMes=mesExec,
                                       execAno=anoExec,
                                       pastaArquivos=pastaArquivos)

                    except Exception as e_emp:
                        # erro numa empresa nao derruba o lote (cada queda = novo Chrome + novo login,
                        # o que contribuiu para o bloqueio da SEFAZ em 01/12/2026). So re-lanca se o
                        # navegador morreu; a empresa fica sem marca de 'feita' para ser refeita depois.
                        try:
                            driver.current_url
                        except Exception:
                            raise e_emp
                        empresa_ok = False
                        globals()['_houve_falha_empresa'] = True
                        print(f'ERRO na empresa {id_company} - {name_company}: {str(e_emp)[:200]} -- seguindo para a proxima.')
                        includeLogData(nome_thread, f'PROCESSOS - {pessoa["name"]}',
                                       f'Erro nesta empresa, seguindo para a proxima: {str(e_emp)[:120]}',
                                       'BOT', 'BOT', 'primary-gradient', 'ERRO', 'danger-gradient')
                        try:
                            driver.switch_to.default_content()
                        except Exception:
                            pass

                    sleep(1)
                    limpar_pasta(pastaArquivos)
                    includeLogData(nome_thread,
                                   f'PROCESSOS - {pessoa["name"]}',
                                   f'Processos finalizados para a {desc}...',
                                   'BOT',
                                   'BOT',
                                   'primary-gradient',
                                   'SUCESSO',
                                   'success-gradient')
                    setPercentilProcesso(nome_thread, percentilInicial + percentilPorPessoa)
                    percentilInicial = percentilInicial + percentilPorPessoa

                    counter += 1
                    if empresa_ok:
                        _marcar_empresa_feita_resume(idAgendamento, id_company, empresas_ja_feitas)
                    print(
                        f'Finalizado: {counter}/{total_empresas_agendamento} - AgendamentoID {dadosAgendamento.id} - Thread: fetchlog-{nome_thread} - Pessoa: ({id_company}) {name_company}')

                    '######### ZIPA PASTA ESPECIFICA E ENVIA #############'

                    caminhoZip = os.path.join(caminho_pasta, nome_empresa)

                    try:
                        if pasta_tem_arquivos_validos(caminhoZip):
                            shutil.make_archive(caminhoZip, 'zip', caminhoZip)
                            includeLogData(nome_thread,
                                           f'ARQUIVO ZIP EMPRESA',
                                           'Arquivo gerado e disponível!',
                                           'BOT',
                                           'BOT',
                                           'primary-gradient',
                                           'SUCESSO',
                                           'success-gradient')
                            
                            tipo_envio = 'zip'

                            if tipo_envio == 'receiver':
                                '### ENVIA OS ARQUIVOS PARA O SERVIDOR BASE TIPO PESSOA'
                                DadosEmpresaEnvio = Empresas.query.filter_by(id=dadosAgendamento.id_empresa).first()
                                if DadosEmpresaEnvio.autorizado_schedule:
                                    pathEnvio = fr"{dadosAgendamento.path_receiver}\{nome_empresa}"
                                    receiver_ip = DadosEmpresaEnvio.receiver_ip
                                    receiver_ip_secondary = DadosEmpresaEnvio.receiver_ip_secondary
                                    receiver_port = DadosEmpresaEnvio.receiver_port
                                    zipData = os.path.join(fr"{caminhoZip}.zip")

                                    print('Iniciando envio para:')
                                    print(f'IP Primario: {receiver_ip}')
                                    print(f'IP Secundario: {receiver_ip_secondary}')
                                    print(f'Porta: {receiver_port}')
                                    print(f'zipDataPath: {zipData}')
                                    print(f'ReceiverPath: {pathEnvio}')
                                    SendRPAData(dadosAgendamento.id, zipData, receiver_ip, receiver_ip_secondary, receiver_port, pathEnvio)

                                    print('Envio Finalizado!')

                            elif tipo_envio == 'zip':
                                '### EXTRAI ARQUIVOS NO SERVIDOR BASE TIPO PESSOA'
                                pathEnvio = os.path.join(dadosAgendamento.path_receiver, nome_empresa)
                                zipData = os.path.join(fr"{caminhoZip}.zip")
                                with zipfile.ZipFile(zipData, 'r') as zip_ref:
                                    zip_ref.extractall(pathEnvio)
                        else:
                            includeLogData(nome_thread,
                                           f'ARQUIVO ZIP EMPRESA',
                                           'Nenhum arquivo gerado para zipar.',
                                           'BOT',
                                           'BOT',
                                           'warning-gradient',
                                           'ATENÇÃO',
                                           'warning-gradient')
                        setPercentilProcesso(nome_thread, 100)
                    except Exception as e:
                        print(f"Ocorreu um erro ao zipar a pasta: {e}")
                        includeLogData(nome_thread,
                                       f'ARQUIVO ZIP EMPRESA',
                                       'Erro ao gerar arquivo!',
                                       'BOT',
                                       'RPA',
                                       'primary-gradient',
                                       'ERRO',
                                       'danger-gradient')

            dadosAgendamento = AgendamentosRPA.query.filter_by(id=idAgendamento).first()
            if dadosAgendamento.in_repeat:
                dadosAgendamento.status = 'Aguardando Próxima Execução'
            else:
                dadosAgendamento.status = 'Execução Finalizada'
            db.session.commit()
            if logado and not globals().get('_houve_falha_empresa'):
                # so apaga o progresso se o login funcionou e o lote rodou ate o fim; login que
                # falha nao pode zerar o que ja foi feito (aconteceu em 02/11/2026)
                _limpar_resume_agendamento(idAgendamento)

            print(f'Finalizou Execução do item agendado. (ID:{dadosAgendamento.id})')
            sleep(5)
            print('Iniciando envio dos arquivos do agendamento.')
            sleep(5)

        except Exception as e:
            # Achado ao vivo em 30/09/2026: esse try nunca teve um except --
            # se o Chrome/chromedriver caisse no meio do loop de pessoas
            # (WebDriverException "invalid session id", ja visto em
            # producao no agendamento de 01/07/2026), a excecao propagava
            # direto pra fora da thread (so o finally rodava), matando a
            # execucao em silencio e deixando o status preso em
            # "Em Execucao" pra sempre -- o agendamento nunca mais disparava
            # de novo do jeito esperado. Agora pelo menos loga o erro e
            # devolve o status pra um estado nao-travado, mesmo que essa
            # rodada especifica tenha ficado incompleta.
            print(f"Erro fatal no Agendamento {idAgendamento}: {e}")
            try:
                includeLogData(nome_thread,
                               'AGENDAMENTO - ERRO FATAL',
                               f'Execucao interrompida por erro: {e}. Pessoas processadas ate aqui ficam registradas, o restante fica pra proxima execucao.',
                               'BOT', 'RPA', 'primary-gradient', 'ERRO', 'danger-gradient')
            except Exception:
                pass
            try:
                dadosAgendamento = AgendamentosRPA.query.filter_by(id=idAgendamento).first()
                dadosAgendamento.status = 'Aguardando Próxima Execução'
                db.session.commit()
            except Exception as e_status:
                print(f"Nao consegui atualizar status do agendamento apos erro: {e_status}")

        finally:
            if driver:
                try:
                    driver.quit()
                except Exception:
                    pass
            try:
                restaurar_rede_pos_sefaz(estado_rede, nome_thread)
            except Exception as e:
                print(f"Erro ao restaurar rede: {e}")


def dadosPessoasPF(listaPessoas, EmpresaExec):
    with app.app_context():
        dadospessoas = []

        for id_pessoa in listaPessoas:
            DPbd = PessoaFisica.query.options(joinedload(PessoaFisica.city)).filter_by(id_empresa=EmpresaExec,
                                                                                       id=id_pessoa).first()
            dadospessoas.append(
                {
                    "name": DPbd.name,
                    "id": DPbd.id,
                    "username": DPbd.cnpj_cpf,
                    "ie": DPbd.ie,
                    "password": DPbd.password,
                    "cidade": DPbd.city.name,
                }
            )
    return dadospessoas


def dadosPessoasPJ(listaPessoas, EmpresaExec):
    with app.app_context():
        dadospessoas = []

        for id_pessoa in listaPessoas:
            DPbd = PessoaJuridica.query.options(joinedload(PessoaJuridica.city)).filter_by(id_empresa=EmpresaExec,
                                                                                           id=id_pessoa).first()
            dadospessoas.append(
                {
                    "name": DPbd.name,
                    "id": DPbd.id,
                    "username": DPbd.cnpj_cpf,
                    "ie": DPbd.ie,
                    "password": DPbd.password,
                    "cidade": DPbd.city.name,
                }
            )
    return dadospessoas


def click_element_cdp(driver, element):
    """Executa um clique nativo do mouse via CDP (isTrusted = True)."""
    # Scroll the element into view
    driver.execute_script("arguments[0].scrollIntoView({block: 'center'});", element)
    sleep(0.3)
    
    # Get element position relative to viewport
    rect = driver.execute_script("""
        var rect = arguments[0].getBoundingClientRect();
        return {
            x: rect.left + rect.width / 2,
            y: rect.top + rect.height / 2
        };
    """, element)
    
    x = int(rect['x'])
    y = int(rect['y'])
    
    # Move mouse to position
    driver.execute_cdp_cmd("Input.dispatchMouseEvent", {
        "type": "mouseMoved",
        "x": x,
        "y": y
    })
    sleep(0.1)
    
    # Mouse press
    driver.execute_cdp_cmd("Input.dispatchMouseEvent", {
        "type": "mousePressed",
        "button": "left",
        "clickCount": 1,
        "x": x,
        "y": y
    })
    sleep(0.1)
    
    # Mouse release
    driver.execute_cdp_cmd("Input.dispatchMouseEvent", {
        "type": "mouseReleased",
        "button": "left",
        "clickCount": 1,
        "x": x,
        "y": y
    })
    sleep(0.1)


def _aguardar_rect_estavel(driver, element, tentativas=10, intervalo=0.15):
    """Espera a posição/tamanho do elemento parar de mudar entre leituras
    consecutivas antes de clicar. Painéis do PrimeFaces (ex: o dropdown
    "Tipo de Usuário") continuam existindo no DOM e passando no
    element_to_be_clickable do Selenium enquanto ainda estão
    animando/sendo posicionados pelo JS -- click_element_cdp calcula a
    coordenada uma única vez (getBoundingClientRect no instante do
    clique), então clicar durante essa janela erra o alvo. Confirmado ao
    vivo em 01/09/2026: o clique na opção "Contabilista" falhou de forma
    idêntica em 4/4 tentativas (sem essa espera), sempre com erro sem
    mensagem útil do chromedriver. Retorna o último rect lido mesmo se não
    estabilizou dentro das tentativas -- ainda assim é a leitura mais
    recente disponível."""
    anterior = None
    rect = None
    for _ in range(tentativas):
        rect = driver.execute_script(
            """
            var r = arguments[0].getBoundingClientRect();
            return {x: r.left + r.width / 2, y: r.top + r.height / 2, w: r.width, h: r.height};
            """,
            element,
        )
        if anterior is not None and rect == anterior and rect['w'] > 0 and rect['h'] > 0:
            return rect
        anterior = rect
        sleep(intervalo)
    return rect


def obter_versao_chrome() -> str:
 # Remove chamadas ao subprocess para evitar UnicodeDecodeError no Windows
 return "Ignorado para evitar erros de terminal"


def obter_versao_chromedriver() -> str:
 # Remove chamadas ao subprocess para evitar UnicodeDecodeError no Windows
 return "Ignorado para evitar erros de terminal"


def IniciarDriver(nome_thread=None, usar_extensao=False):
 import tempfile
 import uuid
 import shutil as _shutil

 chrome_driver_path = os.path.join(
  root_path,
  r"OnixWeb\rpautomation\dependencias\chromedriver\chromedriver.exe"
 )

 if not os.path.exists(chrome_driver_path):
  raise FileNotFoundError(f"ChromeDriver não encontrado em: {chrome_driver_path}")

 safe_thread = re.sub(r"[^a-zA-Z0-9_-]", "_", str(nome_thread or "BOT"))

 debug_dir = os.path.join(root_path, "debug_sefaz")
 os.makedirs(debug_dir, exist_ok=True)

 log_path = os.path.join(
  debug_dir,
  f"chromedriver_{safe_thread}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.log"
 )

 perfil_chrome = os.path.join(
  tempfile.gettempdir(),
  f"onix_sefaz_profile_{safe_thread}_{uuid.uuid4().hex}"
 )
 os.makedirs(perfil_chrome, exist_ok=True)

 service = Service(
  executable_path=chrome_driver_path,
  log_output=log_path
 )

 chrome_options = Options()

 chrome_options.add_argument("--start-maximized")
 chrome_options.add_argument("--no-first-run")
 chrome_options.add_argument("--no-default-browser-check")
 chrome_options.add_argument("--disable-popup-blocking")
 chrome_options.add_argument("--disable-notifications")

 # Perfil isolado por thread/execução
 chrome_options.add_argument(f"--user-data-dir={perfil_chrome}")

 # Estabilidade
 chrome_options.add_argument("--remote-debugging-port=0")
 chrome_options.add_argument("--disable-dev-shm-usage")
 chrome_options.add_argument("--disable-gpu")

 # Reduz serviços Google em background
 chrome_options.add_argument("--disable-background-networking")
 chrome_options.add_argument("--disable-sync")
 chrome_options.add_argument("--disable-component-update")
 chrome_options.add_argument("--disable-default-apps")

 # Automação
 chrome_options.add_argument("--disable-blink-features=AutomationControlled")
 chrome_options.add_experimental_option("excludeSwitches", ["enable-automation", "enable-logging"])
 chrome_options.add_experimental_option("useAutomationExtension", False)

 if usar_extensao:
  chrome_extension_path = os.path.join(
   root_path,
   "OnixWeb",
   "rpautomation",
   "dependencias",
   "chrome_extension"
  )
  if os.path.exists(chrome_extension_path):
   chrome_options.add_argument(f"--load-extension={chrome_extension_path}")
  else:
   print(f"Caminho da extensao nao encontrado: {chrome_extension_path}")
 else:
  chrome_options.add_argument("--disable-extensions")

 prefs = {
  "plugins.always_open_pdf_externally": True,
  "credentials_enable_service": False,
  "download.prompt_for_download": False,
  "download.directory_upgrade": True,
  "profile.password_manager_enabled": False,
  "safebrowsing.enabled": True
 }
 chrome_options.add_experimental_option("prefs", prefs)

 try:
  driver = webdriver.Chrome(service=service, options=chrome_options)
 except WebDriverException as e:
  print(f"Erro ao iniciar Chrome. Veja o log do ChromeDriver em: {log_path}")
  try:
   _shutil.rmtree(perfil_chrome, ignore_errors=True)
  except Exception:
   pass
  raise

 try:
  stealth(
   driver,
   languages=["pt-BR", "pt"],
   vendor="Google Inc.",
   platform="Win32",
   webgl_vendor="Intel Inc.",
   renderer="Intel Iris OpenGL Engine",
   fix_hairline=True,
  )
 except Exception as e:
  print(f"Falha ao aplicar stealth, seguindo mesmo assim: {e}")

 try:
  driver.set_page_load_timeout(60)
  driver.set_script_timeout(60)
 except Exception:
  pass

 return driver


_stop_watcher = False

def find_chrome_hwnds():
    hwnd_list = []
    import ctypes
    EnumWindows = ctypes.windll.user32.EnumWindows
    EnumWindowsProc = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_int, ctypes.c_int)
    GetWindowText = ctypes.windll.user32.GetWindowTextW
    GetWindowTextLength = ctypes.windll.user32.GetWindowTextLengthW
    IsWindowVisible = ctypes.windll.user32.IsWindowVisible

    def foreach_window(hwnd, lParam):
        if IsWindowVisible(hwnd):
            buff = ctypes.create_unicode_buffer(256)
            ctypes.windll.user32.GetClassNameW(hwnd, buff, 256)
            class_name = buff.value
            if class_name == "Chrome_WidgetWin_1":
                length = GetWindowTextLength(hwnd)
                title_buff = ctypes.create_unicode_buffer(length + 1)
                GetWindowText(hwnd, title_buff, length + 1)
                title = title_buff.value
                if title:
                    hwnd_list.append(hwnd)
        return True
    EnumWindows(EnumWindowsProc(foreach_window), 0)
    return hwnd_list


def auto_press_enter_on_chrome_watcher(nome_thread=None):
    """Loop em segundo plano que ativa o Chrome e envia ENTER para selecionar o certificado digital."""
    global _stop_watcher
    print(f"[{nome_thread or 'BOT'}] Watcher de Certificado Digital iniciado em segundo plano...")
    import time
    import ctypes
    
    # Aguarda o navegador abrir e iniciar a conexão TLS
    time.sleep(4.0)
    
    KEYEVENTF_KEYUP = 0x0002
    VK_RETURN = 0x0D
    
    attempts = 0
    while not _stop_watcher and attempts < 10:
        attempts += 1
        try:
            hwnds = find_chrome_hwnds()
            if hwnds:
                for hwnd in hwnds:
                    # Traz o Chrome para o primeiro plano
                    ctypes.windll.user32.SetForegroundWindow(hwnd)
                    time.sleep(0.5)
                    # Envia ENTER
                    ctypes.windll.user32.keybd_event(VK_RETURN, 0, 0, 0)
                    time.sleep(0.1)
                    ctypes.windll.user32.keybd_event(VK_RETURN, 0, KEYEVENTF_KEYUP, 0)
        except Exception as e:
            print(f"Erro no watcher de certificado: {e}")
        time.sleep(3.0)
    print(f"[{nome_thread or 'BOT'}] Watcher de Certificado Digital finalizado.")


def _achar_pid_chrome_da_sessao(driver):
    """Acha o PID do processo chrome.exe (não chromedriver.exe) que essa
    sessão específica do Selenium controla -- necessário pra rodar
    múltiplas instâncias de exec_LOGIN_CERTIFICADO em paralelo sem uma
    roubar o diálogo de certificado da outra (o Chrome é filho direto do
    processo chromedriver, então dá pra achar por parentesco). Retorna
    None se não conseguir determinar -- nesse caso o watcher cai de volta
    pro comportamento antigo (olha qualquer janela do Chrome no PC, só
    seguro com uma execução por vez)."""
    try:
        chromedriver_pid = driver.service.process.pid
    except Exception:
        return None
    try:
        out = subprocess.run(
            ["wmic", "process", "where", f"ParentProcessId={chromedriver_pid}", "get", "ProcessId,Name"],
            capture_output=True, text=True, timeout=5,
        ).stdout
        for linha in out.splitlines():
            linha = linha.strip()
            if linha.lower().startswith("chrome.exe"):
                partes = linha.split()
                if len(partes) >= 2 and partes[-1].isdigit():
                    return int(partes[-1])
    except Exception:
        pass
    return None


def selecionar_certificado_via_uia(nome_thread=None, certificate_display_name=None, timeout_seconds=50.0, driver=None):
    """Usa UI Automation (pywinauto) pra achar o diálogo nativo do Windows
    "Selecione um certificado" (aberto pelo Chrome fora do DOM/processo do
    Chromium no login por certificado da SEFAZ) e clicar especificamente na
    linha (`DataItem` de um `DataGrid`) cujo texto contém
    `certificate_display_name` -- diferente de auto_press_enter_on_chrome_watcher
    acima, não depende de qual item o Windows destaca por padrão, então
    escolhe o certificado certo mesmo com mais de um na loja.

    Porte de docs/patchright-certificate-handling-validated-2026-08-24.py
    (Zaya-bot), estratégia "uia_click", validada ao vivo contra o SEFAZ
    real em 24/08/2026 (máquina com 3 certificados na loja).

    `driver`, se informado, restringe a busca só à janela do Chrome que
    essa sessão específica controla (via PID) -- necessário pra rodar
    mais de um lote do SEFAZ em paralelo sem uma sessão clicar o
    certificado que era pra outra, o que deixaria a outra travada pra
    sempre esperando um diálogo que já sumiu. Sem `driver`, cai no
    comportamento antigo (qualquer janela do Chrome), só seguro com uma
    execução por vez.
    """
    global _stop_watcher
    import time
    import random

    certificate_display_name = certificate_display_name or CERTIFICADO_DIGITAL_NOME

    try:
        from pywinauto import Desktop
    except ImportError:
        print(
            f"[{nome_thread or 'BOT'}] pywinauto não instalado -- seleção de "
            "certificado via UI Automation indisponível (pip install pywinauto)."
        )
        return

    pid_chrome_alvo = _achar_pid_chrome_da_sessao(driver) if driver is not None else None
    if pid_chrome_alvo:
        print(f"[{nome_thread or 'BOT'}] Watcher restrito ao Chrome PID {pid_chrome_alvo} (seguro em paralelo).")
    else:
        print(f"[{nome_thread or 'BOT'}] Aviso: não isolei o PID do Chrome -- watcher olha qualquer janela (só rode uma execução de certificado por vez).")

    # Espera inicial antes de sair procurando o diálogo -- igual
    # auto_press_enter_on_chrome_watcher (sleep(4.0) fixo) fazia, mas
    # perdida no port pra uia_click. Confirmado ao vivo em 01/09/2026
    # (observação do usuário assistindo a tela): sem essa espera, o
    # certificado é selecionado rápido demais, antes da página/handshake
    # TLS assentar de verdade -- suspeita real de que isso é o que dispara
    # o "F5 JS challenge" logo depois e deixa a página final sem o
    # formulário esperado (Tipo de Usuário nunca é encontrado).
    time.sleep(random.uniform(3.5, 5.0))

    print(f"[{nome_thread or 'BOT'}] Aguardando diálogo de certificado (UI Automation)...")
    desktop = Desktop(backend='uia')
    deadline = time.time() + timeout_seconds
    while time.time() < deadline and not _stop_watcher:
        try:
            # `desktop.windows(...)` devolve UIAWrapper cru (sem `child_window`);
            # só o objeto de `desktop.window(title=...)` (WindowSpecification,
            # com resolução preguiçosa) tem esse método. Por isso enumera só os
            # títulos aqui e resolve cada um de novo via `desktop.window(...)`.
            janelas_chrome = desktop.windows(class_name='Chrome_WidgetWin_1')
            if pid_chrome_alvo:
                janelas_filtradas = []
                for w in janelas_chrome:
                    try:
                        if w.process_id() == pid_chrome_alvo:
                            janelas_filtradas.append(w)
                    except Exception:
                        continue
                janelas_chrome = janelas_filtradas
            titles = {w.window_text() for w in janelas_chrome}
            for title in titles:
                if not title:
                    continue
                try:
                    dlg = desktop.window(title=title).child_window(
                        title='Selecione um certificado', control_type='Window'
                    )
                    if not dlg.exists(timeout=0.3):
                        continue
                except Exception:
                    continue

                for item in dlg.descendants(control_type='DataItem'):
                    try:
                        text = item.window_text()
                    except Exception:
                        continue
                    if certificate_display_name.lower() not in text.lower():
                        continue
                    # click_input clica na posicao fisica da tela: sem trazer o Chrome pra
                    # frente, outra janela por cima engole o clique (01/12/2026).
                    try:
                        desktop.window(title=title).set_focus()
                        time.sleep(0.5)
                    except Exception as exc:
                        print(f"[{nome_thread or 'BOT'}] Nao trouxe o Chrome pra frente: {exc}")
                    item.click_input()
                    time.sleep(0.3)
                    ok_button = dlg.child_window(title='OK', control_type='Button')
                    if ok_button.exists(timeout=2):
                        ok_button.click_input()
                        print(f"[{nome_thread or 'BOT'}] Certificado '{certificate_display_name}' selecionado via UI Automation.")
                    return
        except Exception as exc:
            print(f"[{nome_thread or 'BOT'}] Erro tentando selecionar certificado via UIA: {exc}")
        time.sleep(0.5)
    print(f"[{nome_thread or 'BOT'}] Diálogo de certificado não apareceu em {timeout_seconds:.0f}s (ou já não era necessário).")


def exec_LOGIN_CERTIFICADO(driver, nome_thread):
    # so um login por certificado por vez no PC inteiro (o dialogo nativo do Windows e unico):
    # em execucao paralela os processos fazem fila neste arquivo de trava.
    import msvcrt
    with open(os.path.join(root_path, '_cert_login.lock'), 'a+b') as trava:
        while True:
            try:
                trava.seek(0)
                msvcrt.locking(trava.fileno(), msvcrt.LK_NBLCK, 1)
                break
            except OSError:
                sleep(2)
        try:
            return _exec_LOGIN_CERTIFICADO_impl(driver, nome_thread)
        finally:
            try:
                trava.seek(0)
                msvcrt.locking(trava.fileno(), msvcrt.LK_UNLCK, 1)
            except OSError:
                pass


def _exec_LOGIN_CERTIFICADO_impl(driver, nome_thread):
    global _stop_watcher
    _stop_watcher = False
    
    includeLogData(nome_thread,
                   f'LOGIN - CERTIFICADO',
                   f'Realizando login via Certificado Digital...',
                   f'BOT',
                   'SEFAZ',
                   'warning-gradient',
                   'ATENÇÃO',
                   'warning-gradient')
                   
    # Inicia o watcher de certificado em segundo plano. uia_click escolhe
    # especificamente a linha do certificado CERTIFICADO_DIGITAL_NOME no
    # diálogo nativo do Windows via UI Automation, em vez de confiar em
    # qual item o Windows destaca por padrão (auto_press_enter_on_chrome_watcher,
    # mantida acima, só funciona sem ambiguidade com um único certificado
    # na loja -- nesta máquina há mais de um).
    watcher_thread = threading.Thread(
        target=selecionar_certificado_via_uia,
        args=(nome_thread, CERTIFICADO_DIGITAL_NOME),
        kwargs={"driver": driver},
        daemon=True,
    )
    watcher_thread.start()
    
    url = "https://www.sefaz.mt.gov.br/acesso/pages/login-certificado/login-certificado.xhtml"
    logado = False
    import random
    
    try:
        if not abrir_url_sefaz(driver, url, nome_thread, tentativas=3, timeout=45):
            print("Erro ao carregar pagina de login por certificado da SEFAZ.")
            return False
            
        # Espera um respiro para a handshake completar
        sleep(2.0)
        
        if pagina_tem_erro_conexao(driver):
            print("Erro de conexao na pagina de certificado.")
            return False
            
        # Retry do login em si (além do retry de clique em "Tipo de Usuário"
        # abaixo). A própria página de certificado da SEFAZ documenta, num
        # comentário no HTML dela (visto ao vivo 14/09/2026), um sintoma de
        # "tela travada": com múltiplos pods, o POST do login pode cair num
        # pod diferente do que gerou a página, e a resposta volta pra essa
        # mesma tela de identificação sem nenhuma mensagem de erro. A SEFAZ
        # diz ter mitigado isso com view stateless (transient=true) -- mas
        # reproduzido 3/3 vezes ao vivo hoje (14/09/2026), mesmo com o
        # certificado selecionado certinho via UI Automation. Um reload
        # completo da URL (novo GET, chance de cair em outro pod do load
        # balancer) e nova tentativa resolve na prática. Não precisa reagir
        # o watcher de certificado no reload: o Chrome não pede certificado
        # de novo pra mesma origem dentro da mesma sessão/aba.
        max_tentativas_login = 3
        for tentativa_login in range(1, max_tentativas_login + 1):
            if tentativa_login > 1:
                print(
                    f"Tela travada apos login certificado (tentativa {tentativa_login - 1}/"
                    f"{max_tentativas_login}) -- recarregando pagina e tentando de novo..."
                )
                if not abrir_url_sefaz(driver, url, nome_thread, tentativas=3, timeout=45):
                    print("Erro ao recarregar pagina de login por certificado da SEFAZ.")
                    continue
                sleep(2.0)
                if pagina_tem_erro_conexao(driver):
                    print("Erro de conexao na pagina de certificado.")
                    continue

            # Selecionar Tipo de Usuário "Contabilista" -- com retry. Um clique
            # aqui pode falhar logo depois de um F5 JS challenge (ver
            # abrir_url_sefaz acima): a referência do elemento fica fora de
            # sincronia com a página (dropdown ainda animando, DOM re-renderizado
            # pelo JSF) -- confirmado ao vivo em 01/09/2026, o clique na opção
            # falhou com stacktrace sem mensagem útil e deixou o dropdown aberto
            # sem nada selecionado. Re-localiza os elementos do zero a cada
            # tentativa em vez de reusar referência potencialmente obsoleta, e
            # fecha o dropdown (ESC) antes de tentar de novo.
            tipo_usuario_ok = False
            ultimo_erro_tipo_usuario = None
            for tentativa_tipo in range(1, 4):
                etapa = "início"
                try:
                    # Seletor por SUFIXO, não por prefixo fixo -- o prefixo do
                    # form JSF (era "j_idt34:") muda entre cargas da página
                    # (confirmado ao vivo 01/09/2026: a mesma página, com o
                    # form certinho na tela, não tinha esse id -- é exatamente
                    # o que já tinha sido descoberto e corrigido no Zaya-bot,
                    # ver docs/sefaz-mt-validated-2026-08-24/login.py:38-42,
                    # nunca portado de volta pro Onix).
                    etapa = "aguardar select_label clicável"
                    select_label = WebDriverWait(driver, 10).until(
                        EC.element_to_be_clickable((By.CSS_SELECTOR, "[id$=':selectTipoUsuario_label']"))
                    )
                    etapa = "clicar select_label"
                    click_element_cdp(driver, select_label)
                    sleep(random.uniform(0.5, 1.0))

                    etapa = "aguardar select_option clicável"
                    select_option = WebDriverWait(driver, 5).until(
                        EC.element_to_be_clickable((By.CSS_SELECTOR, "[id$=':selectTipoUsuario_1']"))
                    )
                    etapa = "aguardar rect estável de select_option"
                    _aguardar_rect_estavel(driver, select_option)
                    etapa = "clicar select_option (CDP)"
                    try:
                        click_element_cdp(driver, select_option)
                    except Exception:
                        # Fallback pro clique nativo do Selenium -- se o CDP
                        # ainda assim errar o alvo (painel do PrimeFaces
                        # instável), o .click() do próprio elemento localizado
                        # de novo agora (pós-espera de estabilidade) é uma
                        # segunda chance independente do cálculo manual de
                        # coordenadas.
                        etapa = "clicar select_option (fallback nativo)"
                        select_option.click()
                    sleep(random.uniform(1.0, 2.0))
                    tipo_usuario_ok = True
                    break
                except Exception as e:
                    ultimo_erro_tipo_usuario = e
                    # Diagnóstico -- as tentativas anteriores (retry simples,
                    # depois espera de estabilidade + fallback nativo) falharam
                    # de forma idêntica, sinal de que o problema pode não ser
                    # no clique em si, e sim na página inteira (ex: ainda
                    # navegando/recarregando por causa do F5 JS challenge
                    # logo antes). etapa/tipo/url/readyState dizem onde
                    # exatamente parou e se a página estava estável.
                    try:
                        url_atual = driver.current_url
                    except Exception:
                        url_atual = "?"
                    try:
                        ready_state = driver.execute_script("return document.readyState")
                    except Exception:
                        ready_state = "?"
                    print(
                        f"Tentativa {tentativa_tipo}/3 de selecionar Tipo de Usuário falhou na etapa "
                        f"'{etapa}': {type(e).__name__}: {e!r} | url={url_atual} | readyState={ready_state}"
                    )
                    try:
                        debug_dir = os.path.join(root_path, "debug_sefaz")
                        os.makedirs(debug_dir, exist_ok=True)
                        sufixo = f"tipo_usuario_falha_tentativa{tentativa_tipo}"
                        driver.save_screenshot(os.path.join(debug_dir, f"{sufixo}.png"))
                        with open(os.path.join(debug_dir, f"{sufixo}.html"), "w", encoding="utf-8") as f:
                            f.write(driver.page_source)
                    except Exception as e_diag:
                        print(f"  (falha ao salvar diagnóstico: {e_diag})")
                    try:
                        ActionChains(driver).send_keys(Keys.ESCAPE).perform()
                    except Exception:
                        pass
                    sleep(1.5)

            try:
                if not tipo_usuario_ok:
                    raise ultimo_erro_tipo_usuario or Exception("Não foi possível selecionar o Tipo de Usuário.")

                # Clicar no botão Efetuar Login (que é um input do tipo submit)
                btn_entrar = WebDriverWait(driver, 10).until(
                    EC.element_to_be_clickable((By.XPATH, "//input[@type='submit' and contains(@class, 'btnPadrao')]"))
                )
                click_element_cdp(driver, btn_entrar)
                print("Botao de login via certificado clicado. Aguardando redirecionamento...")
                sleep(random.uniform(3.0, 5.0))

            except Exception as e:
                print(f"Erro ao interagir com campos de login certificado: {e}")

            # Verificar se redirecionou para paginainicial.xhtml
            try:
                WebDriverWait(driver, 15).until(EC.url_contains('paginainicial.xhtml'))
                logado = True
            except Exception:
                logado = False
                try:
                    url_atual = driver.current_url
                except Exception:
                    url_atual = "?"
                print(f"Nao redirecionou para a pagina inicial apos login por certificado. url={url_atual}")
                _checar_bloqueio_sefaz(driver)
                try:
                    debug_dir = os.path.join(root_path, "debug_sefaz")
                    os.makedirs(debug_dir, exist_ok=True)
                    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
                    driver.save_screenshot(os.path.join(debug_dir, f"login_cert_sem_redirect_{ts}.png"))
                    with open(os.path.join(debug_dir, f"login_cert_sem_redirect_{ts}.html"), "w", encoding="utf-8") as f:
                        f.write(driver.page_source)
                except Exception as e_diag:
                    print(f"  (falha ao salvar diagnostico: {e_diag})")

            if logado:
                break

    finally:
        _stop_watcher = True
        
    if logado:
        includeLogData(nome_thread,
                       'LOGIN - CERTIFICADO',
                       'Acesso realizado com sucesso via Certificado Digital.',
                       'BOT',
                       'SEFAZ',
                       'warning-gradient',
                       'SUCESSO',
                       'success-gradient')
        print('logou SEFAZ via Certificado Digital')
        return True
        
    return False


def exec_LOGIN(driver, nome_thread, login_sefaz_contabilista, senha_sefaz_contabilista):
    # "Login manual" marcado na tela: espera a pessoa logar (15 min), sem login automático.
    if nome_thread in LOGIN_MANUAL_THREADS:
        ok = exec_LOGIN_MANUAL(driver, nome_thread, timeout=LOGIN_MANUAL_TIMEOUT_S,
                               login_url='https://www.sefaz.mt.gov.br/acesso/pages/login-certificado/login-certificado.xhtml')
        if not ok:
            includeLogData(nome_thread, 'LOGIN MANUAL - SEFAZ',
                           'Ninguém fez o login em 15 minutos -- execução encerrada sem login automático.',
                           'BOT', 'SEFAZ', 'warning-gradient', 'ERRO', 'danger-gradient')
        return ok
    # arquivo _login_manual.flag na raiz = o usuario faz o login (certificado) e a automacao assume (01/12/2026)
    if os.path.exists(os.path.join(root_path, '_login_manual.flag')):
        # espera 3 min pelo usuario; se ninguem entrar, UMA tentativa automatica (usuario dormindo)
        if exec_LOGIN_MANUAL(driver, nome_thread, timeout=180,
                             login_url='https://www.sefaz.mt.gov.br/acesso/pages/login-certificado/login-certificado.xhtml'):
            return True
        print('Ninguem fez o login em 3 min -- uma tentativa automatica por certificado.')
        return exec_LOGIN_CERTIFICADO(driver, nome_thread)
    if USAR_CERTIFICADO_SEFAZ:
        return exec_LOGIN_CERTIFICADO(driver, nome_thread)

    # Normalizar logins do tipo MTXXXXXXOOX para MTXXXXXXooX
    if login_sefaz_contabilista and isinstance(login_sefaz_contabilista, str):
        if login_sefaz_contabilista.startswith("MT"):
            login_sefaz_contabilista = login_sefaz_contabilista.replace("OO", "oo")

    includeLogData(nome_thread,
                   f'LOGIN - CONTABILISTA',
                   f'Realizando login...',
                   f'BOT',
                   'SEFAZ',
                   'warning-gradient',
                   'ATENÇÃO',
                   'warning-gradient')
    sefaz = 'https://www.sefaz.mt.gov.br/acesso/pages/login/login.xhtml'

    if not abrir_url_sefaz(driver, sefaz, nome_thread):
        print("Erro ao carregar pagina de login da SEFAZ.")
        return False

    import random
    inicio = time()
    max_tentativas_captcha = 10
    timeout_login_total = 180
    logado = False

    for tentativa in range(1, max_tentativas_captcha + 1):
        if time() - inicio > timeout_login_total:
            print("Timeout do login total excedido.")
            break

        print(f"Tentativa de login {tentativa}/{max_tentativas_captcha}...")
        try:
            current_url = driver.current_url or ""
            if "login.xhtml" not in current_url or pagina_tem_erro_conexao(driver):
                if not abrir_url_sefaz(driver, sefaz, nome_thread):
                    continue

            # Selecionar tipo Contabilista
            try:
                select_label = WebDriverWait(driver, 10).until(
                    EC.element_to_be_clickable((By.XPATH, '//*[@id="formLogin:selectTipoUsuario_label"]'))
                )
                click_element_cdp(driver, select_label)
                sleep(random.uniform(0.5, 1.0))

                select_option = WebDriverWait(driver, 10).until(
                    EC.element_to_be_clickable((By.XPATH, '//*[@id="formLogin:selectTipoUsuario_1"]'))
                )
                click_element_cdp(driver, select_option)
                sleep(random.uniform(1.0, 2.0))
            except Exception as e:
                print(f"Erro ao selecionar tipo usuario: {e}")

            # Obter o src atual antes de atualizar
            old_src = ""
            try:
                img_element = driver.find_element(By.XPATH, '//*[@id="formLogin:superPanel"]/div[3]/div/img')
                old_src = img_element.get_attribute("src") or ""
            except Exception:
                pass

            # Atualizar captcha
            try:
                campoAtualizaCaptcha = WebDriverWait(driver, 5).until(
                    EC.element_to_be_clickable((By.XPATH, "//*[text()='Clique aqui se não visualizar a imagem.']"))
                )
                click_element_cdp(driver, campoAtualizaCaptcha)
                sleep(random.uniform(1.0, 2.0))
            except Exception:
                pass
            
            # Obter imagem do captcha (esperando carregar além do placeholder e mudar do anterior)
            base64_link = ""
            for i in range(50):
                try:
                    img_element = WebDriverWait(driver, 5).until(
                        EC.presence_of_element_located((By.XPATH, '//*[@id="formLogin:superPanel"]/div[3]/div/img'))
                    )
                    src = img_element.get_attribute("src") or ""
                    if len(src) > 1000 and src.startswith("data:image/") and src != old_src:
                        base64_link = src
                        break
                except Exception:
                    pass
                sleep(0.1)

            if not base64_link:
                print("Nao foi possivel carregar uma imagem de captcha valida.")
                sleep(1.0)
                continue

            captcha = resolver_captcha_base64(base64_link, nome_thread)
            if not captcha:
                print("Nao foi possivel resolver o captcha nesta tentativa.")
                sleep(1.0)
                continue
                
            print(f"Captcha obtido: {captcha}")
            
            # Preencher Login
            inp_login = driver.find_element(By.XPATH, '//*[@id="formLogin:inputLogin"]')
            inp_login.clear()
            for ch in login_sefaz_contabilista:
                inp_login.send_keys(ch)
                sleep(random.uniform(0.06, 0.14))
            sleep(random.uniform(0.4, 0.8))
            
            # Preencher Senha
            inp_senha = driver.find_element(By.XPATH, '//*[@id="formLogin:inputSenha"]')
            inp_senha.clear()
            for ch in senha_sefaz_contabilista:
                inp_senha.send_keys(ch)
                sleep(random.uniform(0.06, 0.14))
            sleep(random.uniform(0.4, 0.8))
            
            # Preencher Captcha
            inp_captcha = driver.find_element(By.XPATH, '//*[@id="formLogin:inputCaptcha"]')
            inp_captcha.clear()
            for ch in captcha:
                inp_captcha.send_keys(ch)
                sleep(random.uniform(0.06, 0.14))
            sleep(random.uniform(0.8, 1.5))
            
            # Clicar no botão Efetuar Login
            submit_btn = WebDriverWait(driver, 10).until(
                EC.element_to_be_clickable((By.XPATH, "//button[contains(@class, 'btnPadrao')]"))
            )
            click_element_cdp(driver, submit_btn)
            
            print("Formulario submetido. Aguardando resposta...")
            sleep(random.uniform(3.0, 5.0))
            
            try:
                pagina_inicial_logado = 'https://www.sefaz.mt.gov.br/acesso/pages/paginainicial.xhtml'
                WebDriverWait(driver, 10).until(EC.url_to_be(pagina_inicial_logado))
                logado = True
                break
            except Exception:
                logado = False
                print("Ainda nao logou. Tentando novamente...")
                sleep(random.uniform(2.0, 4.0))
                
        except Exception as e:
            print(f"Erro na tentativa {tentativa}: {e}")
            sleep(2.0)

    if logado:
        includeLogData(nome_thread,
                       'LOGIN - CONTABILISTA',
                       'Acesso realizado com sucesso.',
                       'BOT',
                       'SEFAZ',
                       'warning-gradient',
                       'SUCESSO',
                       'success-gradient')
        print('logou SEFAZ')
        return True

    if AUTO_FALLBACK_LOGIN_MANUAL:
        print("Iniciando login manual assistido por falha no OCR.")
        return exec_LOGIN_MANUAL(driver, nome_thread, timeout=300)

    return False


def hide_overlay_if_any(driver):
    try:
        driver.execute_script("var m=document.querySelector('[id*=\"_modal\"]'); if(m){m.style.display='none';}")
    except Exception:
        pass


def _is_accountant_not_rep(msg: str) -> bool:
    if not msg:
        return False
    norm = " ".join(msg.split())
    return norm.startswith("Erro Contabilista não representa o Contribuinte:")


def _screenshot_if_accountant_dialog(driver, pastaArquivos, filename="NFe-Sem-Saida e Entrada.png"):
    """
    Procura o diálogo PrimeFaces (primefacesmessagedlg) e verifica o conteúdo real do diálogo.
    Se contiver 'Contabilista não representa o Contribuinte', tira screenshot, fecha e retorna True.
    Caso contrário, retorna False.
    """
    try:
        dlg = WebDriverWait(driver, 2).until(
            EC.presence_of_element_located((By.XPATH, "//*[@id='primefacesmessagedlg']"))
        )
        if not dlg.is_displayed():
            return False
        try:
            content = dlg.find_element(By.XPATH, ".//div[contains(@class,'ui-dialog-content')]")
            dlg_text = (content.text or "").strip()
        except Exception:
            dlg_text = (dlg.text or "").strip()
        if "Contabilista não representa o Contribuinte" in dlg_text:
            try:
                destino = f"{pastaArquivos}/{filename}"
                if os.path.exists(destino):
                    os.remove(destino)
                driver.save_screenshot(destino)
            except Exception:
                pass
            # fecha o diálogo
            try:
                close_btn = dlg.find_element(By.XPATH, ".//div[1]/a/span")
                if close_btn.is_displayed():
                    close_btn.click()
                    sleep(0.2)
            except Exception:
                pass
            return True
    except Exception:
        pass
    return False


def get_and_close_errors(driver, close_dialog=True, wait_seconds=0.0):
    """
    Retorna lista de mensagens de erro PrimeFaces visíveis na tela.
    - Captura erros inline (aria-live='polite' com classes ui-message ui-message-error).
    - Captura erros em dialog (primefacesmessagedlg).
    - Opcionalmente tenta fechar o dialog (botão X).
    """
    if wait_seconds and wait_seconds > 0:
        end_t = time() + wait_seconds
        while time() < end_t:
            sleep(0.05)

    errors = []

    try:
        containers = driver.find_elements(
            By.XPATH,
            "//*[@aria-live='polite' and contains(@class,'ui-message') and contains(@class,'ui-message-error')]"
        )
        for c in containers:
            if c.is_displayed():
                txt = (c.text or "").strip()
                if txt:
                    errors.append(txt)
    except Exception:
        pass

    try:
        spans = driver.find_elements(
            By.XPATH,
            "//span[contains(@class,'ui-message-error-detail')]"
        )
        for s in spans:
            if s.is_displayed():
                txt = (s.text or "").strip()
                if txt and txt not in errors:
                    errors.append(txt)
    except Exception:
        pass

    try:
        dlg = driver.find_element(By.XPATH, "//*[@id='primefacesmessagedlg']")
        if dlg.is_displayed():
            txt = (dlg.text or "").strip()
            if txt:
                lines = [l.strip() for l in txt.splitlines() if l.strip()]
                dlg_msg = " ".join(lines).strip()
                if dlg_msg and dlg_msg not in errors:
                    errors.append(dlg_msg)
            if close_dialog:
                try:
                    close_btn = dlg.find_element(By.XPATH, ".//div[1]/a/span")
                    if close_btn.is_displayed():
                        close_btn.click()
                        sleep(0.2)
                except Exception:
                    pass
    except Exception:
        pass

    return errors


def exec_NFE_SAIDA(driver, nome_thread, tipo_exec, name_company, cnpj_cpf, idDoc, execMes, execAno, pastaArquivos):
    actions = ActionChains(driver)
    consultas = 'https://www.sefaz.mt.gov.br/nfe/pages/consultaemitidasrecebidas/consultaemitidasrecebidas.xhtml'
    possuiregistrosSaidas = False

    # Navega para a página
    if not abrir_url_sefaz(driver, consultas, nome_thread):
        return

    # Seleciona EMISSOR
    try:
        FlagEmissor = WebDriverWait(driver, 5).until(
            EC.element_to_be_clickable((By.XPATH, "//*[contains(@id, 'sorEmissorDest')]/tbody/tr/td[1]/div/div[2]"))
        )
        FlagEmissor.click()
        sleep(0.5)
    except Exception:
        try:
            FlagEmissorAlt = WebDriverWait(driver, 3).until(
                EC.element_to_be_clickable((By.XPATH, "//*[contains(@id, 'sorEmissorDest')]//*[contains(@class,'ui-radiobutton')][1]"))
            )
            FlagEmissorAlt.click()
            sleep(0.5)
        except Exception:
            pass

    # Tipo de documento (PF/PJ)
    campoTipoDocumento = WebDriverWait(driver, 10).until(
        EC.element_to_be_clickable((By.CSS_SELECTOR, "label[id$=':tipoDoct_label']")))
    campoTipoDocumento.click()
    sleep(0.2)
    if tipo_exec == 'PJ':
        WebDriverWait(driver, 10).until(
            EC.element_to_be_clickable((By.XPATH, "//*[contains(@id, 'tipoDoct_1')]"))
        ).click()
    elif tipo_exec == 'PF':
        WebDriverWait(driver, 10).until(
            EC.element_to_be_clickable((By.XPATH, "//*[contains(@id, 'tipoDoct_0')]"))
        ).click()

    sleep(0.2)
    hide_overlay_if_any(driver)

    # Documento (idDoc)
    campoInput = WebDriverWait(driver, 10).until(
        EC.element_to_be_clickable((By.CSS_SELECTOR, "input[id$=':numrDoct']")))
    campoInput.click()
    sleep(0.2)
    for char in f'{idDoc}':
        campoInput.send_keys(char)
        sleep(0.08)
    sleep(0.2)
    actions.send_keys(Keys.TAB).perform()
    sleep(1.0)

    # Datas
    mes = int(execMes)
    ano = int(execAno)
    inicio_mes_dt = datetime(ano, mes, 1)
    if mes == 12:
        fim_mes_dt = datetime(ano, mes, day=31)
    else:
        fim_mes_dt = datetime(ano, mes + 1, 1) + timedelta(days=-1)
    inicio_mes = inicio_mes_dt.strftime("%d/%m/%Y")
    fim_mes = fim_mes_dt.strftime("%d/%m/%Y")

    campoDtInicial = WebDriverWait(driver, 5).until(
        EC.presence_of_element_located((By.XPATH, "//*[contains(@id, 'dataInicial_input')]")))
    for char in f'{inicio_mes}':
        campoDtInicial.send_keys(char)
    sleep(0.2)
    actions.send_keys(Keys.TAB).perform()
    campoDtFinal = WebDriverWait(driver, 5).until(
        EC.presence_of_element_located((By.XPATH, "//*[contains(@id, 'dataFinal_input')]")))
    for char in f'{fim_mes}':
        campoDtFinal.send_keys(char)
    sleep(0.2)

    # Consultar
    hide_overlay_if_any(driver)
    campoConsulta = WebDriverWait(driver, 10).until(
        EC.element_to_be_clickable((By.XPATH, "//*[contains(@id, 'btnConsEmitReceb')]")))
    campoConsulta.click()
    sleep(0.3)

    if _screenshot_if_accountant_dialog(driver, pastaArquivos, "NFe-Sem-Saida e Entrada.png"):
        try:
            includeLogData(nome_thread, f'NFe - {name_company}', 'Pessoa não possui NFes de Saída/Entrada.',
                           f'{cnpj_cpf}', 'SEFAZ', 'warning-gradient', 'ATENÇÃO', 'warning-gradient')
        except Exception:
            pass
        return

    errors = get_and_close_errors(driver, close_dialog=True, wait_seconds=0.5)

    if any("Contabilista não representa o Contribuinte" in e for e in errors):
        try:
            pasta_destino = f"{pastaArquivos}/NFe-Sem-Saida e Entrada.png"
            if os.path.exists(pasta_destino): os.remove(pasta_destino)
            driver.save_screenshot(pasta_destino)
        except Exception:
            pass
        errors = [e for e in errors if "Contabilista não representa o Contribuinte" not in e]
        try:
            includeLogData(nome_thread, f'NFe - {name_company}', 'Pessoa não possui NFes de Saída/Entrada.',
                           f'{cnpj_cpf}', 'SEFAZ', 'warning-gradient', 'ATENÇÃO', 'warning-gradient')
        except Exception:
            pass
        return

    tentativas = 0
    max_tentativas = 5
    while errors and tentativas < max_tentativas:
        tentativas += 1
        try:
            campoDtInicial = WebDriverWait(driver, 10).until(
                EC.element_to_be_clickable((By.CSS_SELECTOR, "input[id$=':dataInicial_input']")))
            campoDtFinal = WebDriverWait(driver, 10).until(
                EC.element_to_be_clickable((By.CSS_SELECTOR, "input[id$=':dataFinal_input']")))
            for elm, valor in [(campoDtInicial, inicio_mes), (campoDtFinal, fim_mes)]:
                elm.click()
                actions.key_down(Keys.CONTROL).send_keys('a').key_up(Keys.CONTROL).perform()
                elm.send_keys(Keys.DELETE); sleep(0.1)
                for ch in valor: elm.send_keys(ch)
                sleep(0.2)
            hide_overlay_if_any(driver)
            campoConsulta = WebDriverWait(driver, 10).until(
                EC.element_to_be_clickable((By.XPATH, "//*[contains(@id, 'btnConsEmitReceb')]"))
            )
            campoConsulta.click()
            sleep(0.3)

            if _screenshot_if_accountant_dialog(driver, pastaArquivos, "NFe-Sem-Saida e Entrada.png"):
                try:
                    includeLogData(nome_thread, f'NFe - {name_company}', 'Pessoa não possui NFes de Saída/Entrada.',
                                   f'{cnpj_cpf}', 'SEFAZ', 'warning-gradient', 'ATENÇÃO', 'warning-gradient')
                except Exception:
                    pass
                return
        except Exception:
            sleep(0.3)

        errors = get_and_close_errors(driver, close_dialog=True, wait_seconds=0.5)
        if any("Contabilista não representa o Contribuinte" in e for e in errors):
            try:
                pasta_destino = f"{pastaArquivos}/NFe-Sem-Saida e Entrada.png"
                if os.path.exists(pasta_destino): os.remove(pasta_destino)
                driver.save_screenshot(pasta_destino)
            except Exception:
                pass
            try:
                dlg = driver.find_element(By.XPATH, "//*[@id='primefacesmessagedlg']")
                if dlg.is_displayed():
                    try:
                        close_btn = dlg.find_element(By.XPATH, ".//div[1]/a/span")
                        if close_btn.is_displayed():
                            close_btn.click()
                            sleep(0.2)
                    except Exception:
                        pass
            except Exception:
                pass
            try:
                includeLogData(nome_thread, f'NFe - {name_company}', 'Pessoa não possui NFes de Saída/Entrada.',
                               f'{cnpj_cpf}', 'SEFAZ', 'warning-gradient', 'ATENÇÃO', 'warning-gradient')
            except Exception:
                pass
            return

    if errors:
        try:
            includeLogData(
                nome_thread,
                f'NFe - {name_company}',
                f'Erro(s) na consulta: ' + " | ".join(errors),
                f'{cnpj_cpf}',
                'SEFAZ',
                'danger-gradient',
                'ERRO',
                'danger-gradient'
            )
        except Exception:
            pass
        return

    try:
        WebDriverWait(driver, 5).until(
            EC.presence_of_element_located((By.XPATH, '//*[@id="primefacesmessagedlg"]')))
        msgerro = driver.find_element(By.XPATH, '//*[@id="primefacesmessagedlg"]')
        if msgerro.get_attribute("aria-live") == 'polite':
            pasta_destino = f"{pastaArquivos}/NFe-Sem-Saida e Entrada.png"
            if os.path.exists(pasta_destino):
                os.remove(pasta_destino)
            driver.save_screenshot(pasta_destino)
            driver.find_element(By.XPATH, '//*[@id="primefacesmessagedlg"]/div[1]/a/span').click()
            possuiregistrosSaidas = False

        includeLogData(nome_thread,
                       f'NFe - {name_company}',
                       f'Pessoa não possui NFes de Saída/Entrada.',
                       f'{cnpj_cpf}',
                       'SEFAZ',
                       'warning-gradient',
                       'ATENÇÃO',
                       'warning-gradient')
    except Exception:
        possuiregistrosSaidas = True

    try:
        nenhumRegistroSaidas = WebDriverWait(driver, 10).until(
            EC.presence_of_element_located((By.XPATH, "//*[contains(@id, 'dtResultCons_data')]/tr/td")))
        textoRegistro = (nenhumRegistroSaidas.get_attribute("textContent") or "").strip()
        if textoRegistro == 'Nenhuma NF-e foi encontrada':
            blockDadosConsultas = WebDriverWait(driver, 10).until(
                EC.presence_of_element_located((By.XPATH, "//*[contains(@id, 'tabDadosCons')]")))
            driver.execute_script("arguments[0].style.setProperty('display', 'block', 'important');", blockDadosConsultas)
            driver.execute_script("document.body.style.zoom = '75%'")
            pasta_destino = f"{pastaArquivos}/NFe-Sem-Saidas.png"
            if os.path.exists(pasta_destino):
                os.remove(pasta_destino)
            driver.save_screenshot(pasta_destino)
            driver.execute_script("document.body.style.zoom = '100%'")
            possuiregistrosSaidas = False
            try:
                includeLogData(nome_thread,
                               f'NFe - {name_company}',
                               f'Pessoa não possui NFes de Saída.',
                               f'{cnpj_cpf}',
                               'SEFAZ',
                               'warning-gradient',
                               'ATENÇÃO',
                               'warning-gradient')
            except Exception:
                pass
        else:
            possuiregistrosSaidas = True
    except Exception:
        pass

    if possuiregistrosSaidas:
        try:
            CampoDownload = WebDriverWait(driver, 10).until(
                EC.element_to_be_clickable((By.XPATH, "//*[text()='Exportar para Excel']")))
            CampoDownload.click()
        except Exception as e:
            print('error#3'); print(e)
        sleep(2)

        if not abrir_url_sefaz(driver, consultas, nome_thread):
            return
        _aguardar_download_consulta_xls(pastaArquivos)

        arquivoSaida = fr'{pastaArquivos}\Sefaz-Saidas.xls'
        arquivos_filtrados = []
        arquivos_xls = glob.glob(os.path.join(pastaArquivos, '*.xls'))
        for arquivo in arquivos_xls:
            if 'Sefaz-Saidas' in arquivo:
                os.remove(arquivo)
            elif 'Sefaz-Entradas' in arquivo:
                os.remove(arquivo)
            elif 'ConsultaNFeEmitidasRecebidas' in arquivo:
                arquivos_filtrados.append(arquivo)

        for arquivo in arquivos_filtrados:
            os.rename(arquivo, arquivoSaida)

        try:
            includeLogData(nome_thread,
                           f'NFe - {name_company}',
                           f'Arquivos (Excel) NFes de Saída baixado com sucesso.',
                           f'{cnpj_cpf}',
                           'SEFAZ',
                           'warning-gradient',
                           'SUCESSO',
                           'success-gradient')
        except Exception:
            pass


def exec_NFE_ENTRADA(driver, nome_thread, tipo_exec, name_company, cnpj_cpf, idDoc, execMes, execAno, pastaArquivos):
    actions = ActionChains(driver)
    possuiregistrosEntradas = True
    consultas = 'https://www.sefaz.mt.gov.br/nfe/pages/consultaemitidasrecebidas/consultaemitidasrecebidas.xhtml'

    if not abrir_url_sefaz(driver, consultas, nome_thread):
        return

    try:
        FlagDestinatario = WebDriverWait(driver, 5).until(
            EC.element_to_be_clickable((By.XPATH, "//*[contains(@id, 'sorEmissorDest')]/tbody/tr/td[2]/div/div[2]"))
        )
        FlagDestinatario.click()
    except Exception as e:
        print('error#4'); print(e)
    sleep(0.5)

    campoTipoDocumento = WebDriverWait(driver, 10).until(
        EC.element_to_be_clickable((By.CSS_SELECTOR, "label[id$=':tipoDoct_label']")))
    campoTipoDocumento.click()
    sleep(0.2)
    if tipo_exec == 'PJ':
        WebDriverWait(driver, 10).until(
            EC.element_to_be_clickable((By.XPATH, "//*[contains(@id, 'tipoDoct_1')]"))
        ).click()
    elif tipo_exec == 'PF':
        WebDriverWait(driver, 10).until(
            EC.element_to_be_clickable((By.XPATH, "//*[contains(@id, 'tipoDoct_0')]"))
        ).click()

    sleep(0.2)
    hide_overlay_if_any(driver)

    campoInput = WebDriverWait(driver, 10).until(
        EC.element_to_be_clickable((By.CSS_SELECTOR, "input[id$=':numrDoct']")))
    campoInput.click()
    sleep(0.2)
    for char in f'{idDoc}':
        campoInput.send_keys(f'{char}')
        sleep(0.1)
    sleep(0.2)
    actions.send_keys(Keys.TAB).perform()
    sleep(3)

    mes = int(execMes)
    ano = int(execAno)
    inicio_mes_dt = datetime(ano, mes, 1)
    if mes == 12:
        fim_mes_dt = datetime(ano, mes, day=31)
    else:
        fim_mes_dt = datetime(ano, mes + 1, 1) + timedelta(days=-1)
    inicio_mes = inicio_mes_dt.strftime("%d/%m/%Y")
    fim_mes = fim_mes_dt.strftime("%d/%m/%Y")

    campoDtInicial = WebDriverWait(driver, 5).until(
        EC.presence_of_element_located((By.XPATH, "//*[contains(@id, 'dataInicial_input')]")))
    for char in f'{inicio_mes}':
        campoDtInicial.send_keys(char)
    sleep(0.2)
    actions.send_keys(Keys.TAB).perform()
    campoDtFinal = WebDriverWait(driver, 5).until(
        EC.presence_of_element_located((By.XPATH, "//*[contains(@id, 'dataFinal_input')]")))
    for char in f'{fim_mes}':
        campoDtFinal.send_keys(char)
    sleep(0.2)

    hide_overlay_if_any(driver)
    campoConsulta = WebDriverWait(driver, 10).until(
        EC.element_to_be_clickable((By.XPATH, "//*[contains(@id, 'btnConsEmitReceb')]")))
    campoConsulta.click()
    sleep(0.3)

    if _screenshot_if_accountant_dialog(driver, pastaArquivos, "NFe-Sem-Saida e Entrada.png"):
        try:
            includeLogData(nome_thread, f'NFe - {name_company}', 'Pessoa não possui NFes de Saída/Entrada.',
                           f'{cnpj_cpf}', 'SEFAZ', 'warning-gradient', 'ATENÇÃO', 'warning-gradient')
        except Exception:
            pass
        return

    errors = get_and_close_errors(driver, close_dialog=True, wait_seconds=0.5)

    if any("Contabilista não representa o Contribuinte" in e for e in errors):
        try:
            pasta_destino = f"{pastaArquivos}/NFe-Sem-Saida e Entrada.png"
            if os.path.exists(pasta_destino): os.remove(pasta_destino)
            driver.save_screenshot(pasta_destino)
        except Exception:
            pass
        errors = [e for e in errors if "Contabilista não representa o Contribuinte" not in e]
        try:
            includeLogData(nome_thread, f'NFe - {name_company}', 'Pessoa não possui NFes de Saída/Entrada.',
                           f'{cnpj_cpf}', 'SEFAZ', 'warning-gradient', 'ATENÇÃO', 'warning-gradient')
        except Exception:
            pass
        return

    tentativas = 0
    max_tentativas = 5
    while errors and tentativas < max_tentativas:
        tentativas += 1
        try:
            campoDtInicial = WebDriverWait(driver, 10).until(
                EC.element_to_be_clickable((By.CSS_SELECTOR, "input[id$=':dataInicial_input']")))
            campoDtFinal = WebDriverWait(driver, 10).until(
                EC.element_to_be_clickable((By.CSS_SELECTOR, "input[id$=':dataFinal_input']")))
            for elm, valor in [(campoDtInicial, inicio_mes), (campoDtFinal, fim_mes)]:
                elm.click()
                actions.key_down(Keys.CONTROL).send_keys('a').key_up(Keys.CONTROL).perform()
                elm.send_keys(Keys.DELETE); sleep(0.1)
                for ch in valor: elm.send_keys(ch)
                sleep(0.2)
            hide_overlay_if_any(driver)
            campoConsulta = WebDriverWait(driver, 10).until(
                EC.element_to_be_clickable((By.XPATH, "//*[contains(@id, 'btnConsEmitReceb')]"))
            )
            campoConsulta.click()
            sleep(0.3)

            if _screenshot_if_accountant_dialog(driver, pastaArquivos, "NFe-Sem-Saida e Entrada.png"):
                try:
                    includeLogData(nome_thread, f'NFe - {name_company}', 'Pessoa não possui NFes de Saída/Entrada.',
                                   f'{cnpj_cpf}', 'SEFAZ', 'warning-gradient', 'ATENÇÃO', 'warning-gradient')
                except Exception:
                    pass
                return
        except Exception:
            sleep(0.3)

        errors = get_and_close_errors(driver, close_dialog=True, wait_seconds=0.5)
        if any("Contabilista não representa o Contribuinte" in e for e in errors):
            try:
                pasta_destino = f"{pastaArquivos}/NFe-Sem-Saida e Entrada.png"
                if os.path.exists(pasta_destino): os.remove(pasta_destino)
                driver.save_screenshot(pasta_destino)
            except Exception:
                pass
            try:
                dlg = driver.find_element(By.XPATH, "//*[@id='primefacesmessagedlg']")
                if dlg.is_displayed():
                    try:
                        close_btn = dlg.find_element(By.XPATH, ".//div[1]/a/span")
                        if close_btn.is_displayed():
                            close_btn.click()
                            sleep(0.2)
                    except Exception:
                        pass
            except Exception:
                pass
            try:
                includeLogData(nome_thread, f'NFe - {name_company}', 'Pessoa não possui NFes de Saída/Entrada.',
                               f'{cnpj_cpf}', 'SEFAZ', 'warning-gradient', 'ATENÇÃO', 'warning-gradient')
            except Exception:
                pass
            return

    if errors:
        try:
            includeLogData(
                nome_thread,
                f'NFe - {name_company}',
                f'Erro(s) na consulta: ' + " | ".join(errors),
                f'{cnpj_cpf}',
                'SEFAZ',
                'danger-gradient',
                'ERRO',
                'danger-gradient'
            )
        except Exception:
            pass
        return

    try:
        WebDriverWait(driver, 5).until(
            EC.presence_of_element_located((By.XPATH, '//*[@id="primefacesmessagedlg"]')))
        msgerro = driver.find_element(By.XPATH, '//*[@id="primefacesmessagedlg"]')
        if msgerro.get_attribute("aria-live") == 'polite':
            pasta_destino = f"{pastaArquivos}/NFe-Sem-Saida e Entrada.png"
            if os.path.exists(pasta_destino):
                os.remove(pasta_destino)
            driver.save_screenshot(pasta_destino)
            driver.find_element(By.XPATH, '//*[@id="primefacesmessagedlg"]/div[1]/a/span').click()
        possuiregistrosEntradas = False
        try:
            includeLogData(nome_thread,
                           f'NFe - {name_company}',
                           f'Pessoa não possui NFes de Saída/Entrada.',
                           f'{cnpj_cpf}',
                           'SEFAZ',
                           'warning-gradient',
                           'ATENÇÃO',
                           'warning-gradient')
        except Exception:
            pass
    except Exception:
        sleep(0.2)

    try:
        nenhumRegistroEntradas = WebDriverWait(driver, 10).until(
            EC.presence_of_element_located((By.XPATH, "//*[contains(@id, 'dtResultCons_data')]/tr/td")))
        textoRegistro = (nenhumRegistroEntradas.get_attribute("textContent") or "").strip()
        if textoRegistro == 'Nenhuma NF-e foi encontrada':
            blockDadosConsultas = WebDriverWait(driver, 10).until(
                EC.presence_of_element_located((By.XPATH, "//*[contains(@id, 'tabDadosCons')]")))
            driver.execute_script("arguments[0].style.setProperty('display', 'block', 'important');", blockDadosConsultas)
            driver.execute_script("document.body.style.zoom = '75%'")
            pasta_destino = f"{pastaArquivos}/NFe-Sem-Entradas.png"
            if os.path.exists(pasta_destino):
                os.remove(pasta_destino)
            driver.save_screenshot(pasta_destino)
            driver.execute_script("document.body.style.zoom = '100%'")
            possuiregistrosEntradas = False
            sleep(0.5)
            try:
                includeLogData(nome_thread,
                               f'NFe - {name_company}',
                               f'Pessoa não possui NFes de Entrada.',
                               f'{cnpj_cpf}',
                               'SEFAZ',
                               'warning-gradient',
                               'ATENÇÃO',
                               'warning-gradient')
            except Exception:
                pass
    except Exception:
        sleep(0.2)

    if possuiregistrosEntradas:
        try:
            CampoDownload = WebDriverWait(driver, 10).until(
                EC.element_to_be_clickable((By.XPATH, "//*[text()='Exportar para Excel']")))
            CampoDownload.click()
        except Exception:
            pass
        _aguardar_download_consulta_xls(pastaArquivos)

        arquivoEntrada = fr'{pastaArquivos}\Sefaz-Entradas.xls'
        if os.path.exists(arquivoEntrada):
            os.remove(arquivoEntrada)

        arquivos_filtrados2 = []
        arquivos_xls2 = glob.glob(os.path.join(pastaArquivos, '*.xls'))
        for arquivo in arquivos_xls2:
            if 'ConsultaNFeEmitidasRecebidas' in arquivo:
                arquivos_filtrados2.append(arquivo)

        for arquivo in arquivos_filtrados2:
            os.rename(arquivo, arquivoEntrada)

        try:
            includeLogData(nome_thread,
                           f'NFe - {name_company}',
                           f'Arquivos (Excel) NFes de Entrada baixado com sucesso.',
                           f'{cnpj_cpf}',
                           'SEFAZ',
                           'warning-gradient',
                           'SUCESSO',
                           'success-gradient')
        except Exception:
            pass


def exec_CTE_EMISSOR(driver, nome_thread, tipo_exec, name_company, cnpj_cpf, idDoc, execMes, execAno, pastaArquivos, idAgendamento=None, id_company=None):
    actions = ActionChains(driver)
    temregistrosCTE = False
    if not temregistrosCTE:
        try:
            consultascte = 'https://www.sefaz.mt.gov.br/cte/portal/consultaremitidorecebido'
            if not abrir_url_sefaz(driver, consultascte, nome_thread):
                includeLogData(nome_thread,
                               f'CTe - {name_company}',
                               f'Erro ao carregar consulta de CTe (Sefaz).',
                               f'{cnpj_cpf}',
                               'SEFAZ',
                               'warning-gradient',
                               'ERRO',
                               'danger-gradient')
                temregistrosCTE = False
                return

            try:
                msg_erro = WebDriverWait(driver, 5).until(
                    EC.presence_of_element_located((By.CLASS_NAME, f"SEFAZ-FONT-MensagemErro")))
                if msg_erro:
                    pasta_destino = f"{pastaArquivos}/Erro CTE Sefaz.png"
                    if os.path.exists(pasta_destino):
                        os.remove(pasta_destino)
                    driver.save_screenshot(pasta_destino)

                includeLogData(nome_thread,
                               f'CTe - {name_company}',
                               f'Consulta de CTe fora do ar (Sefaz).',
                               f'{cnpj_cpf}',
                               'SEFAZ',
                               'warning-gradient',
                               'ERRO',
                               'danger-gradient')
                temregistrosCTE = False
            except Exception as e:
                pass

            campoTipo = WebDriverWait(driver, 5).until(EC.presence_of_element_located(
                (By.XPATH, '//*[@id="tipoConsulta"]')))

            selectTipo = Select(campoTipo)
            selectTipo.select_by_visible_text('Emissor')

            campoIdentificacao = WebDriverWait(driver, 5).until(EC.presence_of_element_located(
                (By.XPATH, '//*[@id="idenEmissor"]')))
            selectIdentificacao = Select(campoIdentificacao)

            if tipo_exec == 'PJ':
                selectIdentificacao.select_by_visible_text('CNPJ')

                campoIdentificacaoInput = WebDriverWait(driver, 5).until(EC.presence_of_element_located(
                    (By.XPATH, '//*[@id="campoCnpjEmissor"]')))

                campoIdentificacaoInput.send_keys(f"{idDoc}")
            elif tipo_exec == 'PF':
                selectIdentificacao.select_by_visible_text('Inscrição Estadual')

                campoIdentificacaoInput = WebDriverWait(driver, 5).until(EC.presence_of_element_located(
                    (By.XPATH, '//*[@id="campoIeEmissor"]')))

                campoIdentificacaoInput.send_keys(f"{idDoc}")

            sleep(0.5)
            mes = int(execMes)
            ano = int(execAno)
            inicio_mes = datetime(ano, mes, 1)
            if mes == 12:
                fim_mes = datetime(ano, mes, day=31)
            else:
                fim_mes = datetime(ano, mes + 1, 1) + timedelta(days=-1)
            inicio_mes = inicio_mes.strftime("%d/%m/%Y")
            fim_mes = fim_mes.strftime("%d/%m/%Y")

            actions.send_keys(Keys.TAB).perform()
            sleep(3)
            actions.send_keys(inicio_mes).perform()
            sleep(0.2)
            actions.send_keys(Keys.TAB).perform()
            sleep(0.2)
            actions.send_keys(fim_mes).perform()
            sleep(1)
            campoConsulta = WebDriverWait(driver, 30).until(
                EC.presence_of_element_located((By.XPATH, '//*[@id="btnConsultar"]')))
            campoConsulta.click()

            try:
                continua_carregando = True
                tempo_carregando = 0
                # Mesmo achado de 01/10/2026: sem isso, pagina presa em
                # "carregando" pra sempre faz esse while recarregar a
                # consulta e esperar mais 120s, de novo, pra sempre.
                # Maximo 3 recargas (~6min de espera total) antes de
                # desistir e seguir em frente.
                _recargas_totais = 0
                while continua_carregando:
                    carregando = WebDriverWait(driver, 2).until(
                        EC.presence_of_element_located((By.NAME, 'imgCarregando')))
                    if tempo_carregando < 120:
                        value_carregando = carregando.size['width']
                        if value_carregando > 0:
                            sleep(1)
                            tempo_carregando += 1
                        else:
                            continua_carregando = False
                    elif _recargas_totais >= 3:
                        print(f"Consulta de CTe nao carregou apos {_recargas_totais} recargas -- seguindo sem esse arquivo.")
                        continua_carregando = False
                    elif tempo_carregando >= 120:
                        on_consultas = False
                        # Achado junto com o loop infinito de download
                        # (01/10/2026): esse tambem nao tinha limite --
                        # abrir_url_sefaz falhando sempre, ou o elemento
                        # nunca aparecendo, prendia a thread aqui pra
                        # sempre. Maximo 10 tentativas.
                        for _tentativa_consulta in range(10):
                            try:
                                if not abrir_url_sefaz(driver, consultascte, nome_thread):
                                    continue
                                WebDriverWait(driver, 10).until(
                                    EC.presence_of_element_located(
                                        (By.XPATH, '//*[@id="tipoConsulta"]'))).click()
                                on_consultas = True
                                break
                            except TimeoutException:
                                continue
                        if not on_consultas:
                            print(f"Nao consegui reabrir a consulta de CTe apos 10 tentativas -- seguindo.")
                            _registrar_falha_parcial_documento(idAgendamento, id_company, name_company, 'CTE_EMISSOR')
                        sleep(0.2)
                        actions.send_keys(Keys.DOWN).perform()
                        sleep(0.2)
                        actions.send_keys(Keys.ENTER).perform()
                        sleep(0.2)
                        actions.send_keys(Keys.TAB).perform()
                        sleep(0.2)
                        actions.send_keys(Keys.DOWN).perform()
                        sleep(0.2)
                        actions.send_keys(Keys.DOWN).perform()
                        sleep(0.2)
                        actions.send_keys(Keys.TAB).perform()
                        sleep(0.2)
                        actions.send_keys(f'{idDoc}').perform()
                        sleep(0.5)
                        mes = int(execMes)
                        ano = int(execAno)
                        inicio_mes = datetime(ano, mes, 1)
                        if mes == 12:
                            fim_mes = datetime(ano, mes, day=31)
                        else:
                            fim_mes = datetime(ano, mes + 1, 1) + timedelta(days=-1)
                        inicio_mes = inicio_mes.strftime("%d/%m/%Y")
                        fim_mes = fim_mes.strftime("%d/%m/%Y")

                        actions.send_keys(Keys.TAB).perform()
                        sleep(3)
                        actions.send_keys(inicio_mes).perform()
                        sleep(0.2)
                        actions.send_keys(Keys.TAB).perform()
                        sleep(0.2)
                        actions.send_keys(fim_mes).perform()
                        sleep(1)
                        campoConsulta = WebDriverWait(driver, 10).until(
                            EC.presence_of_element_located((By.XPATH, '//*[@id="btnConsultar"]')))
                        campoConsulta.click()
                        tempo_carregando = 0
                        _recargas_totais += 1
                        continua_carregando = True
            except Exception as e:
                pass
            try:
                msg_erro = WebDriverWait(driver, 5).until(
                    EC.presence_of_element_located((By.CLASS_NAME, f"SEFAZ-FONT-MensagemErro")))
                if msg_erro:
                    pasta_destino = f"{pastaArquivos}/CTe-Sem Emissor e Tomador.png"
                    if os.path.exists(pasta_destino):
                        os.remove(pasta_destino)
                    driver.save_screenshot(pasta_destino)
                    temregistrosCTE = False

                includeLogData(nome_thread,
                               f'CTe - {name_company}',
                               f'Pessoa não possui CTes Emitidos/Tomados.',
                               f'{cnpj_cpf}',
                               'SEFAZ',
                               'warning-gradient',
                               'ATENÇÃO',
                               'warning-gradient')

                abrir_url_sefaz(driver, consultascte, nome_thread)
            except Exception as e:
                temregistrosCTE = True
        except Exception as e:
            print('error#5')
            print(e)

    if temregistrosCTE:
        possuiregistrosEmissor = True
        try:
            text_nao_encontrado = 'Não foram encontrados registros para a consulta solicitada.'
            nenhumRegistroEmitidos = WebDriverWait(driver, 5).until(
                EC.presence_of_element_located((By.XPATH, f"//*[text()='{text_nao_encontrado}']")))
            if nenhumRegistroEmitidos:
                pasta_destino = f"{pastaArquivos}/CTe-Sem-Emissoes.png"
                if os.path.exists(pasta_destino):
                    os.remove(pasta_destino)
                driver.save_screenshot(pasta_destino)
                possuiregistrosEmissor = False
                includeLogData(nome_thread,
                               f'CTe - {name_company}',
                               f'Pessoa não possui emissões de CTe.',
                               f'{cnpj_cpf}',
                               'SEFAZ',
                               'warning-gradient',
                               'ATENÇÃO',
                               'warning-gradient')
        except Exception as e:
            sleep(0.2)

        if possuiregistrosEmissor:
            try:
                CampoDownload = WebDriverWait(driver, 5).until(
                    EC.presence_of_element_located((By.XPATH, '//*[@id="btnGerarExcelConsulta"]')))
                actions.move_to_element(CampoDownload)
                CampoDownload.click()
            except Exception as e:
                print('error#6')
                print(e)

            downloaded = False
            arquivo = fr'{pastaArquivos}\ConsultaCteEmitidoRecebido.xlsx'
            # Achado ao vivo em 01/10/2026: esse loop nao tinha timeout --
            # se o clique em CampoDownload falhasse (ver except acima,
            # "error#6"), o arquivo nunca seria baixado e essa thread
            # ficava presa aqui PARA SEMPRE (travou de verdade por mais
            # de 1h num agendamento real). Limite de 40s, igual os outros
            # downloads desse arquivo (esperar_e_renomear_arquivo usa 30s
            # por padrao).
            _deadline_download = time() + 40
            while not downloaded:
                if verify_downloaded(arquivo) is True:
                    downloaded = True
                elif time() > _deadline_download:
                    print(f"Timeout esperando download de CTe Emissor para {name_company} -- seguindo sem esse arquivo.")
                    _registrar_falha_parcial_documento(idAgendamento, id_company, name_company, 'CTE_EMISSOR')
                    break
                else:
                    downloaded = False
                sleep(1)
            if downloaded:
                arquivoEmissoes = fr'{pastaArquivos}\CT-e Emissor.xlsx'
                arquivos_filtrados = []
                arquivos_xlsx = glob.glob(os.path.join(pastaArquivos, '*.xlsx'))
                for arquivo in arquivos_xlsx:
                    if 'CT-e Emissor' in arquivo:
                        os.remove(arquivo)
                    elif 'CT-e Tomador' in arquivo:
                        os.remove(arquivo)
                    elif 'ConsultaCteEmitidoRecebido' in arquivo:
                        arquivos_filtrados.append(arquivo)

                for arquivo in arquivos_filtrados:
                    os.rename(arquivo, arquivoEmissoes)

                includeLogData(nome_thread,
                               f'CTe - {name_company}',
                               f'Arquivos (Excel) CTes emitidos baixado com sucesso.',
                               f'{cnpj_cpf}',
                               'SEFAZ',
                               'warning-gradient',
                               'SUCESSO',
                               'success-gradient')


def exec_CTE_TOMADOR(driver, nome_thread, tipo_exec, name_company, cnpj_cpf, idDoc, execMes, execAno, pastaArquivos, idAgendamento=None, id_company=None):
    actions = ActionChains(driver)
    temregistrosCTE = False
    if not temregistrosCTE:
        try:
            consultascte = 'https://www.sefaz.mt.gov.br/cte/portal/consultaremitidorecebido'
            if not abrir_url_sefaz(driver, consultascte, nome_thread):
                includeLogData(nome_thread,
                               f'CTe - {name_company}',
                               f'Erro ao carregar consulta de CTe (Sefaz).',
                               f'{cnpj_cpf}',
                               'SEFAZ',
                               'warning-gradient',
                               'ERRO',
                               'danger-gradient')
                temregistrosCTE = False
                return

            try:
                msg_erro = WebDriverWait(driver, 5).until(
                    EC.presence_of_element_located((By.CLASS_NAME, f"SEFAZ-FONT-MensagemErro")))
                if msg_erro:
                    pasta_destino = f"{pastaArquivos}/Erro CTE Sefaz.png"
                    if os.path.exists(pasta_destino):
                        os.remove(pasta_destino)
                    driver.save_screenshot(pasta_destino)

                includeLogData(nome_thread,
                               f'CTe - {name_company}',
                               f'Consulta de CTe fora do ar (Sefaz).',
                               f'{cnpj_cpf}',
                               'SEFAZ',
                               'warning-gradient',
                               'ERRO',
                               'danger-gradient')
                temregistrosCTE = False
            except Exception as e:
                pass

            campoTipo = WebDriverWait(driver, 5).until(EC.presence_of_element_located(
                (By.XPATH, '//*[@id="tipoConsulta"]')))

            selectTipo = Select(campoTipo)
            selectTipo.select_by_visible_text('Tomador')

            campoIdentificacao = WebDriverWait(driver, 5).until(EC.presence_of_element_located(
                (By.XPATH, '//*[@id="idenTomador"]')))
            selectIdentificacao = Select(campoIdentificacao)
            if tipo_exec == 'PJ':
                selectIdentificacao.select_by_visible_text('CNPJ')

                campoIdentificacaoInput = WebDriverWait(driver, 5).until(EC.presence_of_element_located(
                    (By.XPATH, '//*[@id="campoCnpjTomador"]')))

                campoIdentificacaoInput.send_keys(f"{idDoc}")
            elif tipo_exec == 'PF':
                selectIdentificacao.select_by_visible_text('CPF')

                campoIdentificacaoInput = WebDriverWait(driver, 5).until(EC.presence_of_element_located(
                    (By.XPATH, '//*[@id="campoCpfTomador"]')))

                campoIdentificacaoInput.send_keys(f"{idDoc}")

            sleep(0.5)
            mes = int(execMes)
            ano = int(execAno)
            inicio_mes = datetime(ano, mes, 1)
            if mes == 12:
                fim_mes = datetime(ano, mes, day=31)
            else:
                fim_mes = datetime(ano, mes + 1, 1) + timedelta(days=-1)
            inicio_mes = inicio_mes.strftime("%d/%m/%Y")
            fim_mes = fim_mes.strftime("%d/%m/%Y")

            actions.send_keys(Keys.TAB).perform()
            sleep(3)
            actions.send_keys(inicio_mes).perform()
            sleep(0.2)
            actions.send_keys(Keys.TAB).perform()
            sleep(0.2)
            actions.send_keys(fim_mes).perform()
            sleep(1)
            campoConsulta = WebDriverWait(driver, 30).until(
                EC.presence_of_element_located((By.XPATH, '//*[@id="btnConsultar"]')))
            campoConsulta.click()

            try:
                continua_carregando = True
                tempo_carregando = 0
                # Mesmo achado de 01/10/2026: sem isso, pagina presa em
                # "carregando" pra sempre faz esse while recarregar a
                # consulta e esperar mais 120s, de novo, pra sempre.
                # Maximo 3 recargas (~6min de espera total) antes de
                # desistir e seguir em frente.
                _recargas_totais = 0
                while continua_carregando:
                    carregando = WebDriverWait(driver, 2).until(
                        EC.presence_of_element_located((By.NAME, 'imgCarregando')))
                    if tempo_carregando < 120:
                        value_carregando = carregando.size['width']
                        if value_carregando > 0:
                            sleep(1)
                            tempo_carregando += 1
                        else:
                            continua_carregando = False
                    elif _recargas_totais >= 3:
                        print(f"Consulta de CTe nao carregou apos {_recargas_totais} recargas -- seguindo sem esse arquivo.")
                        continua_carregando = False
                    elif tempo_carregando >= 120:
                        on_consultas = False
                        # Achado junto com o loop infinito de download
                        # (01/10/2026): esse tambem nao tinha limite --
                        # abrir_url_sefaz falhando sempre, ou o elemento
                        # nunca aparecendo, prendia a thread aqui pra
                        # sempre. Maximo 10 tentativas.
                        for _tentativa_consulta in range(10):
                            try:
                                if not abrir_url_sefaz(driver, consultascte, nome_thread):
                                    continue
                                WebDriverWait(driver, 10).until(
                                    EC.presence_of_element_located(
                                        (By.XPATH, '//*[@id="tipoConsulta"]'))).click()
                                on_consultas = True
                                break
                            except TimeoutException:
                                continue
                        if not on_consultas:
                            print(f"Nao consegui reabrir a consulta de CTe apos 10 tentativas -- seguindo.")
                            _registrar_falha_parcial_documento(idAgendamento, id_company, name_company, 'CTE_TOMADOR')
                        sleep(0.2)
                        actions.send_keys(Keys.DOWN).perform()
                        sleep(0.2)
                        actions.send_keys(Keys.ENTER).perform()
                        sleep(0.2)
                        actions.send_keys(Keys.TAB).perform()
                        sleep(0.2)
                        actions.send_keys(Keys.DOWN).perform()
                        sleep(0.2)
                        actions.send_keys(Keys.DOWN).perform()
                        sleep(0.2)
                        actions.send_keys(Keys.TAB).perform()
                        sleep(0.2)
                        actions.send_keys(f'{idDoc}').perform()
                        sleep(0.5)
                        mes = int(execMes)
                        ano = int(execAno)
                        inicio_mes = datetime(ano, mes, 1)
                        if mes == 12:
                            fim_mes = datetime(ano, mes, day=31)
                        else:
                            fim_mes = datetime(ano, mes + 1, 1) + timedelta(days=-1)
                        inicio_mes = inicio_mes.strftime("%d/%m/%Y")
                        fim_mes = fim_mes.strftime("%d/%m/%Y")

                        actions.send_keys(Keys.TAB).perform()
                        sleep(3)
                        actions.send_keys(inicio_mes).perform()
                        sleep(0.2)
                        actions.send_keys(Keys.TAB).perform()
                        sleep(0.2)
                        actions.send_keys(fim_mes).perform()
                        sleep(1)
                        campoConsulta = WebDriverWait(driver, 10).until(
                            EC.presence_of_element_located((By.XPATH, '//*[@id="btnConsultar"]')))
                        campoConsulta.click()
                        tempo_carregando = 0
                        _recargas_totais += 1
                        continua_carregando = True
            except Exception as e:
                pass
            try:
                msg_erro = WebDriverWait(driver, 5).until(
                    EC.presence_of_element_located((By.CLASS_NAME, f"SEFAZ-FONT-MensagemErro")))
                if msg_erro:
                    pasta_destino = f"{pastaArquivos}/CTe-Sem Emissor e Tomador.png"
                    if os.path.exists(pasta_destino):
                        os.remove(pasta_destino)
                    driver.save_screenshot(pasta_destino)
                    temregistrosCTE = False

                includeLogData(nome_thread,
                               f'CTe - {name_company}',
                               f'Pessoa não possui CTes Emitidos/Tomados.',
                               f'{cnpj_cpf}',
                               'SEFAZ',
                               'warning-gradient',
                               'ATENÇÃO',
                               'warning-gradient')

                abrir_url_sefaz(driver, consultascte, nome_thread)
            except Exception as e:
                temregistrosCTE = True
        except Exception as e:
            print('error#5')

    if temregistrosCTE:
        possuiregistrosTomador = True
        try:
            text_nao_encontrado = 'Não foram encontrados registros para a consulta solicitada.'
            nenhumRegistroTomador = WebDriverWait(driver, 5).until(
                EC.presence_of_element_located((By.XPATH, f"//*[text()='{text_nao_encontrado}']")))
            if nenhumRegistroTomador:
                pasta_destino = f"{pastaArquivos}/CTe-Sem-Tomados.png"
                if os.path.exists(pasta_destino):
                    os.remove(pasta_destino)
                driver.save_screenshot(pasta_destino)
            possuiregistrosTomador = False
            driver.execute_script("document.body.style.zoom = '100%'")
            includeLogData(nome_thread,
                           f'CTe - {name_company}',
                           f'Pessoa não possui CTe tomados.',
                           f'{cnpj_cpf}',
                           'SEFAZ',
                           'warning-gradient',
                           'ATENÇÃO',
                           'warning-gradient')

        except Exception as e:
            sleep(0.2)
        if possuiregistrosTomador:
            try:
                CampoDownload = WebDriverWait(driver, 5).until(
                    EC.presence_of_element_located((By.XPATH, '//*[@id="btnGerarExcelConsulta"]')))
                CampoDownload.click()

                downloaded = False
                arquivo = fr'{pastaArquivos}\ConsultaCteEmitidoRecebido.xlsx'
                # Mesmo risco de loop infinito sem timeout do exec_CTE_EMISSOR
                # acima -- corrigido junto, 01/10/2026.
                _deadline_download = time() + 40
                while not downloaded:
                    if verify_downloaded(arquivo) is True:
                        downloaded = True
                    elif time() > _deadline_download:
                        print(f"Timeout esperando download de CTe Tomador para {name_company} -- seguindo sem esse arquivo.")
                        _registrar_falha_parcial_documento(idAgendamento, id_company, name_company, 'CTE_TOMADOR')
                        break
                    else:
                        downloaded = False
                    sleep(1)
                if downloaded:
                    arquivoTomador = fr'{pastaArquivos}\CT-e Tomador.xlsx'
                    if os.path.exists(arquivoTomador):
                        os.remove(arquivoTomador)
                    arquivos_filtrados = []
                    arquivos_xlsx = glob.glob(os.path.join(pastaArquivos, '*.xlsx'))
                    for arquivo in arquivos_xlsx:
                        if 'ConsultaCteEmitidoRecebido' in arquivo:
                            arquivos_filtrados.append(arquivo)

                    for arquivo in arquivos_filtrados:
                        os.rename(arquivo, arquivoTomador)

                    includeLogData(nome_thread,
                                   f'CTe - {name_company}',
                                   f'Arquivos (Excel) CTes tomados baixado com sucesso.',
                                   f'{cnpj_cpf}',
                                   'SEFAZ',
                                   'warning-gradient',
                                   'SUCESSO',
                                   'success-gradient')

            except Exception as e:
                includeLogData(nome_thread,
                               f'CTe - {name_company}',
                               f'Erro ao Consultar CTe Tomado ou lentidão encontrada (Sefaz).',
                               f'{cnpj_cpf}',
                               'SEFAZ',
                               'warning-gradient',
                               'ERRO',
                               'danger-gradient')


def exec_NFCE(driver, nome_thread, name_company, cnpj_cpf, ie, execMes, execAno, pastaArquivos):
 from selenium.common.exceptions import WebDriverException
 import time

 actions = ActionChains(driver)
 if not ie:
  includeLogData(
   nome_thread,
   f'NFCe - {name_company}',
   f'Pessoa não possui Inscrição Estadual cadastrada para retirar relatório de NFCE.',
   f'{cnpj_cpf}',
   'SEFAZ',
   'warning-gradient',
   'ERRO',
   'danger-gradient'
  )
  return

 # 1. Assumimos por padrão que existem registros até que se prove o contrário
 temregistrosNFC = True
 consultasnfce = 'https://www.sefaz.mt.gov.br/nfce/consultarnfceemitidas'

 try:
  if not abrir_url_sefaz(driver, consultasnfce, nome_thread):
   return

  inscricao_estadual = f'{ie}'
  driver.find_element(By.XPATH, '//*[@id="numrInscEstd"]').send_keys(inscricao_estadual)
  sleep(0.2)

  mes = int(execMes)
  ano = int(execAno)

  # A página real (confirmado ao vivo em 01/09/2026 via diagnóstico) tem
  # UM SÓ campo de período, id="mesAno" -- não um início/fim de data como
  # o código antigo assumia. Mandar Tab às cegas + duas datas completas
  # (DD/MM/AAAA) nesse campo único é exatamente o que gerava o alerta
  # "mes/ano é inválido" (confirmado testando maio E agosto/2026, sempre
  # o mesmo erro -- não era o período estar velho, era o campo errado).
  # Preenche direto pelo id, formato MM/AAAA.
  campo_mes_ano = driver.find_element(By.ID, "mesAno")
  campo_mes_ano.clear()
  campo_mes_ano.send_keys(f"{mes:02d}/{ano}")
  sleep(1)

  # 02/12/2026: a SEFAZ removeu o botao "Exportar Excel" (bttnExcel). Agora o
  # proprio CONSULTAR dispara o download do ZIP. Limpa ZIPs antigos de NFC-e
  # ANTES de consultar -- antes a limpeza era feita depois e apagava o ZIP
  # recem-baixado, deixando todas as empresas com NFC-e sem arquivo.
  for arquivo in glob.glob(os.path.join(pastaArquivos, '*.zip')):
   if 'ConsultaNFCeEmitidas' in arquivo:
    os.remove(arquivo)
  arquivos_antes_consulta = set(os.listdir(pastaArquivos))

  campoConsulta = WebDriverWait(driver, 10).until(
   EC.presence_of_element_located((By.NAME, "bttnConsultar"))
  )
  campoConsulta.click()
  print("Consulta de NFC-e enviada. Verificando retornos...")
  sleep(2)

  # 2. Verificação de Alerta (Inscrição Inválida)
  try:
   alerta = Alert(driver)
   text_erro = alerta.text
   print(f"Alerta detectado: {text_erro}")
   includeLogData(
    nome_thread,
    f'NFCe - {name_company}',
    f'Alerta SEFAZ: {text_erro}',
    f'{cnpj_cpf}',
    'SEFAZ',
    'warning-gradient',
    'ERRO',
    'danger-gradient'
   )
   alerta.accept()
   temregistrosNFC = False
  except Exception:
   # Sem alertas na tela, prossegue
   pass

  # 3. Verificação de Mensagem de Erro na Página (Se o alerta não pegou)
  if temregistrosNFC:
   try:
    msg_erro_el = WebDriverWait(driver, 4).until(
     EC.presence_of_element_located((By.CLASS_NAME, "SEFAZ-FONT-MensagemErro"))
    )
    msg_erro = (msg_erro_el.get_attribute("textContent") or "").strip()
    print(f"Mensagem de erro SEFAZ detectada na tela: {msg_erro}")

    if 'Nenhuma NFC-e Emitida' in msg_erro or 'Contabilista não representa' in msg_erro:
     pasta_destino = f"{pastaArquivos}/NFCe-Sem Emissoes.png"
     if os.path.exists(pasta_destino):
      os.remove(pasta_destino)
     driver.save_screenshot(pasta_destino)
     temregistrosNFC = False

    elif 'Conjunto de Resultados Fechado' in msg_erro:
     # erro interno da SEFAZ ("Conjunto de Resultados Fechado: findColumn"): a consulta nao
     # devolveu tabela, entao nao ha o que baixar. Antes seguia pro download e estourava
     # timeout como "Erro ao baixar NFC-e" (67 empresas em 01/11/2026).
     temregistrosNFC = False
     msg_erro = f'{msg_erro} (erro interno da SEFAZ; reprocessar depois)'

    includeLogData(
     nome_thread,
     f'NFCe - {name_company}',
     f'{msg_erro}',
     f'{cnpj_cpf}',
     'SEFAZ',
     'warning-gradient',
     'ATENÇÃO',
     'warning-gradient'
    )
    # Retorna para a página de consulta limpa
    abrir_url_sefaz(driver, consultasnfce, nome_thread)

   except Exception:
    # Nenhuma mensagem de erro localizada. Significa que a tabela de registros carregou!
    print("Nenhuma mensagem de erro na tela. Registros de NFC-e localizados!")
    temregistrosNFC = True

 except WebDriverException as e:
  # Confirmado ao vivo em 01/09/2026: isso relançava sem logar nada,
  # matando a THREAD INTEIRA do lote (o driver é compartilhado por
  # todas as empresas -- ver MainExecution_Juridica_Padrao) sem
  # nenhum rastro no logData. Trata igual a exceção genérica logo
  # abaixo -- WebDriverException aqui normalmente é só "elemento não
  # apareceu a tempo" (TimeoutException é subclasse), não motivo pra
  # derrubar o lote inteiro.
  print(f"WebDriverException ao processar consulta de NFC-e: {e}")
  temregistrosNFC = False
 except Exception as e:
  print(f"Erro ao processar consulta de NFC-e: {e}")
  temregistrosNFC = False

 # 4. Executa o Download se existirem registros
 if temregistrosNFC:
  try:
   # Desde 02/12/2026 o download ja foi disparado pelo CONSULTAR (ver acima).
   # Compara com a pasta de ANTES da consulta. So por garantia, se o botao
   # antigo bttnExcel ainda existir em alguma variacao da pagina, clica nele.
   arquivos_antes = locals().get('arquivos_antes_consulta') or set()
   botoes_excel = driver.find_elements(By.ID, 'bttnExcel')
   if botoes_excel:
    print("Botao antigo de exportar NFC-e presente -- clicando.")
    try:
     click_element_cdp(driver, botoes_excel[0])
    except Exception:
     botoes_excel[0].click()

   # Aguarda o download iniciar (surgimento de um arquivo temporário do Chrome)
   print("Aguardando o download automatico do ZIP de NFC-e...")
   download_iniciou = False
   tempo_inicial = time.time()
   timeout_inicio = 90  # a SEFAZ gera o ZIP no servidor antes de enviar

   while (time.time() - tempo_inicial) < timeout_inicio:
    arquivos_agora = set(os.listdir(pastaArquivos))
    novos_arquivos = arquivos_agora - arquivos_antes
    if novos_arquivos:
     for arq in novos_arquivos:
      # Se surgiu o arquivo temporário ou o próprio ZIP
      if arq.endswith('.crdownload') or arq.endswith('.tmp') or 'ConsultaNFCeEmitidas' in arq:
       download_iniciou = True
       print(f"Download iniciado detectado: {arq}")
       break
    if download_iniciou:
     break
    time.sleep(0.5)

   if not download_iniciou:
    raise Exception("O download do ZIP de NFC-e não foi iniciado pelo Chrome no tempo limite.")

   # Aguarda o download terminar (espera o arquivo temporário .crdownload sumir)
   print("Download em andamento... Aguardando conclusão.")
   download_concluido = False
   tempo_inicial = time.time()
   timeout_conclusao = 60  # Até 60 segundos para baixar o ZIP completo

   while (time.time() - tempo_inicial) < timeout_conclusao:
    arquivos_pasta = os.listdir(pastaArquivos)
    # Verifica se ainda existem arquivos temporários ativos
    temporarios = [f for f in arquivos_pasta if f.endswith('.crdownload') or f.endswith('.tmp')]

    if not temporarios:
     # Se não há temporários, confirma se o ZIP final está na pasta
     arquivos_zip = glob.glob(os.path.join(pastaArquivos, '*.zip'))
     for arquivo in arquivos_zip:
      if 'ConsultaNFCeEmitidas' in os.path.basename(arquivo):
       if verify_downloaded(arquivo):
        download_concluido = True
        print("Download concluído com sucesso!")
        break
    if download_concluido:
     break
    time.sleep(1.0)

   if not download_concluido:
    raise Exception("Timeout: O download do ZIP de NFC-e iniciou, mas não terminou a tempo.")

  except Exception as e:
   # Confirmado ao vivo em 01/09/2026: os dois "raise" aqui (inclusive
   # o de WebDriverException, sem log nenhum) propagavam pra fora de
   # exec_NFCE, sem ninguém pegando no loop de MainExecution_Juridica_Padrao
   # (chamada sem try/except) -- a exceção matava a THREAD INTEIRA do
   # lote, sem nenhum rastro no logData, silenciosamente. Uma empresa
   # sem botão de Excel (ou timeout baixando) não é motivo pra
   # derrubar as outras 700+ da fila -- loga e retorna, deixando o
   # loop seguir pra próxima empresa.
   print(f"Erro ao baixar NFC-e: {e}")
   diagnosticar_estado_pagina(driver, nome_thread, f"nfce_erro_{cnpj_cpf}")
   includeLogData(
    nome_thread,
    f'NFCe - {name_company}',
    f'Erro ao baixar NFC-e: {e}',
    f'{cnpj_cpf}',
    'SEFAZ',
    'warning-gradient',
    'ERRO',
    'danger-gradient'
   )
   return

  # Remove planilhas antigas para evitar conflito de nomes
  NomeParcialPlanilha = 'Planilha'
  arquivos_planilha_remover = glob.glob(os.path.join(pastaArquivos, '*.xls'))
  for arquivo in arquivos_planilha_remover:
   if NomeParcialPlanilha in arquivo or 'NFCe Emitidas' in arquivo:
    if os.path.exists(arquivo):
     os.remove(arquivo)

  # Extrai o ZIP recém-baixado
  arquivos_zip = glob.glob(os.path.join(pastaArquivos, '*.zip'))
  for arquivo in arquivos_zip:
   if 'ConsultaNFCeEmitidas' in os.path.basename(arquivo):
    try:
     with zipfile.ZipFile(arquivo, 'r') as nome_zip:
      nome_zip.extractall(path=pastaArquivos, pwd=None)
     print(f"ZIP de NFC-e extraído com sucesso.")
     os.remove(arquivo)  # Deleta o ZIP após extrair
    except Exception as ze:
     print(f"Erro ao extrair ZIP de NFC-e: {ze}")

  # Renomeia a planilha extraída para o nome padrão do sistema
  arquivos_planilha = glob.glob(os.path.join(pastaArquivos, '*.xls'))
  for arquivo_planilha in arquivos_planilha:
   if NomeParcialPlanilha in os.path.basename(arquivo_planilha):
    novo_nome_planilha = fr'{pastaArquivos}\NFCe Emitidas.xls'
    try:
     if os.path.exists(novo_nome_planilha):
      os.remove(novo_nome_planilha)
     os.rename(arquivo_planilha, novo_nome_planilha)
     print(f"Planilha renomeada para: {novo_nome_planilha}")
    except Exception as re:
     print(f"Erro ao renomear planilha de NFC-e: {re}")

  includeLogData(
   nome_thread,
   f'NFCe - {name_company}',
   f'Arquivos (Excel) NFCes Emitidas Baixado com sucesso.',
   f'{cnpj_cpf}',
   'SEFAZ',
   'warning-gradient',
   'SUCESSO',
   'success-gradient'
  )
