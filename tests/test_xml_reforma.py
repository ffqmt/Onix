# -*- coding: utf-8 -*-
"""Testes do leitor de XML da Reforma Tributária (OnixWeb/addons/xml_reforma.py). Sem Flask, sem rede, sem tocar em nada do Onix.
Rodar da raiz do Onix:  .venv\\Scripts\\python.exe tests/test_xml_reforma.py"""
import glob
import importlib.util
import io
import os
import sys
import zipfile
from decimal import Decimal

AQUI = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # raiz do Onix
spec = importlib.util.spec_from_file_location("xml_reforma", os.path.join(AQUI, "OnixWeb", "addons", "xml_reforma.py"))
xr = importlib.util.module_from_spec(spec)
spec.loader.exec_module(xr)

res = []
def check(name, got, want):
    ok = got == want
    res.append(ok)
    print(("OK    " if ok else "FALHOU "), name, "->", got, "" if ok else f"(esperado {want})")


NS = 'xmlns="http://www.portalfiscal.inf.br/nfe"'

def nfe(chave, nnf, emit, dest, itens, tot_cbs=None, mod="55"):
    dets = ""
    for i, (cst, cclass, vcbs, xprod) in enumerate(itens, 1):
        grupo = ""
        if cst is not None:
            grupo = (f"<IBSCBS><CST>{cst}</CST><cClassTrib>{cclass}</cClassTrib><gIBSCBS><vBC>100.00</vBC>"
                     f"<gIBSUF><pIBSUF>0.10</pIBSUF><vIBSUF>0.10</vIBSUF></gIBSUF><gIBSMun><pIBSMun>0</pIBSMun><vIBSMun>0</vIBSMun></gIBSMun>"
                     f"<vIBS>0.10</vIBS><gCBS><pCBS>0.90</pCBS><vCBS>{vcbs}</vCBS></gCBS></gIBSCBS></IBSCBS>")
        dets += f'<det nItem="{i}"><prod><cProd>{i}</cProd><xProd>{xprod}</xProd></prod><imposto>{grupo}</imposto></det>'
    tot = f"<IBSCBSTot><vBCIBSCBS>100</vBCIBSCBS><gIBS><vIBS>0.10</vIBS></gIBS><gCBS><vCBS>{tot_cbs}</vCBS></gCBS></IBSCBSTot>" if tot_cbs is not None else ""
    return (f'<?xml version="1.0" encoding="UTF-8"?><nfeProc {NS}><NFe><infNFe Id="NFe{chave}"><ide><mod>{mod}</mod><serie>1</serie><nNF>{nnf}</nNF>'
            f'<dhEmi>2026-09-10T10:00:00-04:00</dhEmi></ide><emit><CNPJ>{emit[0]}</CNPJ><xNome>{emit[1]}</xNome></emit>'
            f'<dest><CNPJ>{dest[0]}</CNPJ><xNome>{dest[1]}</xNome></dest>{dets}<total><ICMSTot><vNF>150.00</vNF></ICMSTot>{tot}</total></infNFe></NFe></nfeProc>').encode("utf-8")


A = ("11111111000111", "EMPRESA A LTDA")
B = ("22222222000122", "EMPRESA B LTDA")
C = ("33333333000133", "CLIENTE C SA")
K1, K2, K3 = "1" * 44, "2" * 44, "3" * 44

# ---------------- NF-e: padrão com CBS, exceção, sem grupo ----------------
x1 = nfe(K1, "10", A, C, [("000", "000001", "0.90", "CAMISETA"), ("200", "200003", "0.00", "REMEDIO")], tot_cbs="0.90")
x2 = nfe(K2, "11", A, C, [(None, None, None, "SEM REFORMA")])
x3 = nfe(K3, "12", B, C, [("000", "000001", "0.00", "PADRAO ZERADO")], tot_cbs="0.00")
r = xr.analisar([("a.xml", x1), ("b.xml", x2), ("c.xml", x3)])
docs = {d.numero: d for d in r["documentos"]}
check("N1 leu 3 documentos", r["resumo"]["documentos"], 3)
check("N2 separou por empresa (emitente): 2 empresas", r["resumo"]["empresas"], 2)
check("N3 NF-e 10: CBS destacada (total 0,90)", (docs["10"].cbs_destacada, docs["10"].vcbs_total), (True, Decimal("0.90")))
check("N4 NF-e 10: item de remédio é exceção 200/200003", docs["10"].excecoes, ["200/200003"])
check("N5 NF-e 10: alerta EXCECAO e não SEM_IBSCBS", docs["10"].alertas, ["EXCECAO"])
check("N6 itens: o padrão não é exceção", [i.excecao for i in docs["10"].itens], [False, True])
check("N7 NF-e 11 sem grupo IBS/CBS", (docs["11"].tem_grupo, docs["11"].alertas), (False, ["SEM_IBSCBS"]))
check("N8 NF-e 12 padrão mas CBS zerada = alerta", docs["12"].alertas, ["PADRAO_SEM_CBS"])
emp = {e["doc"]: e for e in r["empresas"]}
check("N9 empresa A: 2 docs, 1 com CBS, 1 exceção, 1 sem grupo", (emp[A[0]]["total_docs"], emp[A[0]]["com_cbs"], emp[A[0]]["excecoes"], emp[A[0]]["sem_grupo"]), (2, 1, 1, 1))
check("N10 CBS total da empresa A", emp[A[0]]["vcbs"], Decimal("0.90"))
check("N11 CST/cClassTrib lidos por item", (docs["10"].itens[1].cst, docs["10"].itens[1].cclasstrib), ("200", "200003"))

