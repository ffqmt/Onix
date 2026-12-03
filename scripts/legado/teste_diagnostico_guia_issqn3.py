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
    _preparar_pagina_certificado_pva(driver, "diag-guia3")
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
    if not _selecionar_contribuinte(driver, "diag-guia3", CNPJ_TESTE):
        print("Falhou ao selecionar contribuinte.")
        sys.exit(1)

    print(f"Indo pra {URL_GUIA_EMITIR}...")
    driver.get(URL_GUIA_EMITIR)
    time.sleep(3)

    print("Tipo = Prestador"); selecionar_dropdown(driver, "formEmitirGuia:somTipo", "Prestador", "Tipo")
    print("Exercicio = 2024"); selecionar_dropdown(driver, "formEmitirGuia:somAno", "2024", "Ano")
    print("Mes = OUTUBRO (competencia com nota real conhecida)")
    selecionar_dropdown(driver, "formEmitirGuia:somMes", "OUTUBRO", "Mes")

    time.sleep(2)
    movimento_input = driver.find_element(By.CSS_SELECTOR, 'select[id$=":somMovimento_input"]')
    opcoes_mov = [o.text for o in movimento_input.find_elements(By.TAG_NAME, "option")]
    print(f"Opcoes de Movimento apos Tipo/Ano/Mes (10/2024): {opcoes_mov}")
    driver.save_screenshot(fr"{DEBUG_DIR}\guia_06_antes_pesquisar.png")

    print("Clicando em Pesquisar...")
    botao_pesquisar = driver.find_element(By.CSS_SELECTOR, 'button[id$=":pgBotaoPesquisar"]')
    clicar_js(driver, botao_pesquisar)
    time.sleep(2.5)
    alerta = checar_alerta(driver, "clicar Pesquisar")

    driver.save_screenshot(fr"{DEBUG_DIR}\guia_07_apos_pesquisar.png")
    with open(fr"{DEBUG_DIR}\guia_07_apos_pesquisar.html", "w", encoding="utf-8") as f:
        f.write(driver.page_source)

    # Le a tabela de resultado
    linhas = driver.find_elements(By.CSS_SELECTOR, '[id$=":listaNotasFiscais_data"] tr')
    print(f"Linhas na tabela de resultado: {len(linhas)}")
    for l in linhas[:5]:
        print("  ", l.text.replace("\n", " | "))

except Exception as e:
    print(f"ERRO: {type(e).__name__}: {e}")
    try:
        driver.save_screenshot(fr"{DEBUG_DIR}\guia_erro3.png")
        checar_alerta(driver, "bloco except")
    except Exception:
        pass
finally:
    driver.quit()

print("Diagnostico concluido.")
