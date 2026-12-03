"""
Teste de Login SEFAZ-MT - Sessão Persistente com Backoff Inteligente
====================================================================
Estratégia:
  1. Um ÚNICO navegador é mantido aberto durante toda a execução
  2. Retries de captcha são feitos NA MESMA PÁGINA (sem recarregar)
  3. Recarregamento da página só ocorre quando absolutamente necessário
  4. Backoff progressivo longo quando o WAF bloqueia
  5. Remove --host-resolver-rules para usar DNS normal (ambos os IPs
     retornam o mesmo F5 challenge, então o mapeamento direto não ajuda)
"""
import os
import sys
import time
import re
import random
from datetime import datetime

try:
    from selenium import webdriver
    from selenium.webdriver.chrome.service import Service
    from selenium.webdriver.chrome.options import Options
    from selenium.webdriver.common.by import By
    from selenium.webdriver.support.wait import WebDriverWait
    from selenium.webdriver.support import expected_conditions as EC
    from selenium.webdriver.common.action_chains import ActionChains
    from selenium.webdriver.common.keys import Keys
    from selenium.common import TimeoutException, WebDriverException
except ImportError:
    print("ERROR: selenium is not installed.")
    sys.exit(1)

root_path = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, root_path)

from onix import app
from OnixWeb.addons.models import Empresas
from OnixWeb.rpautomation.sefaz.MT import (
    resolver_captcha_base64,
    pagina_tem_erro_conexao,
    obter_versao_chrome,
    obter_versao_chromedriver,
)

SEFAZ_LOGIN_URL = "https://www.sefaz.mt.gov.br/acesso/pages/login/login.xhtml"
SEFAZ_HOME_URL  = "https://www.sefaz.mt.gov.br/acesso/pages/paginainicial.xhtml"
DEBUG_DIR       = os.path.join(root_path, "debug_sefaz")
os.makedirs(DEBUG_DIR, exist_ok=True)


from selenium_stealth import stealth

def criar_driver():
    """Cria UMA instância do Chrome com configurações anti-detecção."""
    chrome_driver_path = os.path.join(
        root_path, r"OnixWeb\rpautomation\dependencias\chromedriver\chromedriver.exe"
    )
    service = Service(chrome_driver_path)
    opts = Options()

    opts.add_argument("--start-maximized")
    opts.add_argument("--no-first-run")
    opts.add_argument("--no-default-browser-check")
    opts.add_argument("--disable-popup-blocking")
    opts.add_argument("--disable-notifications")
    opts.add_argument("--remote-debugging-port=0")
    opts.add_argument("--disable-blink-features=AutomationControlled")
    opts.add_argument("--disable-extensions")
    opts.add_experimental_option("excludeSwitches", ["enable-automation"])
    opts.add_experimental_option("useAutomationExtension", False)

    # Perfil persistente — mantém cookies do F5 entre navegações
    profile_dir = os.path.join(root_path, "chrome_profiles", "SefazPersistente")
    os.makedirs(profile_dir, exist_ok=True)
    opts.add_argument(f"--user-data-dir={profile_dir}")

    prefs = {
        "plugins.always_open_pdf_externally": True,
        "credentials_enable_service": False,
        "download.prompt_for_download": False,
        "profile.password_manager_enabled": False,
    }
    opts.add_experimental_option("prefs", prefs)

    driver = webdriver.Chrome(service=service, options=opts)

    # Apply selenium-stealth to hide webdriver indicators
    stealth(
        driver,
        languages=["pt-BR", "pt"],
        vendor="Google Inc.",
        platform="Win32",
        webgl_vendor="Intel Inc.",
        renderer="Intel Iris OpenGL Engine",
        fix_hairline=True,
    )

    return driver


