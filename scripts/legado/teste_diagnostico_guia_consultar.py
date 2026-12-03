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
from selenium.common.exceptions import NoAlertPresentException, NoSuchElementException
from selenium.webdriver.common.alert import Alert
from selenium.webdriver.common.keys import Keys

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
    _preparar_pagina_certificado_pva(driver, "diag-consultar")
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
    if not _selecionar_contribuinte(driver, "diag-consultar", CNPJ_TESTE):
        print("Falhou ao selecionar contribuinte.")
        sys.exit(1)

    print(f"Indo pra {URL_GUIA_CONSULTAR}...")
    driver.get(URL_GUIA_CONSULTAR)
    time.sleep(3)
    driver.save_screenshot(fr"{DEBUG_DIR}\guiaconsultar_01_inicial.png")
    with open(fr"{DEBUG_DIR}\guiaconsultar_01_inicial.html", "w", encoding="utf-8") as f:
        f.write(driver.page_source)

    # Lista todos os campos com id na tela, pra achar os reais (datas,
    # botao pesquisar) sem chutar.
    campos = driver.execute_script("""
        var out = [];
        document.querySelectorAll('input[id], button[id], select[id]').forEach(function(el) {
            out.push({id: el.id, tag: el.tagName, type: el.type||'', value: el.value||''});
        });
        return out;
    """)
    print("=== CAMPOS NA TELA DE CONSULTAR GUIA ===")
    for c in campos:
        print(c)

    # Tenta achar campos de data por padrao comum (dtInicio/dtFim, como em
    # notas) e um botao de pesquisar, pra testar um intervalo largo.
    try:
        campo_inicio = driver.find_element(By.CSS_SELECTOR, 'input[id$=":dtInicio_input"], input[id$=":itDataInicial_input"]')
        campo_fim = driver.find_element(By.CSS_SELECTOR, 'input[id$=":dtFim_input"], input[id$=":itDataFinal_input"]')
        campo_inicio.clear()
        campo_inicio.send_keys("01/01/2023")
        campo_fim.clear()
        campo_fim.send_keys("31/12/2026")
        campo_fim.send_keys(Keys.TAB)
        time.sleep(1)
        driver.save_screenshot(fr"{DEBUG_DIR}\guiaconsultar_02_datas.png")

        botao = None
        for sel in ['button[id$=":cbPesquisar"]', 'button[id$=":btnDefault"]', 'button[id$=":pgBotaoPesquisar"]']:
            try:
                botao = driver.find_element(By.CSS_SELECTOR, sel)
                break
            except NoSuchElementException:
                continue
        if botao:
            clicar_js(driver, botao)
            time.sleep(2.5)
            checar_alerta(driver, "pesquisar guia consultar")
            driver.save_screenshot(fr"{DEBUG_DIR}\guiaconsultar_03_resultado.png")
            with open(fr"{DEBUG_DIR}\guiaconsultar_03_resultado.html", "w", encoding="utf-8") as f:
                f.write(driver.page_source)
            print("Texto da pagina apos pesquisar (primeiros 2000 chars do body):")
            print(driver.find_element(By.TAG_NAME, "body").text[:2000])
        else:
            print("Nao achei botao de pesquisar por nenhum dos seletores tentados.")
    except NoSuchElementException as e:
        print(f"Campos de data nao encontrados com os ids chutados: {e}")

except Exception as e:
    print(f"ERRO: {type(e).__name__}: {e}")
    try:
        driver.save_screenshot(fr"{DEBUG_DIR}\guiaconsultar_erro.png")
        checar_alerta(driver, "bloco except")
    except Exception:
        pass
finally:
    driver.quit()

print("Diagnostico concluido.")
