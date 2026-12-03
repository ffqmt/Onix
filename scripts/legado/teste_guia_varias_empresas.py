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
from selenium.webdriver.common.by import By
from selenium.common.exceptions import NoAlertPresentException
from selenium.webdriver.common.alert import Alert

URL_GUIA_CONSULTAR = "https://iss.primaveradoleste.mt.gov.br/issweb/paginas/admin/guia/consultar"
DEBUG_DIR = r"C:\Onix\Onix\debug_sefaz"

# Candidatos com maior chance de ter ISS (prestadores de servico, nao
# agro/comercio puro) -- tirados do banco (City="Primavera do Leste").
CANDIDATOS = [
    ("CLINICA AMORIM LTDA", "44649543000100"),
    ("WL TORNEARIA LTDA", "15517395000171"),
    ("MC OLIVEIRA MOVEIS E DECORACOES LTDA", "31125038000114"),
    ("JOACY CAMPOS DE AGUIAR", "15953151000131"),
    ("GUIA E AGUIAR LTDA", "16908453000150"),
    ("SADI L ZATTI", "70493192000109"),
    ("HERMANN  HERMMAN LTDA", "26552307000199"),
]


def checar_alerta(driver, rotulo):
    try:
        alerta = Alert(driver)
        texto = alerta.text
        print(f"    >>> ALERTA/POPUP em '{rotulo}': {texto}")
        alerta.accept()
        return texto
    except NoAlertPresentException:
        return None


def clicar_js(driver, el):
    driver.execute_script("arguments[0].scrollIntoView({block:'center'});", el)
    driver.execute_script("arguments[0].click();", el)


def checar_guia(driver, nome, cnpj):
    print(f"\n--- {nome} ({cnpj}) ---")
    if not _selecionar_contribuinte(driver, "diag-varias", cnpj):
        print("  Falhou ao selecionar contribuinte.")
        return
    driver.get(URL_GUIA_CONSULTAR)
    time.sleep(2.5)
    try:
        for i in range(4):
            cb = driver.find_element(By.ID, f"formConsultarGuias:smcSituacao:{i}")
            if not cb.is_selected():
                clicar_js(driver, cb)
                time.sleep(0.2)
        botao = driver.find_element(By.ID, "formConsultarGuias:btnDefault")
        clicar_js(driver, botao)
        time.sleep(2.5)
        checar_alerta(driver, f"pesquisar {nome}")
        corpo = driver.find_element(By.TAG_NAME, "body").text
        if "Nenhum resultado encontrado" in corpo:
            print("  Sem guias (nenhum resultado).")
        else:
            print("  *** TEM RESULTADO! ***")
            driver.save_screenshot(fr"{DEBUG_DIR}\guia_achou_{cnpj}.png")
            idx = corpo.find("Situação Vencimento")
            print(corpo[:2500])
    except Exception as e:
        print(f"  Erro checando {nome}: {type(e).__name__}: {e}")
        checar_alerta(driver, f"erro {nome}")


driver = IniciarDriver(headless=False)
try:
    _preparar_pagina_certificado_pva(driver, "diag-varias")
    print("Esperando voce logar (clique real no certificado, uma vez so)...")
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
    print("Login detectado! Checando guias pra cada empresa candidata...")

    for nome, cnpj in CANDIDATOS:
        checar_guia(driver, nome, cnpj)

except Exception as e:
    print(f"ERRO GERAL: {type(e).__name__}: {e}")
finally:
    driver.quit()

print("\nDiagnostico concluido.")
