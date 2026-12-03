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
from selenium.common.exceptions import TimeoutException

CNPJ_TESTE = "14497919000147"
URL_GUIA_EMITIR = "https://iss.primaveradoleste.mt.gov.br/issweb/paginas/admin/guia/emitir"

driver = IniciarDriver(headless=False)
try:
    _preparar_pagina_certificado_pva(driver, "diag-guia")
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
    if not _selecionar_contribuinte(driver, "diag-guia", CNPJ_TESTE):
        print("Falhou ao selecionar contribuinte.")
        sys.exit(1)

    print(f"Indo pra {URL_GUIA_EMITIR}...")
    driver.get(URL_GUIA_EMITIR)
    time.sleep(3)
    driver.save_screenshot(r"C:\Onix\Onix\debug_sefaz\guia_01_inicial.png")
    with open(r"C:\Onix\Onix\debug_sefaz\guia_01_inicial.html", "w", encoding="utf-8") as f:
        f.write(driver.page_source)

    # Lista todos os campos "select"-like (PrimeFaces geralmente usa
    # <div class="ui-selectonemenu"> com um <label> + <input hidden>)
    campos = driver.execute_script("""
        var out = [];
        document.querySelectorAll('[id]').forEach(function(el) {
            var id = el.id || '';
            if (id.toLowerCase().indexOf('som') !== -1 || id.toLowerCase().indexOf('tipo') !== -1
                || id.toLowerCase().indexOf('ano') !== -1 || id.toLowerCase().indexOf('mes') !== -1
                || id.toLowerCase().indexOf('movimento') !== -1) {
                out.push({id: id, tag: el.tagName, cls: el.className, text: (el.innerText||'').slice(0,40)});
            }
        });
        return out;
    """)
    print("=== CAMPOS RELEVANTES NA TELA ===")
    for c in campos:
        print(c)

except Exception as e:
    print(f"ERRO: {type(e).__name__}: {e}")
    try:
        driver.save_screenshot(r"C:\Onix\Onix\debug_sefaz\guia_erro.png")
    except Exception:
        pass
finally:
    driver.quit()

print("Diagnostico concluido.")