def click_element_cdp(driver, element):
    """Executa um clique nativo do mouse via CDP (isTrusted = True)."""
    # Scroll the element into view
    driver.execute_script("arguments[0].scrollIntoView({block: 'center'});", element)
    time.sleep(0.3)
    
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
    time.sleep(0.1)
    
    # Mouse press
    driver.execute_cdp_cmd("Input.dispatchMouseEvent", {
        "type": "mousePressed",
        "button": "left",
        "clickCount": 1,
        "x": x,
        "y": y
    })
    time.sleep(0.1)
    
    # Mouse release
    driver.execute_cdp_cmd("Input.dispatchMouseEvent", {
        "type": "mouseReleased",
        "button": "left",
        "clickCount": 1,
        "x": x,
        "y": y
    })
    time.sleep(0.1)


def navegar_com_retry(driver, url, max_tentativas=5):
    """
    Navega para a URL. Se der ERR_CONNECTION_RESET, espera com backoff
    e tenta novamente SEM recriar o driver (mantém cookies/sessão).
    Retorna True se conseguiu, False se esgotou tentativas.
    """
    for tent in range(1, max_tentativas + 1):
        try:
            driver.set_page_load_timeout(60)
            driver.get(url)
            # Espera longa para o desafio F5 resolver (JS challenge + cookie set)
            wait = random.uniform(4.0, 7.0)
            print(f"  Esperando {wait:.1f}s para F5 JS challenge assentar...")
            time.sleep(wait)

            if pagina_tem_erro_conexao(driver):
                backoff = min(15 * tent, 60) + random.uniform(5, 15)
                print(f"  [Tentativa {tent}/{max_tentativas}] Conexão resetada. Backoff de {backoff:.0f}s...")
                time.sleep(backoff)
                continue

            # Página carregou sem erro
            return True

        except (TimeoutException, WebDriverException) as e:
            backoff = min(20 * tent, 90) + random.uniform(5, 15)
            print(f"  [Tentativa {tent}/{max_tentativas}] Erro: {str(e)[:80]}. Backoff de {backoff:.0f}s...")
            time.sleep(backoff)
            try:
                driver.execute_script("window.stop();")
            except Exception:
                pass

    return False


