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

CNPJ = "44649543000100"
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


def clicar_js(driver, el):
    driver.execute_script("arguments[0].scrollIntoView({block:'center'});", el)
    driver.execute_script("arguments[0].click();", el)


def selecionar_dropdown(driver, prefixo_id, texto_opcao, rotulo):
    label = WebDriverWait(driver, 10).until(
        EC.presence_of_element_located((By.ID, f"{prefixo_id}_label"))
    )
    clicar_js(driver, label)
    time.sleep(1.5)
    if checar_alerta(driver, f"abrir {rotulo}"):
        return False
    sufixo_items = prefixo_id.split(":")[-1] + "_items"
    itens = driver.find_elements(By.CSS_SELECTOR, f"[id$=':{sufixo_items}'] li")
    print(f"  [{rotulo}] opcoes: {[i.text for i in itens]}")
    for item in itens:
        if item.text.strip() == texto_opcao:
            clicar_js(driver, item)
            time.sleep(2)
            return checar_alerta(driver, f"{rotulo}={texto_opcao}") is None
    print(f"  [{rotulo}] '{texto_opcao}' nao achado.")
    return False


driver = IniciarDriver(headless=False)
try:
    _preparar_pagina_certificado_pva(driver, "diag-emitir-clinica")
    print("Esperando voce logar...")
    logado = False
    for _ in range(150):
        time.sleep(4)
        if "/paginas/login" not in driver.current_url:
            logado = True
            break
        print(".", end="", flush=True)
    print()
    if not logado:
        print("Timeout sem login."); sys.exit(1)

    print(f"Login ok! Selecionando CLINICA AMORIM ({CNPJ})...")
    if not _selecionar_contribuinte(driver, "diag-emitir-clinica", CNPJ):
        print("Falhou selecionar contribuinte."); sys.exit(1)

    driver.get(URL_GUIA_EMITIR)
    time.sleep(3)

    for tipo, mes in [("Prestador", "AGOSTO"), ("Tomador", "AGOSTO")]:
        print(f"\n=== Tentando Tipo={tipo}, Exercicio=2026, Mes={mes} ===")
        ok_tipo = selecionar_dropdown(driver, "formEmitirGuia:somTipo", tipo, "Tipo")
        if not ok_tipo:
            continue
        selecionar_dropdown(driver, "formEmitirGuia:somAno", "2026", "Ano")
        selecionar_dropdown(driver, "formEmitirGuia:somMes", mes, "Mes")
        time.sleep(1.5)

        # Clica no proprio dropdown de Movimento (nunca tinha sido aberto
        # de verdade nos testes anteriores -- so o <select> escondido foi
        # lido, sem clicar no label pra disparar a populacao via AJAX).
        mov_label = driver.find_element(By.ID, "formEmitirGuia:somMovimento_label")
        clicar_js(driver, mov_label)
        time.sleep(1.5)
        checar_alerta(driver, "abrir Movimento")
        itens_mov = driver.find_elements(By.CSS_SELECTOR, "[id$=':somMovimento_items'] li")
        print(f"  [Movimento] opcoes visiveis apos clicar: {[i.text for i in itens_mov]}")
        texto_mov_escolhido = None
        if len(itens_mov) > 1:
            texto_mov_escolhido = next(
                (i.text.strip() for i in itens_mov if i.text.strip() and i.text.strip().lower() != "selecione"),
                None,
            )
        if texto_mov_escolhido:
            print(f"  Selecionando Movimento = '{texto_mov_escolhido}'")
            try:
                # Re-localiza o item na hora do clique (a lista pode ter
                # sido re-renderizada pelo AJAX entre a leitura e o clique).
                item_fresco = driver.find_element(
                    By.XPATH, f"//li[contains(@class,'ui-selectonemenu-item') and normalize-space(text())='{texto_mov_escolhido}']"
                )
                clicar_js(driver, item_fresco)
            except Exception as e:
                print(f"    (falhou clicar item fresco: {e}, tentando o original)")
                try:
                    clicar_js(driver, itens_mov[-1])
                except Exception as e2:
                    print(f"    (tambem falhou: {e2})")
            time.sleep(2.5)
            checar_alerta(driver, f"selecionar Movimento={texto_mov_escolhido}")

        try:
            botao_pesquisar = WebDriverWait(driver, 10).until(
                EC.element_to_be_clickable((By.CSS_SELECTOR, 'button[id$=":pgBotaoPesquisar"]'))
            )
            clicar_js(driver, botao_pesquisar)
            time.sleep(2.5)
            checar_alerta(driver, f"pesquisar tipo={tipo}")

            driver.save_screenshot(fr"{DEBUG_DIR}\guia_emitir_clinica_{tipo}.png")
            with open(fr"{DEBUG_DIR}\guia_emitir_clinica_{tipo}.html", "w", encoding="utf-8") as f:
                f.write(driver.page_source)
            corpo = driver.find_element(By.TAG_NAME, "body").text
            if "Nenhum resultado encontrado" in corpo:
                print(f"  Tipo={tipo}: sem notas nesse periodo/movimento.")
            else:
                print(f"  Tipo={tipo}: TEM RESULTADO!")
                idx = corpo.find("NFS-e")
                print("  " + corpo[max(0, idx-50):idx+2000].replace("\n", " | "))
        except Exception as e:
            print(f"  Erro no Pesquisar/leitura de resultado: {type(e).__name__}: {e}")
            try:
                driver.save_screenshot(fr"{DEBUG_DIR}\guia_emitir_clinica_{tipo}_erro.png")
            except Exception:
                pass

        # Volta pra tela limpa pra proxima tentativa
        driver.get(URL_GUIA_EMITIR)
        time.sleep(2)

except Exception as e:
    print(f"ERRO GERAL: {type(e).__name__}: {e}")
    try:
        driver.save_screenshot(fr"{DEBUG_DIR}\guia_emitir_clinica_erro.png")
        checar_alerta(driver, "erro geral")
    except Exception:
        pass
finally:
    driver.quit()

print("\nDiagnostico concluido.")
