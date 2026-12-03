import sys, time
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass
sys.path.insert(0, r"c:\Onix\Onix")

from OnixWeb.rpautomation.prefeituras.MT_1 import (
    IniciarDriver, _preparar_pagina_certificado_pva, _selecionar_contribuinte,
)
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.common.by import By
from selenium.common.exceptions import NoAlertPresentException
from selenium.webdriver.common.alert import Alert

CNPJ_TESTE = "14497919000147"
URL_GUIA_CONSULTAR = "https://iss.primaveradoleste.mt.gov.br/issweb/paginas/admin/guia/consultar"
DEBUG_DIR = r"C:\Onix\Onix\debug_sefaz"


def checar_alerta(driver, rotulo):
    try:
        alerta = Alert(driver)
        texto = alerta.text
        print(f"  >>> ALERTA/POPUP em '{rotulo}': {texto}")
        alerta.accept()
        return texto
    except NoAlertPresentException:
        return None


def clicar_js(driver, el):
    driver.execute_script("arguments[0].scrollIntoView({block:'center'});", el)
    driver.execute_script("arguments[0].click();", el)


driver = IniciarDriver(headless=False)
try:
    _preparar_pagina_certificado_pva(driver, "diag-consultar2")
    print("Esperando voce logar (clique real no certificado)...")
    logado = False
    for _ in range(150):
        time.sleep(4)
        if "/paginas/login" not in driver.current_url:
            logado = True
            break
        print(".", end="", flush=True)
    print()
    if not logado:
        print("Timeout sem login.")
        sys.exit(1)

    print(f"Login detectado! Selecionando contribuinte {CNPJ_TESTE}...")
    if not _selecionar_contribuinte(driver, "diag-consultar2", CNPJ_TESTE):
        print("Falhou ao selecionar contribuinte.")
        sys.exit(1)

    print(f"Indo pra {URL_GUIA_CONSULTAR}...")
    driver.get(URL_GUIA_CONSULTAR)
    time.sleep(3)

    # Marca TODAS as situacoes (Em Aberto ja vem marcado por padrao;
    # marca Quitado/Estornada/Compensacao tambem pra nao perder nada).
    for i in range(4):
        cb = driver.find_element(By.ID, f"formConsultarGuias:smcSituacao:{i}")
        if not cb.is_selected():
            clicar_js(driver, cb)
            time.sleep(0.3)

    # Deixa Ano/Mes em branco (Selecione) -- busca todos os periodos.
    driver.save_screenshot(fr"{DEBUG_DIR}\guiaconsultar2_01_antes.png")

    botao = driver.find_element(By.ID, "formConsultarGuias:btnDefault")
    clicar_js(driver, botao)
    time.sleep(3)
    alerta = checar_alerta(driver, "pesquisar todas situacoes/periodos")

    driver.save_screenshot(fr"{DEBUG_DIR}\guiaconsultar2_02_resultado.png")
    with open(fr"{DEBUG_DIR}\guiaconsultar2_02_resultado.html", "w", encoding="utf-8") as f:
        f.write(driver.page_source)

    corpo = driver.find_element(By.TAG_NAME, "body").text
    print("=== TEXTO DA PAGINA APOS PESQUISAR (ate 3000 chars) ===")
    print(corpo[:3000])

except Exception as e:
    print(f"ERRO: {type(e).__name__}: {e}")
    try:
        driver.save_screenshot(fr"{DEBUG_DIR}\guiaconsultar2_erro.png")
        checar_alerta(driver, "bloco except")
    except Exception:
        pass
finally:
    driver.quit()

print("Diagnostico concluido.")