def tentar_login_na_pagina(driver, login, senha):
    """
    Tenta resolver captcha e submeter o formulário de login
    NA PÁGINA JÁ CARREGADA. Retorna: 'sucesso', 'captcha_errado', 'reset', 'erro'.
    """
    try:
        # Selecionar tipo Contabilista
        select_label = WebDriverWait(driver, 10).until(
            EC.element_to_be_clickable((By.XPATH, '//*[@id="formLogin:selectTipoUsuario_label"]'))
        )
        click_element_cdp(driver, select_label)
        time.sleep(random.uniform(0.5, 1.0))

        select_option = WebDriverWait(driver, 10).until(
            EC.element_to_be_clickable((By.XPATH, '//*[@id="formLogin:selectTipoUsuario_1"]'))
        )
        click_element_cdp(driver, select_option)
        time.sleep(random.uniform(1.0, 2.0))

        # Obter o src atual antes de atualizar
        old_src = ""
        try:
            img_element = driver.find_element(By.XPATH, '//*[@id="formLogin:superPanel"]/div[3]/div/img')
            old_src = img_element.get_attribute("src") or ""
        except Exception:
            pass

        # Atualizar captcha
        try:
            btn_refresh = driver.find_element(
                By.XPATH, "//*[text()='Clique aqui se não visualizar a imagem.']"
            )
            click_element_cdp(driver, btn_refresh)
            time.sleep(random.uniform(1.0, 2.0))
        except Exception:
            pass

        # Obter imagem do captcha (esperando carregar além do placeholder e mudar do anterior)
        base64_link = ""
        for i in range(50):  # Espera até 5 segundos
            try:
                img_element = WebDriverWait(driver, 10).until(
                    EC.presence_of_element_located(
                        (By.XPATH, '//*[@id="formLogin:superPanel"]/div[3]/div/img')
                    )
                )
                src = img_element.get_attribute("src") or ""
                if len(src) > 1000 and src.startswith("data:image/") and src != old_src:
                    base64_link = src
                    break
            except Exception:
                pass
            time.sleep(0.1)

        if not base64_link:
            print("  Erro: não foi possível carregar uma imagem de captcha válida (ficou no placeholder).")
            return "captcha_errado"

        captcha_val = resolver_captcha_base64(base64_link, "TestePersistente")
        if not captcha_val:
            print("  OCR não conseguiu resolver o captcha.")
            return "captcha_errado"

        print(f"  Captcha resolvido: '{captcha_val}'")
        time.sleep(random.uniform(0.5, 1.0))

        # Preencher Login
        inp_login = driver.find_element(By.XPATH, '//*[@id="formLogin:inputLogin"]')
        inp_login.clear()
        for ch in login:
            inp_login.send_keys(ch)
            time.sleep(random.uniform(0.06, 0.14))
        time.sleep(random.uniform(0.4, 0.8))

        # Preencher Senha
        inp_senha = driver.find_element(By.XPATH, '//*[@id="formLogin:inputSenha"]')
        inp_senha.clear()
        for ch in senha:
            inp_senha.send_keys(ch)
            time.sleep(random.uniform(0.06, 0.14))
        time.sleep(random.uniform(0.4, 0.8))

        # Preencher Captcha
        inp_captcha = driver.find_element(By.XPATH, '//*[@id="formLogin:inputCaptcha"]')
        inp_captcha.clear()
        for ch in captcha_val:
            inp_captcha.send_keys(ch)
            time.sleep(random.uniform(0.06, 0.14))
        time.sleep(random.uniform(0.8, 1.5))

        # Clicar no botão Efetuar Login
        submit_btn = WebDriverWait(driver, 10).until(
            EC.element_to_be_clickable(
                (By.XPATH, "//button[contains(@class, 'btnPadrao')]")
            )
        )
        click_element_cdp(driver, submit_btn)

        print("  Formulário submetido. Aguardando resposta...")
        time.sleep(random.uniform(3.0, 5.0))

        # Verificar resultado
        current_url = driver.current_url or ""

        if "paginainicial.xhtml" in current_url:
            return "sucesso"

        if pagina_tem_erro_conexao(driver):
            return "reset"

        # Verificar mensagens de erro na página (captcha errado, login inválido etc)
        try:
            body = driver.find_element(By.TAG_NAME, "body").text or ""
            body_lower = body.lower()
            if "login.xhtml" in current_url:
                # Ainda na página de login = captcha ou credencial errada
                print(f"  Ainda na página de login. Texto: {body.strip()[:120]}")
                return "captcha_errado"
        except Exception:
            pass

        return "captcha_errado"

    except (TimeoutException, WebDriverException) as e:
        err_msg = str(e)
        if "ERR_CONNECTION_RESET" in err_msg or "net::" in err_msg:
            return "reset"
        print(f"  Erro inesperado: {err_msg[:100]}")
        return "erro"
    except Exception as e:
        print(f"  Erro inesperado: {e}")
        return "erro"