# agrupar por destinatário
r2 = xr.analisar([("a.xml", x1), ("c.xml", x3)], agrupar_por="participante")
check("N12 agrupar por destinatário: 1 empresa (o cliente C)", (r2["resumo"]["empresas"], r2["empresas"][0]["doc"]), (1, C[0]))

# padrão configurável: 200/200003 passa a ser o padrão -> deixa de ser exceção
r3 = xr.analisar([("a.xml", x1)], padrao=xr.parse_padrao("000/000001, 200/200003"))
check("N13 padrão configurável", r3["documentos"][0].excecoes, [])
check("N14 parse_padrao vazio = padrão default", xr.parse_padrao(""), {("000", "000001")})

# duplicado
r4 = xr.analisar([("a.xml", x1), ("a_copia.xml", x1)])
check("N15 mesmo documento em 2 arquivos conta uma vez", (r4["resumo"]["documentos"], r4["resumo"]["duplicados_ignorados"]), (1, 1))

# NFC-e
x_nfce = nfe("4" * 44, "99", A, C, [("000", "000001", "0.90", "X")], tot_cbs="0.90", mod="65")
check("N16 NFC-e reconhecida (mod 65)", xr.analisar([("n.xml", x_nfce)])["documentos"][0].tipo, "NFC-e")

# ---------------- CT-e ----------------
cte = (f'<cteProc xmlns="http://www.portalfiscal.inf.br/cte"><CTe><infCte Id="CTe{"5"*44}"><ide><mod>57</mod><serie>1</serie><nCT>77</nCT><dhEmi>2026-09-11T08:00:00-04:00</dhEmi>'
       f'<toma3><toma>3</toma></toma3></ide><emit><CNPJ>{A[0]}</CNPJ><xNome>{A[1]}</xNome></emit><dest><CNPJ>{C[0]}</CNPJ><xNome>{C[1]}</xNome></dest>'
       f'<vPrest><vTPrest>500.00</vTPrest></vPrest><imp><IBSCBS><CST>000</CST><cClassTrib>000001</cClassTrib><gIBSCBS><vBC>500</vBC><gCBS><pCBS>0.9</pCBS><vCBS>4.50</vCBS></gCBS></gIBSCBS></IBSCBS></imp>'
       f'</infCte></CTe></cteProc>').encode()
d = xr.analisar([("c.xml", cte)])["documentos"][0]
check("T1 CT-e: tomador = destinatário (toma3=3), CBS 4,50", (d.tipo, d.part_doc, d.vcbs_total, d.cbs_destacada), ("CT-e", C[0], Decimal("4.50"), True))

# ---------------- NFS-e nacional e ABRASF ----------------
nfse_ibs = (f'<NFSe xmlns="http://www.sped.fazenda.gov.br/nfse"><infNFSe Id="NFS{"6"*50}"><nNFSe>501</nNFSe><dhProc>2026-09-12T09:00:00-04:00</dhProc>'
            f'<emit><CNPJ>{B[0]}</CNPJ><xNome>{B[1]}</xNome></emit>'
            f'<IBSCBS><valores><vBC>1000</vBC><gCBS><pCBS>0.9</pCBS><vCBS>9.00</vCBS></gCBS></valores></IBSCBS>'
            f'<DPS><infDPS><serie>1</serie><nDPS>5</nDPS><dhEmi>2026-09-12T08:00:00-04:00</dhEmi><toma><CNPJ>{C[0]}</CNPJ><xNome>{C[1]}</xNome></toma>'
            f'<serv><cServ><xDescServ>SERVICO X</xDescServ></cServ></serv><valores><vServPrest><vServ>1000.00</vServ></vServPrest></valores>'
            f'<IBSCBS><valores><trib><gIBSCBS><CST>410</CST><cClassTrib>410999</cClassTrib></gIBSCBS></trib></valores></IBSCBS></infDPS></DPS></infNFSe></NFSe>').encode()
