import sys, os, subprocess, time, glob
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
except Exception:
    pass

# Watchdog autonomo do lote SEFAZ-MT -- criado na madrugada de 03/09/2026
# porque o usuario foi dormir e o lote ja travou 3x no dia (motivos
# diferentes cada vez). Sem isso, uma trava silenciosa (processo vivo,
# chrome/chromedriver de pe, mas sem progresso) so seria detectada se
# alguem checasse manualmente -- o que nao da pra garantir de madrugada.
#
# Estrategia: fica de olho no arquivo de log mais recente do lote. Se
# passar SILENCIO_MAX_S sem nenhuma linha nova, mata os processos
# (python do lote + chromedriver + chrome) e relanca
# run_lote_completo_sefaz.py, que ja tem a logica de pular quem
# terminou (usa data fixa 01/09/2026, corrigido -- nao reprocessa).

RAIZ = r"C:\Onix\Onix"
PASTA_TASKS = r"C:\Users\contaudi\AppData\Local\Temp\claude\C--Zaya-bot\8431f2e0-6afd-404b-a768-7302a7b17aa2\tasks"
SILENCIO_MAX_S = 20 * 60  # 20 min sem log novo = trava
INTERVALO_CHECK_S = 60
MAX_REINICIOS_SEGUIDOS_SEM_PROGRESSO = 6  # seguranca -- desiste depois disso


def log(msg):
    print(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {msg}", flush=True)


def arquivo_log_mais_recente():
    candidatos = glob.glob(os.path.join(PASTA_TASKS, "*.output"))
    candidatos = [c for c in candidatos if os.path.getsize(c) > 100]
    if not candidatos:
        return None
    # Heuristica: o log do lote SEFAZ tem esse texto proximo do topo
    for c in sorted(candidatos, key=os.path.getmtime, reverse=True)[:15]:
        try:
            with open(c, "r", encoding="utf-8", errors="replace") as f:
                inicio = f.read(2000)
            if "run_lote_completo_sefaz" in inicio or "LOTE-SEFAZ-MT" in inicio or "Iniciando Fisica" in inicio or "Iniciando Juridica" in inicio:
                return c
        except Exception:
            continue
    return None


def matar_tudo():
    for nome in ("chromedriver.exe", "chrome.exe"):
        subprocess.run(["taskkill", "/IM", nome, "/F"], capture_output=True)
    out = subprocess.run(
        ["wmic", "process", "where", "name='python.exe'", "get", "ProcessId,CommandLine"],
        capture_output=True, text=True,
    ).stdout
    for linha in out.splitlines():
        if "run_lote_completo_sefaz" in linha:
            partes = linha.split()
            if partes and partes[-1].isdigit():
                pid = partes[-1]
                subprocess.run(["taskkill", "/PID", pid, "/F"], capture_output=True)


def relancar():
    return subprocess.Popen(
        [os.path.join(RAIZ, ".venv", "Scripts", "python.exe"), "-u", "run_lote_completo_sefaz.py"],
        cwd=RAIZ, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )


def quantas_faltam():
    """Confere no banco quantas empresas ainda faltam -- pra parar o
    watchdog quando terminar de verdade, e pra saber se um reinicio
    realmente rendeu progresso (nao so pra ficar reiniciando a toa)."""
    script = os.path.join(RAIZ, "_watchdog_check.py")
    codigo = '''
import sys
sys.path.insert(0, r"c:\\Onix\\Onix")
from datetime import datetime
from onix import app
from OnixWeb.addons.models import PessoaJuridica, PessoaFisica, City, UF, Users, logData
from sqlalchemy import or_
with app.app_context():
    user = Users.query.filter_by(username="FISCAL").first()
    uf = UF.query.filter_by(uf="MT").first()
    tj = set(e.name for e in PessoaJuridica.query.join(City).filter(PessoaJuridica.id_empresa == user.id_empresa,
        PessoaJuridica.active == True, City.uf == uf.uf,
        or_(PessoaJuridica.sefaz_nfe_saida == True, PessoaJuridica.sefaz_nfe_entrada == True,
            PessoaJuridica.sefaz_cte_emitido == True, PessoaJuridica.sefaz_cte_tomado == True,
            PessoaJuridica.sefaz_nfce == True)).all())
    tf = set(f.name for f in PessoaFisica.query.join(City).filter(PessoaFisica.id_empresa == user.id_empresa,
        PessoaFisica.active == True, City.uf == uf.uf,
        or_(PessoaFisica.sefaz_nfe_saida == True, PessoaFisica.sefaz_nfe_entrada == True,
            PessoaFisica.sefaz_cte_emitido == True, PessoaFisica.sefaz_cte_tomado == True,
            PessoaFisica.sefaz_nfce == True)).all())
    inicio = datetime(2026, 9, 1, 0, 0, 0)
    logs = (logData.query.filter(logData.log_title.like("PROCESSOS - %"),
        logData.log_desc.like("Processos finalizados%"), logData.data >= inicio).all())
    feitos = set(l.log_title[len("PROCESSOS - "):] for l in logs)
    total = tj | tf
    faltam = len(total) - len(feitos & total)
    print(faltam)
'''
    with open(script, "w", encoding="utf-8") as f:
        f.write(codigo)
    try:
        out = subprocess.run(
            [os.path.join(RAIZ, ".venv", "Scripts", "python.exe"), script],
            capture_output=True, text=True, timeout=60,
        ).stdout
        for linha in out.splitlines():
            linha = linha.strip()
            if linha.isdigit():
                return int(linha)
    finally:
        try:
            os.remove(script)
        except Exception:
            pass
    return -1  # erro na checagem -- sinaliza "nao sei", tratado pelo chamador


log("Watchdog iniciado.")
reinicios_sem_progresso = 0
faltam_no_ultimo_reinicio = None
ultimo_arquivo = arquivo_log_mais_recente()
log(f"Log inicial: {ultimo_arquivo}")

while True:
    time.sleep(INTERVALO_CHECK_S)

    faltam = quantas_faltam()
    if faltam == 0:
        log("Nada mais pendente no banco -- lote concluido de verdade. Watchdog encerrando.")
        break
    if faltam == -1:
        log("Nao consegui checar o banco agora, tentando de novo no proximo ciclo.")
        continue

    arq = arquivo_log_mais_recente()
    if not arq:
        log("Nenhum log de lote encontrado -- relancando.")
        matar_tudo()
        time.sleep(3)
        relancar()
        continue

    idade = time.time() - os.path.getmtime(arq)
    if idade < SILENCIO_MAX_S:
        continue  # tudo bem, tem atividade recente

    log(f"SILENCIO DE {idade:.0f}s detectado em {arq} -- travou (faltam {faltam}). Reiniciando.")
    matar_tudo()
    time.sleep(3)
    relancar()

    if faltam_no_ultimo_reinicio is not None and faltam < faltam_no_ultimo_reinicio:
        reinicios_sem_progresso = 0  # o reinicio anterior rendeu progresso de verdade
    reinicios_sem_progresso += 1
    faltam_no_ultimo_reinicio = faltam
    log(f"Reiniciado (reinicios seguidos sem progresso: {reinicios_sem_progresso}).")

    if reinicios_sem_progresso >= MAX_REINICIOS_SEGUIDOS_SEM_PROGRESSO:
        log("Varios reinicios seguidos sem nenhum progresso -- parando pra nao ficar em loop inutil. Precisa de atencao humana.")
        break

    time.sleep(120)  # da um tempo pro novo processo comecar a escrever log antes de checar de novo