def main():
    print("=" * 60)
    print("SEFAZ-MT LOGIN - SESSÃO PERSISTENTE COM BACKOFF INTELIGENTE")
    print("=" * 60)

    # 1. Credenciais
    print("\n[1] Buscando credenciais...")
    with app.app_context():
        empresa = Empresas.query.filter_by(id=2).first()
        if not empresa:
            print("ERROR: Empresa ID 2 não encontrada.")
            return
        login_db = empresa.login_contabilista
        senha = empresa.senha_contabilista
        print(f"  Empresa: {empresa.nome}")
        print(f"  Login DB: '{login_db}'")

    if not login_db or not senha:
        print("ERROR: Credenciais não definidas.")
        return

    # Variantes do login (Priorizar a versão com "oo" minúsculo recomendada pelo usuário)
    logins = []
    
    login_lower_o = login_db.replace("O", "o")
    if login_lower_o not in logins:
        logins.append(login_lower_o)
        
    if login_db not in logins:
        logins.append(login_db)
        
    login_numerico = login_db.replace("O", "0").replace("o", "0")
    if login_numerico not in logins:
        logins.append(login_numerico)
        
    print(f"  Logins a testar: {logins}")

    # 2. Criar driver UMA VEZ
    print("\n[2] Criando navegador (sessão persistente)...")
    driver = criar_driver()
    print("  Driver criado com sucesso.")

    tentativa = 0
    resets_consecutivos = 0
    MAX_RESETS_ANTES_DE_RECRIAR = 8

    try:
        while True:
            tentativa += 1
            login_atual = logins[(tentativa - 1) % len(logins)]
            print(f"\n{'='*50}")
            print(f"TENTATIVA #{tentativa} | Login: '{login_atual}'")
            print(f"{'='*50}")

            # Navegar para a página de login apenas se necessário
            current_url = ""
            try:
                current_url = driver.current_url or ""
            except Exception:
                pass
                
            if "login.xhtml" not in current_url or pagina_tem_erro_conexao(driver):
                print("[3] Navegando para página de login...")
                if not navegar_com_retry(driver, SEFAZ_LOGIN_URL):
                    resets_consecutivos += 1
                    print(f"  Falha total na navegação. Resets consecutivos: {resets_consecutivos}")

                    if resets_consecutivos >= MAX_RESETS_ANTES_DE_RECRIAR:
                        # Possível que o WAF tenha bloqueado esta sessão TLS
                        print(f"  {MAX_RESETS_ANTES_DE_RECRIAR} resets consecutivos. Recriando driver com nova sessão...")
                        try:
                            driver.quit()
                        except Exception:
                            pass
                        big_wait = random.uniform(120, 180)
                        print(f"  Aguardando {big_wait:.0f}s antes de recriar o driver...")
                        time.sleep(big_wait)
                        driver = criar_driver()
                        resets_consecutivos = 0

                    continue

            # Página carregou! Resetar contador de resets
            resets_consecutivos = 0

            # Tentar o login
            print("[4] Tentando login...")
            resultado = tentar_login_na_pagina(driver, login_atual, senha)

            if resultado == "sucesso":
                print("\n" + "*" * 40)
                print("SUCESSO! LOGIN EFETUADO COM SUCESSO NA SEFAZ-MT!")
                print(f"URL: {driver.current_url}")
                print("*" * 40)

                ts = datetime.now().strftime("%Y%m%d_%H%M%S")
                driver.save_screenshot(os.path.join(DEBUG_DIR, f"sucesso_login_{ts}.png"))
                with open(os.path.join(DEBUG_DIR, f"sucesso_login_{ts}.html"), "w", encoding="utf-8") as f:
                    f.write(driver.page_source)
                print(f"  Screenshot e HTML salvos em debug_sefaz/")
                break

            elif resultado == "captcha_errado":
                # Captcha errado ou OCR falhou — tentar novamente rapidamente
                # mas com um respiro humano
                wait = random.uniform(3.0, 6.0)
                print(f"  Captcha/login falhou. Respiro de {wait:.1f}s...")
                time.sleep(wait)
                # NÃO recriar o driver, NÃO esperar muito — a sessão está boa

            elif resultado == "reset":
                resets_consecutivos += 1
                backoff = min(30 + 15 * resets_consecutivos, 120) + random.uniform(5, 20)
                print(f"  Conexão resetada após submit. Backoff de {backoff:.0f}s... (resets: {resets_consecutivos})")
                time.sleep(backoff)

                if resets_consecutivos >= MAX_RESETS_ANTES_DE_RECRIAR:
                    print(f"  Muitos resets. Recriando driver...")
                    try:
                        driver.quit()
                    except Exception:
                        pass
                    big_wait = random.uniform(120, 180)
                    print(f"  Aguardando {big_wait:.0f}s...")
                    time.sleep(big_wait)
                    driver = criar_driver()
                    resets_consecutivos = 0

            else:  # "erro"
                wait = random.uniform(8.0, 15.0)
                print(f"  Erro genérico. Esperando {wait:.1f}s...")
                time.sleep(wait)

    except KeyboardInterrupt:
        print("\nInterrompido pelo usuário.")

    finally:
        print("\nFechando navegador...")
        try:
            driver.quit()
        except Exception:
            pass
        print("Teste concluído.")


if __name__ == "__main__":
    main()
