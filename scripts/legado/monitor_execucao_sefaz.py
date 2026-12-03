import sys, time, subprocess, re
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
except Exception:
    pass
sys.path.insert(0, r"c:\Onix\Onix")

from onix import app
from OnixWeb.addons.models import logData, db

with app.app_context():
    ultimo = logData.query.order_by(logData.id.desc()).first()
    last_id = ultimo.id if ultimo else 0

print(f"MONITOR (modo silencioso) INICIADO | last_id={last_id}", flush=True)

contagem_empresas = 0
contagem_erros_conhecidos = 0
ultimo_resumo_empresas = 0
ultimo_heartbeat = time.time()
pid_servidor_anterior = None

# Padroes de erro ja vistos e confirmados como "tratados normalmente" --
# nao interrompem o lote, so custam tempo. So contados, nao impressos.
PADROES_CONHECIDOS = [
    "Erro ao baixar NFC-e",
    "Nenhum contribuinte encontrado",
    "DIAGNOSTICO PAGINA - timeout_tentativa",
    "Erro ao Consultar CTe",
    "Erro ao Consultar",
]


def pid_atual_servidor():
    # O server-waitress roda em par (processo venv + processo system
    # python re-lancado por causa do GPU/CUDA), os dois ficam LISTENING
    # na 6556 e o par se alterna entre eles no netstat -- por isso
    # retorna o conjunto INTEIRO de PIDs, nao so o primeiro que aparecer
    # (senao falso-positiva "SERVIDOR_MUDOU" a cada leitura).
    try:
        out = subprocess.run(
            ["netstat", "-ano"], capture_output=True, text=True, timeout=5
        ).stdout
        pids = set()
        for linha in out.splitlines():
            if "6556" in linha and "LISTENING" in linha:
                pids.add(linha.split()[-1])
        return frozenset(pids) if pids else None
    except Exception:
        pass
    return None


pid_servidor_anterior = pid_atual_servidor()
print(f"SERVIDOR | pid inicial (porta 6556) = {pid_servidor_anterior}", flush=True)

while True:
    try:
        with app.app_context():
            db.session.remove()
            novos = logData.query.filter(logData.id > last_id).order_by(logData.id.asc()).all()
            for n in novos:
                last_id = n.id
                desc = (n.log_desc or "").strip()
                titulo = (n.log_title or "").strip()
                if n.status == "ERRO":
                    conhecido = any(p in desc or p in titulo for p in PADROES_CONHECIDOS)
                    if conhecido:
                        contagem_erros_conhecidos += 1
                    else:
                        print(f"ERRO NOVO/DIFERENTE | {n.data} | {titulo} | {desc[:300]}", flush=True)
                elif "Processos finalizados" in desc:
                    contagem_empresas += 1
            db.session.remove()
    except Exception as e:
        print(f"ERRO_MONITOR | falha consultando banco: {e}", flush=True)

    pid_agora = pid_atual_servidor()
    if pid_agora != pid_servidor_anterior:
        print(f"SERVIDOR_MUDOU | pid anterior={pid_servidor_anterior} pid agora={pid_agora} -- execucao em andamento pode ter sido interrompida!", flush=True)
        pid_servidor_anterior = pid_agora

    if contagem_empresas - ultimo_resumo_empresas >= 50:
        print(f"RESUMO | {contagem_empresas} empresas concluidas (total) | {contagem_erros_conhecidos} erros conhecidos (tratados) desde o inicio", flush=True)
        ultimo_resumo_empresas = contagem_empresas

    if time.time() - ultimo_heartbeat > 3600:
        print(f"HEARTBEAT | ainda rodando | last_id={last_id} | {contagem_empresas} empresas concluidas | {contagem_erros_conhecidos} erros conhecidos", flush=True)
        ultimo_heartbeat = time.time()

    time.sleep(20)
