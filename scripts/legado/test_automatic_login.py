import os
import sys
import time
import threading

sys.path.insert(0, r"c:\Onix\Onix")

from onix import app
from OnixWeb.addons.models import Empresas
from OnixWeb.rpautomation.sefaz.MT import IniciarDriver, exec_LOGIN, preparar_rede_para_sefaz, restaurar_rede_pos_sefaz

def run_automated_login_test():
    nome_thread = "TestLoginThread"
    threading.current_thread().name = nome_thread
    
    print("==================================================")
    print("INICIANDO TESTE AUTOMATIZADO DE LOGIN SEFAZ-MT")
    print("==================================================")
    
    # 1. Obter credenciais do banco de dados
    print("\n[1/5] Buscando credenciais do Contabilista no banco...")
    with app.app_context():
        empresa = Empresas.query.filter_by(id=2).first()
        if not empresa:
            print("ERROR: Empresa ID 2 nao encontrada no banco de dados.")
            return
        login = empresa.login_contabilista
        senha = empresa.senha_contabilista
        print(f"Empresa: {empresa.nome}")
        print(f"Login: {login}")
        print(f"Senha: {'***' if senha else 'Nao definida'}")
        
    if not login or not senha:
        print("ERROR: Login ou Senha nao definidos para esta empresa.")
        return
        
    # 2. Preparar a Rede
    print("\n[2/5] Preparando rede (limpando proxies, verificando cloudflared)...")
    estado_rede = preparar_rede_para_sefaz(nome_thread)
    
    # 3. Inicializar o Driver via IniciarDriver de MT.py
    print("\n[3/5] Inicializando ChromeDriver (com host-resolver-rules e stealth)...")
    driver = None
    try:
        driver = IniciarDriver(nome_thread=nome_thread, usar_extensao=False)
        
        # 4. Executar o fluxo de Login Automatizado (Captcha + Form POST)
        print("\n[4/5] Executando exec_LOGIN (OCR + Submissao)...")
        logado = exec_LOGIN(driver, nome_thread, login, senha)
        
        print("\n[5/5] Verificando resultado final...")
        print(f"Resultado do exec_LOGIN: {'SUCESSO (Logado)' if logado else 'FALHA (Nao logado)'}")
        
        # Salva o diagnostico da pagina final
        debug_dir = r"C:\Onix\Onix\debug_sefaz"
        os.makedirs(debug_dir, exist_ok=True)
        
        try:
            driver.save_screenshot(os.path.join(debug_dir, "resultado_login_automatizado.png"))
            print("Screenshot salvo em debug_sefaz/resultado_login_automatizado.png")
        except Exception as e:
            print(f"Erro ao salvar screenshot: {e}")
            
        try:
            with open(os.path.join(debug_dir, "resultado_login_automatizado.html"), "w", encoding="utf-8") as f:
                f.write(driver.page_source)
            print("HTML salvo em debug_sefaz/resultado_login_automatizado.html")
        except Exception as e:
            print(f"Erro ao salvar HTML: {e}")
            
    except Exception as e:
        print(f"\nOcorreu um erro durante a execucao: {e}")
        import traceback
        traceback.print_exc()
        
    finally:
        if driver:
            print("\nFechando driver...")
            try:
                driver.quit()
            except Exception:
                pass
            print("Driver fechado.")
            
        print("\nRestaurando rede...")
        restaurar_rede_pos_sefaz(estado_rede, nome_thread)
            
    print("\nTeste concluido.")

if __name__ == "__main__":
    run_automated_login_test()
