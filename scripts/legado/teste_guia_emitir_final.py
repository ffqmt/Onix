import sys, time
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass
sys.path.insert(0, r"c:\Onix\Onix")

import os
from OnixWeb.rpautomation.prefeituras.MT_1 import IniciarDriver, _preparar_pagina_certificado_pva, exec_GUIAISSQN

CNPJ = "44649543000100"
NOME = "CLINICA AMORIM LTDA"
PASTA = r"C:\Onix\Onix\OnixWeb\rpautomation\transactionFiles\MainThread\CLINICA AMORIM LTDA\GUIA_ISSQN"
os.makedirs(PASTA, exist_ok=True)

driver = IniciarDriver(headless=False)
try:
    _preparar_pagina_certificado_pva(driver, "teste-guia-final")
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

    print("Login ok! Rodando exec_GUIAISSQN de verdade (Set/2026)...")
    exec_GUIAISSQN(
        driver, "teste-guia-final", NOME, CNPJ, CNPJ,
        execMes="09", execAno="2026", pastaArquivos=PASTA,
    )
finally:
    driver.quit()

print("\nArquivos na pasta de destino:")
for f in os.listdir(PASTA):
    print(" ", f)
print("Teste concluido.")