d = xr.analisar([("s.xml", nfse_ibs)])["documentos"][0]
check("S1 NFS-e nacional: CST/cClassTrib do infDPS + CBS do infNFSe juntos", (d.itens[0].cst, d.itens[0].cclasstrib, d.vcbs_total), ("410", "410999", Decimal("9.00")))
check("S2 NFS-e nacional: exceção 410/410999 e CBS destacada", (d.excecoes, d.cbs_destacada, d.emit_doc, d.part_doc), (["410/410999"], True, B[0], C[0]))

nfse_sem = nfse_ibs.replace(b"IBSCBS", b"OUTRO")
d = xr.analisar([("s.xml", nfse_sem)])["documentos"][0]
check("S3 NFS-e nacional sem grupo IBS/CBS", d.alertas, ["SEM_IBSCBS"])

def comp(num, cnpj, nome):
    return (f'<CompNfse><Nfse><InfNfse><Numero>{num}</Numero><DataEmissao>2026-09-01T10:00:00</DataEmissao>'
            f'<PrestadorServico><IdentificacaoPrestador><CpfCnpj><Cnpj>{cnpj}</Cnpj></CpfCnpj></IdentificacaoPrestador><RazaoSocial>{nome}</RazaoSocial></PrestadorServico>'
            f'<DeclaracaoPrestacaoServico><InfDeclaracaoPrestacaoServico><Servico><Valores><ValorServicos>200.00</ValorServicos></Valores></Servico>'
            f'<TomadorServico><IdentificacaoTomador><CpfCnpj><Cnpj>{C[0]}</Cnpj></CpfCnpj></IdentificacaoTomador><RazaoSocial>{C[1]}</RazaoSocial></TomadorServico>'
            f'</InfDeclaracaoPrestacaoServico></DeclaracaoPrestacaoServico></InfNfse></Nfse></CompNfse>')
lote = ("<LoteNotaFiscal>" + comp("1", A[0], A[1]) + comp("2", B[0], B[1]) + comp("3", A[0], A[1]) + "</LoteNotaFiscal>").encode()
rl = xr.analisar([("lote.xml", lote)])
check("S4 lote ABRASF: 3 notas de 2 empresas num arquivo só", (rl["resumo"]["documentos"], rl["resumo"]["empresas"]), (3, 2))
check("S5 ABRASF: sem grupo IBS/CBS (ainda não existe nesse layout)", rl["resumo"]["sem_grupo"], 3)

# ---------------- zip, erro, segurança ----------------
buf = io.BytesIO()
with zipfile.ZipFile(buf, "w") as zf:
    zf.writestr("pasta/x1.xml", x1)
    zf.writestr("pasta/x3.xml", x3)
    zf.writestr("leiame.txt", "oi")
rz = xr.analisar([("lote.zip", buf.getvalue())])
check("Z1 zip: lê os XML de dentro", (rz["resumo"]["arquivos"], rz["resumo"]["documentos"]), (2, 2))

re_ = xr.analisar([("ruim.xml", b"<nfeProc><isso nao fecha>"), ("vazio.xml", b"<raiz/>"), ("foto.jpg", b"x")])
check("E1 XML quebrado e sem documento viram erros; foto.jpg (pasta com outros tipos) só é contada como ignorada",
      (re_["resumo"]["documentos"], len(re_["erros"]), re_["resumo"]["arquivos_ignorados"]), (0, 2, 1))

xxe = (b'<?xml version="1.0"?><!DOCTYPE r [<!ENTITY e SYSTEM "file:///C:/Windows/win.ini">]><nfeProc><NFe><infNFe Id="NFe' + b"7" * 44 +
       b'"><ide><mod>55</mod><nNF>1</nNF></ide><emit><CNPJ>11111111000111</CNPJ><xNome>&e;</xNome></emit></infNFe></NFe></nfeProc>')
rx = xr.analisar([("xxe.xml", xxe)])
nome_lido = rx["documentos"][0].emit_nome if rx["documentos"] else ""
check("E2 entidade externa (XXE) não lê arquivo do servidor", "[fonts]" in nome_lido or "for 16-bit" in nome_lido, False)

