import sys, time, os
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass
sys.path.insert(0, r"c:\Onix\Onix")

from OnixWeb.rpautomation.prefeituras.MT_1 import (
    IniciarDriver, _preparar_pagina_certificado_pva, _selecionar_contribuinte,
)
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.common.exceptions import NoAlertPresentException
from selenium.webdriver.common.alert import Alert

CNPJ = "44649543000100"
URL_CONSULTAR = "https://iss.primaveradoleste.mt.gov.br/issweb/paginas/admin/guia/consultar"
PASTA = r"C:\Onix\Onix\OnixWeb\rpautomation\transactionFiles\MainThread\CLINICA AMORIM LTDA\GUIA_ISSQN"
os.makedirs(PASTA, exist_ok=True)


def checar_alerta(driver, rotulo):
    try:
        alerta = Alert(driver)
        texto = alerta.text
        print(f"  >>> ALERTA em '{rotulo}': {texto}")
        alerta.accept()
        return texto
    except NoAlertPresentException:
        return None


def clicar_js(driver, el):
    driver.execute_script("arguments[0].scrollIntoView({block:'center'});", el)
    driver.execute_script("arguments[0].click();", el)


driver = IniciarDriver(headless=False)
try:
    _preparar_pagina_certificado_pva(driver, "confirma-3483")
    print("Esperando login...")
    logado = False
    for _ in range(150):
        time.sleep(4)
        if "/paginas/login" not in driver.current_url:
            logado = True
            break
        print(".", end="", flush=True)
    print()
    if not logado:
        sys.exit(1)

    _selecionar_contribuinte(driver, "confirma-3483", CNPJ)
    driver.get(URL_CONSULTAR)
    time.sleep(2.5)

    for i in range(4):
        cb = driver.find_element(By.ID, f"formConsultarGuias:smcSituacao:{i}")
        if not cb.is_selected():
            clicar_js(driver, cb)
            time.sleep(0.2)

    botao = driver.find_element(By.ID, "formConsultarGuias:btnDefault")
    clicar_js(driver, botao)
    time.sleep(2.5)

    corpo = driver.find_element(By.TAG_NAME, "body").text
    print("=== RESULTADO ===")
    idx = corpo.find("Dívida Situação")
    print(corpo[max(0, idx-100):idx+1500])

    if "3483" in corpo:
        print("\n*** Guia 3483 confirmada no sistema! Tentando baixar o PDF... ***")
        driver.execute_cdp_cmd('Page.setDownloadBehavior', {'behavior': 'allow', 'downloadPath': PASTA})
        # Marca o checkbox/radio da linha da guia 3483, se existir, senao
        # tenta so clicar em Gerar PDF direto (pode ja aplicar pra selecao unica).
        try:
            linha = driver.find_element(By.XPATH, "//tr[.//text()[contains(., '3483')]]")
            try:
                sel = linha.find_element(By.CSS_SELECTOR, "input[type=checkbox], input[type=radio], div.ui-chkbox-box, div.ui-radiobutton-box")
                clicar_js(driver, sel)
                time.sleep(0.5)
            except Exception:
                print("  (sem seletor de linha clicavel, tentando so o botao Gerar PDF)")
        except Exception as e:
            print(f"  (nao achei a linha da 3483 pra selecionar: {e})")

        botao_pdf = driver.find_element(By.ID, "formConsultarGuias:btnPrint")
        clicar_js(driver, botao_pdf)
        time.sleep(3)
        checar_alerta(driver, "gerar pdf guia 3483")
        driver.save_screenshot(r"C:\Onix\Onix\debug_sefaz\guia_3483_apos_pdf.png")
    else:
        print("\nGuia 3483 NAO apareceu na lista -- investigar.")

finally:
    driver.quit()

print("\nArquivos na pasta:")
for f in os.listdir(PASTA):
    print(" ", f)
print("Concluido.")
