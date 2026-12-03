import sys, time
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass
sys.path.insert(0, r"c:\Onix\Onix")

from OnixWeb.rpautomation.prefeituras.MT_1 import IniciarDriver, exec_LOGIN

driver = IniciarDriver(headless=False)
try:
    logado = exec_LOGIN(driver, "teste-login-senha", None, None)
    print(f"\nResultado final: {'LOGADO' if logado else 'NAO LOGADO'}")
    print(f"URL atual: {driver.current_url}")
    time.sleep(3)
finally:
    driver.quit()

print("Teste concluido.")
