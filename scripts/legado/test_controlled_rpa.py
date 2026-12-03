import os
import sys
import time
import threading

sys.path.append(r"C:\Onix\Onix")

from onix import app
from OnixWeb.addons.models import PessoaFisica
from OnixWeb.rpautomation.sefaz.MT import exec_NFE_SAIDA, exec_NFE_ENTRADA

from selenium import webdriver
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.chrome.options import Options
from webdriver_manager.chrome import ChromeDriverManager
from selenium_stealth import stealth

def IniciarDriverControlled():
    chrome_options = Options()
    chrome_options.add_argument("start-maximized")
    chrome_options.add_argument('--disable-blink-features=AutomationControlled')
    chrome_options.add_argument('--disable-extensions')
    chrome_options.add_experimental_option("excludeSwitches", ["enable-automation"])
    chrome_options.add_experimental_option('useAutomationExtension', False)
    
    root_path = r"C:\Onix\Onix"
    chrome_extension_path = os.path.join(
        root_path, "OnixWeb", "rpautomation", "dependencias", "chrome_extension"
    )
    chrome_options.add_argument(f'load-extension={chrome_extension_path}')
    
    prefs = {
        "plugins.plugins_list": [{"enabled": True, "name": "Chrome PDF Viewer"}],
        "plugins.always_open_pdf_externally": True,
        "credentials_enable_service": False,
        "download.prompt_for_download": False,
        "download.directory_upgrade": True,
        "profile.password_manager_enabled": False
    }
    chrome_options.add_experimental_option('prefs', prefs)
    
    service = Service(ChromeDriverManager().install())
    driver = webdriver.Chrome(service=service, options=chrome_options)
    
    stealth(
        driver,
        languages=["pt-BR", "pt"],
        vendor="Google Inc.",
        platform="Win32",
        webgl_vendor="Intel Inc.",
        renderer="Intel Iris OpenGL Engine",
        fix_hairline=True,
    )
    
    user_agent = (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36"
    )
    driver.execute_cdp_cmd("Network.setUserAgentOverride", {"userAgent": user_agent})
    
    return driver

def run_controlled_test():
    nome_thread = "ControlledTestThread"
    threading.current_thread().name = nome_thread
    
    print("\n--- INICIANDO TESTE CONTROLADO DO AGENTE ---")
    print("Buscando dados da empresa 51 (Pessoa Física)...")
    
    with app.app_context():
        pessoa = PessoaFisica.query.filter_by(id=51).first()
        if not pessoa:
            print("ERRO: Empresa com ID 51 não encontrada no banco de dados.")
            return
        
        name_company = pessoa.name
        cnpj_cpf = pessoa.cnpj_cpf
        ie = pessoa.ie
        
    print(f"Empresa Carregada: {name_company}")
    print(f"CPF: {cnpj_cpf}")
    print(f"IE: {ie}")
    
    # Paths matching MT.py exactly
    anoExec = "2026"
    mesExec = "05"
    root_path = r"C:\Onix\Onix"
    pastaArquivos = os.path.join(
        root_path, "OnixWeb", "rpautomation", "transactionFiles", nome_thread, name_company, "RURAL", anoExec, mesExec, "Relatórios"
    )
    os.makedirs(pastaArquivos, exist_ok=True)
    print(f"Diretório de Downloads: {pastaArquivos}")
    
    print("\nAbrindo navegador Chrome com Selenium...")
    driver = IniciarDriverControlled()
    
    try:
        # Set download behavior
        driver.execute_cdp_cmd(
            'Page.setDownloadBehavior',
            {'behavior': 'allow', 'downloadPath': rf'{pastaArquivos}'}
        )
        
        # Navigate to login page
        sefaz_login_url = 'https://www.sefaz.mt.gov.br/acesso/pages/login/login.xhtml'
        print(f"Navegando para: {sefaz_login_url}")
        driver.get(sefaz_login_url)
        
        print("\n" + "="*80)
        print("INSTRUÇÕES PARA O USUÁRIO:")
        print("1. Selecione o seu Certificado Digital na tela do Chrome que acabou de abrir.")
        print("2. Faça o login manualmente.")
        print("3. Aguarde chegar na página inicial logada.")
        print("="*80)
        
        # Wait until user reaches initial logged in page or current url changes to paginainicial
        print("Aguardando login do usuário na aba do Chrome...")
        logged_in = False
        for _ in range(300): # Up to 5 minutes
            try:
                current_url = driver.current_url
                if "paginainicial.xhtml" in current_url or "home" in current_url:
                    print(f"✓ Login detectado! URL atual: {current_url}")
                    logged_in = True
                    break
            except Exception:
                pass
            time.sleep(1)
            
        if not logged_in:
            print("Tempo limite esgotado. Aguardando login manual... Pressione ENTER no console para prosseguir se já estiver logado.")
            input("Pressione ENTER para continuar após estar logado...")
            
        print("\n--- INICIANDO PROCESSO AUTOMÁTICO DE NFE SAÍDA (PF) ---")
        try:
            exec_NFE_SAIDA(
                driver=driver,
                nome_thread=nome_thread,
                tipo_exec="PF",
                name_company=name_company,
                cnpj_cpf=cnpj_cpf,
                idDoc=ie, # idDoc is IE for PF
                execMes=mesExec,
                execAno=anoExec,
                pastaArquivos=pastaArquivos
            )
            print("✓ Processo de NFe Saída concluído.")
        except Exception as e:
            print(f"❌ Erro durante NFe Saída: {e}")
            import traceback
            traceback.print_exc()
            
        print("\n--- INICIANDO PROCESSO AUTOMÁTICO DE NFE ENTRADA (PF) ---")
        try:
            exec_NFE_ENTRADA(
                driver=driver,
                nome_thread=nome_thread,
                tipo_exec="PF",
                name_company=name_company,
                cnpj_cpf=cnpj_cpf,
                idDoc=ie, # idDoc is IE for PF
                execMes=mesExec,
                execAno=anoExec,
                pastaArquivos=pastaArquivos
            )
            print("✓ Processo de NFe Entrada concluído.")
        except Exception as e:
            print(f"❌ Erro durante NFe Entrada: {e}")
            import traceback
            traceback.print_exc()
            
        print("\nTeste concluído! Verifique a pasta de saída para confirmar os relatórios.")
        
    finally:
        print("\nAguardando 10 segundos antes de fechar o Chrome...")
        time.sleep(10)
        try:
            driver.quit()
        except Exception:
            pass
        print("Navegador fechado. Teste Finalizado.")

if __name__ == "__main__":
    run_controlled_test()
