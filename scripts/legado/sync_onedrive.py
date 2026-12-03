import sys, os, shutil, time
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
except Exception:
    pass

RAIZ_STAGING = r"C:\Onix\Onix\OnixWeb\rpautomation\transactionFiles"
RAIZ_ONEDRIVE = (
    r"C:\Users\contaudi\OneDrive - CONTAUDI ASSESSORIA CONTABIL LTDA"
    r"\Documentos - CONTAUDI ASSESSORIA CONTABIL LTDA\Contaudi - Onedrive\Clientes"
)

# So sincroniza pastas de lotes conhecidos de hoje (nao mexe no historico
# de execucoes antigas avulsas que tambem moram em transactionFiles/).
PREFIXOS_LOTES = ("LOTE-SEFAZ-MT-", "LOTE-PVA", "PVA-Primavera-do-Leste-", "MainThread")


def sincronizar_uma_vez():
    if not os.path.exists(RAIZ_ONEDRIVE):
        print(f"AVISO: pasta do OneDrive nao encontrada: {RAIZ_ONEDRIVE}", flush=True)
        return 0, 0

    pastas_origem = [
        os.path.join(RAIZ_STAGING, nome) for nome in os.listdir(RAIZ_STAGING)
        if os.path.isdir(os.path.join(RAIZ_STAGING, nome)) and nome.startswith(PREFIXOS_LOTES)
    ]

    copiados = 0
    pulados = 0
    for origem in pastas_origem:
        for raiz, dirs, arquivos in os.walk(origem):
            for nome_arquivo in arquivos:
                caminho_origem = os.path.join(raiz, nome_arquivo)
                rel = os.path.relpath(caminho_origem, origem)
                caminho_destino = os.path.join(RAIZ_ONEDRIVE, rel)
                try:
                    if os.path.exists(caminho_destino):
                        if os.path.getmtime(caminho_origem) <= os.path.getmtime(caminho_destino):
                            pulados += 1
                            continue
                    os.makedirs(os.path.dirname(caminho_destino), exist_ok=True)
                    shutil.copy2(caminho_origem, caminho_destino)
                    copiados += 1
                except Exception as e:
                    print(f"ERRO copiando {caminho_origem}: {e}", flush=True)
    return copiados, pulados


if __name__ == "__main__":
    modo_loop = "--loop" in sys.argv
    if not modo_loop:
        c, p = sincronizar_uma_vez()
        print(f"Sincronizacao unica concluida: {c} copiados, {p} ja atualizados.", flush=True)
    else:
        print("Sincronizador OneDrive iniciado (loop a cada 120s).", flush=True)
        while True:
            c, p = sincronizar_uma_vez()
            if c:
                print(f"Sync: {c} arquivos novos/atualizados copiados pro OneDrive.", flush=True)
            time.sleep(120)
