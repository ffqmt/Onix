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
from selenium.common.exceptions import TimeoutException, NoAlertPresentException
from selenium.webdriver.common.alert import Alert

CNPJ_TESTE = "14497919000147"
URL_GUIA_EMITIR = "https://iss.primaveradoleste.mt.gov.br/issweb/paginas/admin/guia/emitir"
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
    except Exception as e:
        print(f"  (erro checando alerta em '{rotulo}': {e})")
        return None


def clicar_js(driver, el):
    driver.execute_script("arguments[0].scrollIntoView({block:'center'});", el)
    driver.execute_script("arguments[0].click();", el)


def selecionar_dropdown(driver, prefixo_id, texto_opcao, rotulo):
    """Clica no label do PrimeFaces selectOneMenu e depois na opcao cujo
    texto bate com texto_opcao. Retorna True se achou e clicou."""
    label = WebDriverWait(driver, 10).until(
        EC.presence_of_element_located((By.ID, f"{prefixo_id}_label"))
    )
    clicar_js(driver, label)
    time.sleep(1.5)
    alerta = checar_alerta(driver, f"abrir {rotulo}")
    if alerta:
        return False

    sufixo_items = prefixo_id.split(":")[-1] + "_items"
    itens = driver.find_elements(By.CSS_SELECTOR, f"[id$=':{sufixo_items}'] li")
    print(f"  [{rotulo}] {len(itens)} opcoes visiveis: {[i.text for i in itens]}")
    for item in itens:
        if item.text.strip() == texto_opcao:
            clicar_js(driver, item)
            time.sleep(2)
            alerta = checar_alerta(driver, f"selecionar {rotulo}={texto_opcao}")
            return alerta is None
    print(f"  [{rotulo}] opcao '{texto_opcao}' nao encontrada entre as visiveis.")
    return False


driver = IniciarDriver(headless=False)
try:
    _preparar_pagina_certificado_pva(driver, "diag-guia2")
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
    if not _selecionar_contribuinte(driver, "diag-guia2", CNPJ_TESTE):
        print("Falhou ao selecionar contribuinte.")
        sys.exit(1)

    print(f"Indo pra {URL_GUIA_EMITIR}...")
    driver.get(URL_GUIA_EMITIR)
    time.sleep(3)

    print("Passo 1: Tipo = Prestador")
    ok = selecionar_dropdown(driver, "formEmitirGuia:somTipo", "Prestador", "Tipo")
    driver.save_screenshot(fr"{DEBUG_DIR}\guia_02_apos_tipo.png")
    print(f"  Tipo ok={ok}")

    print("Passo 2: Ano = 2026")
    ok = selecionar_dropdown(driver, "formEmitirGuia:somAno", "2026", "Ano")
    driver.save_screenshot(fr"{DEBUG_DIR}\guia_03_apos_ano.png")
    print(f"  Ano ok={ok}")

    print("Passo 3: Mes = OUTUBRO (competencia com nota conhecida)")
    ok = selecionar_dropdown(driver, "formEmitirGuia:somMes", "OUTUBRO", "Mes")
    driver.save_screenshot(fr"{DEBUG_DIR}\guia_04_apos_mes.png")
    print(f"  Mes ok={ok}")

    time.sleep(2)
    movimento_input = driver.find_element(By.CSS_SELECTOR, 'select[id$=":somMovimento_input"]')
    opcoes_mov = [o.text for o in movimento_input.find_elements(By.TAG_NAME, "option")]
    print(f"Opcoes de Movimento apos Tipo/Ano/Mes: {opcoes_mov}")

    with open(fr"{DEBUG_DIR}\guia_05_final.html", "w", encoding="utf-8") as f:
        f.write(driver.page_source)

except Exception as e:
    print(f"ERRO: {type(e).__name__}: {e}")
    try:
        driver.save_screenshot(fr"{DEBUG_DIR}\guia_erro.png")
        alerta = checar_alerta(driver, "bloco except")
    except Exception:
        pass
finally:
    driver.quit()

print("Diagnostico concluido.")