# ---------------- exportação ----------------
from openpyxl import load_workbook
xl = xr.exportar_xlsx(xr.analisar([("a.xml", x1), ("b.xml", x2), ("c.xml", x3), ("ruim.xml", b"<x")]))
wb = load_workbook(io.BytesIO(xl))
check("X1 xlsx com as abas esperadas", wb.sheetnames, ["Resumo", "Por empresa", "Pendências", "Documentos", "Itens", "CST x cClassTrib x CFOP", "Erros de leitura"])
check("X2 linhas: 2 empresas, 3 documentos", (wb["Por empresa"].max_row - 1, wb["Documentos"].max_row - 1), (2, 3))

# ---------------- template (renderizado com layout de mentira: NÃO sobe o app do Onix, que inicia os agendamentos reais) ----------------
from jinja2 import ChoiceLoader, DictLoader, Environment, FileSystemLoader

env_j = Environment(loader=ChoiceLoader([
    DictLoader({"layouts/onix-layout.html": "{% block title %}{% endblock %}|{% block content %}{% endblock %}"}),
    FileSystemLoader(os.path.join(AQUI, "OnixWeb", "templates")),
]), autoescape=True)
tpl = env_j.get_template("sistemas/RPAS/automacoes/xml_reforma.html")
comum = dict(csrf_token=lambda: "tok", formatar_doc=xr.formatar_doc, rotulo_alerta=xr.ROTULO_ALERTA,
             fmt_brl=lambda v: f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", "."), segment="xml-reforma")
vazio = tpl.render(resultado=None, token=None, aviso=None, form={"agrupar_por": "emitente", "padrao": "000/000001"}, **comum)
check("H1 página sem resultado mostra o formulário", ("Analisar" in vazio and 'name="csrf_token"' in vazio and "Exportar" not in vazio), True)

xss = nfe("8" * 44, "5", ("44444444000144", "&lt;script&gt;alert(1)&lt;/script&gt; LTDA"), C, [("200", "200003", "0.00", "ITEM")], tot_cbs="0.00")
resx = xr.analisar([("a.xml", x1), ("b.xml", x2), ("c.xml", x3), ("s.xml", xss), ("ruim.xml", b"<x")])
pagina = tpl.render(resultado=resx, token="abc", aviso=None, form={"agrupar_por": "emitente", "padrao": "000/000001"}, **comum)
check("H2 página com resultado: empresas, exceção e exportação", all(t in pagina for t in ("EMPRESA A LTDA", "EMPRESA B LTDA", "200/200003", "xml-reforma-exportar/abc", "Exceção")), True)
check("H3 nome de empresa com <script> sai escapado (sem XSS)", ("<script>alert(1)</script>" not in pagina and "&lt;script&gt;alert(1)&lt;/script&gt;" in pagina), True)
check("H4 valores em R$ no formato brasileiro", "0,90" in pagina, True)
check("H5 erro de leitura listado", "ruim.xml" in pagina, True)
pag_part = tpl.render(resultado=xr.analisar([("a.xml", x1)], agrupar_por="participante"), token="t", aviso=None,
                      form={"agrupar_por": "participante", "padrao": "000/000001"}, **comum)
check("H6 agrupado por destinatário mostra o cliente como empresa", "CLIENTE C SA" in pag_part, True)

# ---------------- arquivos reais do Onix (só robustez: não imprime nada dos clientes) ----------------
reais = []
for z in glob.glob(os.path.join(AQUI, "OnixWeb", "rpautomation", "transactionFiles", "*.zip"))[:60]:
    try:
        with zipfile.ZipFile(z) as zf:
            for n in zf.namelist():
                if n.lower().endswith(".xml") and len(reais) < 120:
                    reais.append((os.path.basename(z)[:8] + "/" + n, zf.read(n)))
    except Exception:
        pass
if reais:
    rr = xr.analisar(reais)
    check("R1 arquivos reais do Onix: nenhum erro de leitura", rr["resumo"]["erros"], 0)
    check("R2 arquivos reais do Onix: todos viraram documentos com empresa", (rr["resumo"]["documentos"] > 0, all(e["doc"] for e in rr["empresas"])), (True, True))
    print(f"      (amostra real: {len(reais)} arquivos -> {rr['resumo']['documentos']} documentos, {rr['resumo']['empresas']} empresas, sem grupo IBS/CBS: {rr['resumo']['sem_grupo']})")

print(f"\n{sum(res)}/{len(res)} ok")
sys.exit(0 if all(res) else 1)
