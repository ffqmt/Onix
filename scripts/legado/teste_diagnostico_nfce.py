import sys, os, time
sys.path.insert(0, r"c:\Onix\Onix")

from onix import app
from OnixWeb.addons.models import Empresas
from OnixWeb.rpautomation.sefaz.MT import (
    IniciarDriver, exec_LOGIN, preparar_rede_para_sefaz, restaurar_rede_pos_sefaz,
    abrir_url_sefaz,
)
from selenium.webdriver.common.by import By

nome_thread = "MainThread"
with app.app_context():
    empresa = Empresas.query.filter_by(id=2).first()
    login = empresa.login_contabilista
    senha = empresa.senha_contabilista

estado_rede = preparar_rede_para_sefaz(nome_thread)
driver = IniciarDriver(nome_thread=nome_thread, usar_extensao=False)
try:
    logado = exec_LOGIN(driver, nome_thread, login, senha)
    print(f"Login: {logado}")
    if logado:
        abrir_url_sefaz(driver, 'https://www.sefaz.mt.gov.br/nfce/consultarnfceemitidas', nome_thread)
        time.sleep(2)

        # Preenche IE igual o codigo real faz
        driver.find_element(By.XPATH, '//*[@id="numrInscEstd"]').send_keys('131479717')
        time.sleep(0.5)

        driver.save_screenshot(r"C:\Onix\Onix\debug_sefaz\nfce_antes_data.png")

        # Lista TODOS os inputs da pagina: id, name, type, value atual
        inputs = driver.execute_script("""
            return Array.from(document.querySelectorAll('input')).map(function(el) {
                return {id: el.id, name: el.name, type: el.type, value: el.value, placeholder: el.placeholder};
            });
        """)
        print("=== INPUTS NA PAGINA ===")
        for inp in inputs:
            print(inp)

        with open(r"C:\Onix\Onix\debug_sefaz\nfce_antes_data.html", "w", encoding="utf-8") as f:
            f.write(driver.page_source)
finally:
    driver.quit()
    restaurar_rede_pos_sefaz(estado_rede, nome_thread)
print("Diagnostico concluido.")
