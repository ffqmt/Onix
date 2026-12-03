# -*- encoding: utf-8 -*-
"""Leitura de XML fiscais para a Reforma Tributária: separa por empresa e mostra CBS destacada, CST e cClassTrib de exceção.

(Usado pelo Contai em Utilitários > Leitor de XML (CBS). Existe uma cópia idêntica em C:/Onix/Onix/OnixWeb/addons/xml_reforma.py; ao mudar uma, mude a outra.)

Sem Flask aqui (só funções puras), para dar para testar sem subir o Onix.

Layouts tratados (nomes de tag sem namespace, então vale com qualquer prefixo/versão):
  - NF-e / NFC-e:  infNFe (ide/mod 55|65); por item det/imposto/IBSCBS; total em total/IBSCBSTot
  - CT-e:          infCte (imp/IBSCBS)
  - NFS-e Nacional: infNFSe (+ DPS/infDPS), grupos IBSCBS
  - NFS-e ABRASF (ex.: LoteNotaFiscal/CompNfse/Nfse/InfNfse): ainda sem IBS/CBS, aparece como "sem grupo IBS/CBS"
Um arquivo pode ter vários documentos (lote) e um .zip pode ter vários arquivos.

Regra de "exceção": qualquer combinação CST + cClassTrib diferente das combinações PADRÃO informadas (por padrão só 000/000001,
tributação integral). Não tento dar descrição de cada cClassTrib: a tabela oficial muda e é melhor o usuário ver o código real.
"""
import io
import re
import zipfile
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

from lxml import etree

PADRAO_DEFAULT: Set[Tuple[str, str]] = {("000", "000001")}

MAX_XML_BYTES = 10 * 1024 * 1024          # por arquivo XML
MAX_ZIP_ENTRIES = 20000
MAX_ZIP_UNCOMPRESSED = 500 * 1024 * 1024  # total descompactado de um .zip (proteção contra zip bomb)

_PARSER_ARGS = dict(resolve_entities=False, no_network=True, load_dtd=False, dtd_validation=False, huge_tree=False, remove_comments=True)


# ---------------------------------------------------------------- modelos
@dataclass
class ItemReforma:
    n_item: str = ""
    descricao: str = ""
    cfop: str = ""
    cst: str = ""
    cclasstrib: str = ""
    vbc: Decimal = Decimal("0")
    pcbs: Decimal = Decimal("0")
    vcbs: Decimal = Decimal("0")
    vibs: Decimal = Decimal("0")
    tem_grupo: bool = False
    excecao: bool = False


@dataclass
class Documento:
    arquivo: str = ""
    tipo: str = ""
    chave: str = ""
    numero: str = ""
    serie: str = ""
    emissao: str = ""
    emit_doc: str = ""
    emit_nome: str = ""
    part_papel: str = ""
    part_doc: str = ""
    part_nome: str = ""
    valor_total: Decimal = Decimal("0")
    itens: List[ItemReforma] = field(default_factory=list)
    vcbs_total: Decimal = Decimal("0")
    vibs_total: Decimal = Decimal("0")
    tem_grupo: bool = False
    cbs_destacada: bool = False
    excecoes: List[str] = field(default_factory=list)   # "CST/cClassTrib" distintos que fogem do padrão
    alertas: List[str] = field(default_factory=list)

    def combos(self) -> List[Dict[str, Any]]:
        """CST/cClassTrib/CFOP distintos do documento (só itens com grupo IBS/CBS), com quantos itens usam cada combinação
        (nota com 100 itens não vira 100 linhas na tela). `excecao` segue só CST + cClassTrib."""
        cont: Dict[Tuple[str, str, str, bool], int] = {}
        for it in self.itens:
            if not it.tem_grupo:
                continue
            k = (it.cst or "?", it.cclasstrib or "?", it.cfop or "", it.excecao)
            cont[k] = cont.get(k, 0) + 1
        return [{"cst": k[0], "cclass": k[1], "cfop": k[2], "excecao": k[3], "qtd": n} for k, n in cont.items()]

    def cfops(self) -> List[str]:
        """CFOP distintos do documento (todos os itens, com ou sem grupo IBS/CBS), na ordem em que aparecem."""
        out: List[str] = []
        for it in self.itens:
            if it.cfop and it.cfop not in out:
                out.append(it.cfop)
        return out


# ---------------------------------------------------------------- helpers
def so_digitos(s: Any) -> str:
    return re.sub(r"\D", "", str(s or ""))


def formatar_doc(doc: str) -> str:
    d = so_digitos(doc)
    if len(d) == 14:
        return f"{d[:2]}.{d[2:5]}.{d[5:8]}/{d[8:12]}-{d[12:]}"
    if len(d) == 11:
        return f"{d[:3]}.{d[3:6]}.{d[6:9]}-{d[9:]}"
    return str(doc or "")


def _dec(s: Any) -> Decimal:
    try:
        return Decimal(str(s).strip().replace(",", ".")) if str(s or "").strip() else Decimal("0")
    except (InvalidOperation, ValueError):
        return Decimal("0")


def _txt(node: Optional[etree._Element], path: str, default: str = "") -> str:
    if node is None:
        return default
    el = node.find(path)
    if el is None or el.text is None:
        return default
    return el.text.strip()


def _strip_ns(root: etree._Element) -> None:
    for el in root.iter():
        if isinstance(el.tag, str) and "}" in el.tag:
            el.tag = el.tag.split("}", 1)[1]


def parse_padrao(texto: str) -> Set[Tuple[str, str]]:
    """'000/000001, 010/010001' -> {('000','000001'), ('010','010001')}. Vazio = padrão default."""
    out: Set[Tuple[str, str]] = set()
    for parte in re.split(r"[;,\s]+", str(texto or "").strip()):
        m = re.fullmatch(r"(\d{1,3})\s*[/:|-]\s*(\d{1,6})", parte.strip())
        if m:
            out.add((m.group(1).zfill(3), m.group(2).zfill(6)))
    return out or set(PADRAO_DEFAULT)


# ---------------------------------------------------------------- leitura dos grupos IBS/CBS
def _ler_ibscbs(node: etree._Element) -> Dict[str, Any]:
    """Lê um elemento IBSCBS (de item, de total ou de NFS-e) procurando as tags por nome em qualquer nível abaixo dele."""
    cst = _txt(node, ".//CST")
    cclass = _txt(node, ".//cClassTrib")
    g = node.find(".//gIBSCBS")
    base = g if g is not None else node
    vbc = _dec(_txt(base, ".//vBC"))
    gcbs = node.find(".//gCBS")
    pcbs = _dec(_txt(gcbs, "pCBS")) if gcbs is not None else _dec(_txt(node, ".//pCBS"))
    vcbs = _dec(_txt(gcbs, "vCBS")) if gcbs is not None else _dec(_txt(node, ".//vCBS"))
    vibs = _dec(_txt(node, ".//gIBS/vIBS")) or _dec(_txt(base, "vIBS"))
    return {
        "cst": cst.zfill(3) if cst else "",
        "cclasstrib": cclass.zfill(6) if cclass else "",
        "vbc": vbc, "pcbs": pcbs, "vcbs": vcbs, "vibs": vibs,
    }


def _aplicar_ibscbs(item: ItemReforma, d: Dict[str, Any]) -> None:
    item.tem_grupo = True
    item.cst = item.cst or d["cst"]
    item.cclasstrib = item.cclasstrib or d["cclasstrib"]
    item.vbc, item.pcbs, item.vcbs, item.vibs = (item.vbc or d["vbc"], item.pcbs or d["pcbs"], item.vcbs or d["vcbs"], item.vibs or d["vibs"])


# ---------------------------------------------------------------- por tipo de documento
def _doc_nfe(inf: etree._Element, arquivo: str) -> Documento:
    mod = _txt(inf, "ide/mod")
    doc = Documento(arquivo=arquivo, tipo="NFC-e" if mod == "65" else "NF-e")
    chave = (inf.get("Id") or "")
    doc.chave = so_digitos(chave)
    doc.numero = _txt(inf, "ide/nNF")
    doc.serie = _txt(inf, "ide/serie")
    doc.emissao = (_txt(inf, "ide/dhEmi") or _txt(inf, "ide/dEmi"))[:10]
    doc.emit_doc = so_digitos(_txt(inf, "emit/CNPJ") or _txt(inf, "emit/CPF"))
    doc.emit_nome = _txt(inf, "emit/xNome")
    doc.part_papel = "Destinatário"
    doc.part_doc = so_digitos(_txt(inf, "dest/CNPJ") or _txt(inf, "dest/CPF") or _txt(inf, "dest/idEstrangeiro"))
    doc.part_nome = _txt(inf, "dest/xNome")
    doc.valor_total = _dec(_txt(inf, "total/ICMSTot/vNF"))
    for det in inf.findall("det"):
        item = ItemReforma(n_item=det.get("nItem") or "", descricao=_txt(det, "prod/xProd"), cfop=_txt(det, "prod/CFOP"))
        ib = det.find("imposto/IBSCBS")
        if ib is not None:
            _aplicar_ibscbs(item, _ler_ibscbs(ib))
        doc.itens.append(item)
    tot = inf.find("total/IBSCBSTot")
    if tot is not None:
        doc.vcbs_total = _dec(_txt(tot, "gCBS/vCBS"))
        doc.vibs_total = _dec(_txt(tot, "gIBS/vIBS"))
        doc.tem_grupo = True
    return doc


def _doc_cte(inf: etree._Element, arquivo: str) -> Documento:
    doc = Documento(arquivo=arquivo, tipo="CT-e")
    doc.chave = so_digitos(inf.get("Id") or "")
    doc.numero = _txt(inf, "ide/nCT")
    doc.serie = _txt(inf, "ide/serie")
    doc.emissao = _txt(inf, "ide/dhEmi")[:10]
    doc.emit_doc = so_digitos(_txt(inf, "emit/CNPJ") or _txt(inf, "emit/CPF"))
    doc.emit_nome = _txt(inf, "emit/xNome")
    doc.part_papel = "Tomador"
    toma4 = inf.find("ide/toma4")
    if toma4 is not None:
        papel = toma4
    else:
        codigo = _txt(inf, "ide/toma3/toma")
        papel = inf.find({"0": "rem", "1": "exped", "2": "receb", "3": "dest"}.get(codigo, "dest"))
    doc.part_doc = so_digitos(_txt(papel, "CNPJ") or _txt(papel, "CPF"))
    doc.part_nome = _txt(papel, "xNome")
    doc.valor_total = _dec(_txt(inf, "vPrest/vTPrest"))
    item = ItemReforma(n_item="1", descricao="Prestação de serviço de transporte", cfop=_txt(inf, "ide/CFOP"))
    ib = inf.find("imp/IBSCBS")
    if ib is not None:
        _aplicar_ibscbs(item, _ler_ibscbs(ib))
    doc.itens.append(item)
    return doc


def _doc_nfse_nacional(inf: etree._Element, arquivo: str) -> Documento:
    doc = Documento(arquivo=arquivo, tipo="NFS-e")
    doc.chave = so_digitos(inf.get("Id") or "")
    doc.numero = _txt(inf, "nNFSe")
    doc.serie = _txt(inf, "DPS/infDPS/serie")
    doc.emissao = (_txt(inf, "DPS/infDPS/dhEmi") or _txt(inf, "dhProc"))[:10]
    doc.emit_doc = so_digitos(_txt(inf, "emit/CNPJ") or _txt(inf, "emit/CPF"))
    doc.emit_nome = _txt(inf, "emit/xNome")
    doc.part_papel = "Tomador"
    doc.part_doc = so_digitos(_txt(inf, "DPS/infDPS/toma/CNPJ") or _txt(inf, "DPS/infDPS/toma/CPF"))
    doc.part_nome = _txt(inf, "DPS/infDPS/toma/xNome")
    doc.valor_total = _dec(_txt(inf, "DPS/infDPS/valores/vServPrest/vServ"))
    item = ItemReforma(n_item="1", descricao=_txt(inf, "DPS/infDPS/serv/cServ/xDescServ"))
    for ib in inf.iter("IBSCBS"):     # o declarado (infDPS) e o calculado (infNFSe) se complementam
        _aplicar_ibscbs(item, _ler_ibscbs(ib))
    doc.itens.append(item)
    return doc


def _doc_nfse_abrasf(inf: etree._Element, arquivo: str) -> Documento:
    doc = Documento(arquivo=arquivo, tipo="NFS-e")
    doc.numero = _txt(inf, "Numero")
    doc.emissao = _txt(inf, "DataEmissao")[:10]
    prest = inf.find("PrestadorServico")
    doc.emit_doc = so_digitos(_txt(prest, "IdentificacaoPrestador/CpfCnpj/Cnpj") or _txt(prest, "IdentificacaoPrestador/Cnpj")
                              or _txt(prest, "IdentificacaoPrestador/CpfCnpj/Cpf"))
    doc.emit_nome = _txt(prest, "RazaoSocial")
    doc.part_papel = "Tomador"
    toma = inf.find(".//TomadorServico") if inf.find(".//TomadorServico") is not None else inf.find(".//Tomador")
    doc.part_doc = so_digitos(_txt(toma, "IdentificacaoTomador/CpfCnpj/Cnpj") or _txt(toma, "IdentificacaoTomador/CpfCnpj/Cpf")
                              or _txt(toma, "IdentificacaoTomador/Cnpj"))
    doc.part_nome = _txt(toma, "RazaoSocial")
    doc.valor_total = _dec(_txt(inf, ".//ValorServicos") or _txt(inf, "ValoresNfse/BaseCalculo"))
    item = ItemReforma(n_item="1", descricao=_txt(inf, ".//Discriminacao")[:120])
    for ib in inf.iter("IBSCBS"):
        _aplicar_ibscbs(item, _ler_ibscbs(ib))
    doc.itens.append(item)
    return doc


# ---------------------------------------------------------------- classificação
def classificar(doc: Documento, padrao: Set[Tuple[str, str]]) -> Documento:
    """Preenche CBS destacada, exceções e alertas. Sem CST/cClassTrib num item com grupo conta como exceção (dado incompleto)."""
    soma_itens = sum((i.vcbs for i in doc.itens), Decimal("0"))
    if not doc.vcbs_total:
        doc.vcbs_total = soma_itens
    if not doc.vibs_total:
        doc.vibs_total = sum((i.vibs for i in doc.itens), Decimal("0"))
    doc.tem_grupo = doc.tem_grupo or any(i.tem_grupo for i in doc.itens)
    doc.cbs_destacada = doc.vcbs_total > 0

    excecoes: List[str] = []
    padrao_sem_cbs = False
    for it in doc.itens:
        if not it.tem_grupo:
            continue
        combo = (it.cst, it.cclasstrib)
        it.excecao = combo not in padrao
        if it.excecao:
            rotulo = f"{it.cst or '?'}/{it.cclasstrib or '?'}"
            if rotulo not in excecoes:
                excecoes.append(rotulo)
        elif it.vcbs <= 0 and doc.vcbs_total <= 0:
            padrao_sem_cbs = True
    doc.excecoes = excecoes

    doc.alertas = []
    if not doc.tem_grupo:
        doc.alertas.append("SEM_IBSCBS")
    if excecoes:
        doc.alertas.append("EXCECAO")
    if padrao_sem_cbs:
        doc.alertas.append("PADRAO_SEM_CBS")
    return doc


ROTULO_ALERTA = {
    "SEM_IBSCBS": "Sem grupo IBS/CBS no XML",
    "EXCECAO": "CST/cClassTrib fora do padrão (exceção)",
    "PADRAO_SEM_CBS": "CST/cClassTrib padrão, mas CBS não destacada",
}


# ---------------------------------------------------------------- leitura de arquivos
def _documentos_de_xml(nome: str, conteudo: bytes) -> List[Documento]:
    if len(conteudo) > MAX_XML_BYTES:
        raise ValueError(f"arquivo maior que {MAX_XML_BYTES // (1024 * 1024)} MB")
    root = etree.fromstring(conteudo, etree.XMLParser(**_PARSER_ARGS))
    _strip_ns(root)
    docs: List[Documento] = []
    for el in root.iter():
        if not isinstance(el.tag, str):
            continue
        tag = el.tag
        if tag == "infNFe":
            docs.append(_doc_nfe(el, nome))
        elif tag in ("infCte", "infCTe"):
            docs.append(_doc_cte(el, nome))
        elif tag == "infNFSe":
            docs.append(_doc_nfse_nacional(el, nome))
        elif tag == "InfNfse":
            docs.append(_doc_nfse_abrasf(el, nome))
    return docs


def expandir_arquivos(arquivos: Iterable[Tuple[str, bytes]]) -> Tuple[List[Tuple[str, bytes]], List[Tuple[str, str]], int]:
    """Abre os .zip e devolve (xmls, erros, ignorados). Erro de zip/arquivo grande vai em `erros` (arquivo, motivo); outros tipos de
    arquivo (PDF, imagem... quando o usuário envia uma pasta inteira) só são contados em `ignorados`, sem poluir a lista de erros."""
    xmls: List[Tuple[str, bytes]] = []
    erros: List[Tuple[str, str]] = []
    ignorados = 0
    for nome, conteudo in arquivos:
        baixo = (nome or "").lower()
        if baixo.endswith(".zip"):
            try:
                with zipfile.ZipFile(io.BytesIO(conteudo)) as zf:
                    infos = [i for i in zf.infolist() if not i.is_dir() and i.filename.lower().endswith(".xml")]
                    if len(infos) > MAX_ZIP_ENTRIES:
                        raise ValueError(f"mais de {MAX_ZIP_ENTRIES} arquivos dentro do zip")
                    if sum(i.file_size for i in infos) > MAX_ZIP_UNCOMPRESSED:
                        raise ValueError("conteúdo descompactado grande demais")
                    for info in infos:
                        if info.file_size > MAX_XML_BYTES:
                            erros.append((f"{nome}/{info.filename}", "XML maior que o limite"))
                            continue
                        xmls.append((f"{nome}/{info.filename}", zf.read(info)))
            except Exception as e:
                erros.append((nome, f"zip inválido ({e})"))
        elif baixo.endswith(".xml"):
            xmls.append((nome, conteudo))
        else:
            ignorados += 1
    return xmls, erros, ignorados


def _novo_acum() -> Dict[str, Any]:
    return {"docs": 0, "itens": 0, "valor": 0.0, "base": 0.0, "cbs": 0.0, "ibs": 0.0, "com_cbs": 0, "excecoes": 0, "sem_grupo": 0}


def _quebras(documentos: List[Documento]) -> Dict[str, Any]:
    """Totais gerais e quebras por tipo, mês, CST/cClassTrib e CFOP. Tudo em float (vai direto para JSON e para o Excel)."""
    por_tipo: Dict[str, Dict[str, Any]] = {}
    por_mes: Dict[str, Dict[str, Any]] = {}
    por_cst: Dict[Tuple[str, str], Dict[str, Any]] = {}
    por_cfop: Dict[str, Dict[str, Any]] = {}
    itens_total = 0
    valor_total = base_total = ibs_total = 0.0
    for d in documentos:
        vbase = sum((float(i.vbc) for i in d.itens), 0.0)
        itens_total += len(d.itens)
        valor_total += float(d.valor_total)
        base_total += vbase
        ibs_total += float(d.vibs_total)
        for mapa, chave in ((por_tipo, d.tipo or "?"), (por_mes, (d.emissao or "")[:7] or "sem data")):
            a = mapa.setdefault(chave, _novo_acum())
            a["docs"] += 1
            a["itens"] += len(d.itens)
            a["valor"] += float(d.valor_total)
            a["base"] += vbase
            a["cbs"] += float(d.vcbs_total)
            a["ibs"] += float(d.vibs_total)
            a["com_cbs"] += 1 if d.cbs_destacada else 0
            a["excecoes"] += 1 if "EXCECAO" in d.alertas else 0
            a["sem_grupo"] += 1 if "SEM_IBSCBS" in d.alertas else 0
        vistos_cst: Set[Tuple[str, str]] = set()
        vistos_cfop: Set[str] = set()
        for it in d.itens:
            k = (it.cst or "?", it.cclasstrib or "?") if it.tem_grupo else ("sem grupo", "-")
            a = por_cst.setdefault(k, {**_novo_acum(), "excecao": it.excecao})
            a["itens"] += 1
            a["base"] += float(it.vbc)
            a["cbs"] += float(it.vcbs)
            a["ibs"] += float(it.vibs)
            if k not in vistos_cst:
                vistos_cst.add(k)
                a["docs"] += 1
            cf = it.cfop or "(sem CFOP)"
            b = por_cfop.setdefault(cf, _novo_acum())
            b["itens"] += 1
            b["base"] += float(it.vbc)
            b["cbs"] += float(it.vcbs)
            b["ibs"] += float(it.vibs)
            if cf not in vistos_cfop:
                vistos_cfop.add(cf)
                b["docs"] += 1
                b["valor"] += float(d.valor_total)
    return {
        "itens": itens_total, "valor_total": valor_total, "base_total": base_total, "vibs_total": ibs_total,
        "por_tipo": [{"tipo": k, **v} for k, v in sorted(por_tipo.items(), key=lambda kv: -kv[1]["docs"])],
        "por_mes": [{"mes": k, **v} for k, v in sorted(por_mes.items())],
        "por_cst": [{"cst": k[0], "cclass": k[1], **v} for k, v in sorted(por_cst.items(), key=lambda kv: -kv[1]["itens"])],
        "por_cfop": [{"cfop": k, **v} for k, v in sorted(por_cfop.items(), key=lambda kv: -kv[1]["itens"])],
    }


class Acumulador:
    """Análise em lotes: a tela envia a pasta aos poucos (centenas de arquivos por vez) e o servidor vai somando. Guarda só os
    documentos já lidos (não os bytes dos XML), então uma pasta grande não estoura a memória. Duplicados entram uma vez só,
    mesmo quando aparecem em lotes diferentes."""

    def __init__(self, agrupar_por: str = "emitente", padrao: Optional[Set[Tuple[str, str]]] = None):
        self.agrupar_por = "participante" if agrupar_por == "participante" else "emitente"
        self.padrao: Set[Tuple[str, str]] = set(padrao or PADRAO_DEFAULT)
        self.documentos: List[Documento] = []
        self.erros: List[Tuple[str, str]] = []
        self.arquivos = 0
        self.duplicados = 0
        self.ignorados = 0
        self._vistos: Set[str] = set()

    def adicionar(self, arquivos: Iterable[Tuple[str, bytes]]) -> None:
        xmls, erros, ignorados = expandir_arquivos(arquivos)
        self.erros.extend(erros)
        self.ignorados += ignorados
        self.arquivos += len(xmls)
        for nome, conteudo in xmls:
            try:
                docs = _documentos_de_xml(nome, conteudo)
            except Exception as e:
                self.erros.append((nome, f"XML ilegível ({str(e)[:120]})"))
                continue
            if not docs:
                self.erros.append((nome, "nenhum documento fiscal reconhecido (NF-e, NFC-e, CT-e, NFS-e)"))
                continue
            for d in docs:
                chave_unica = d.chave or f"{d.tipo}|{d.emit_doc}|{d.numero}|{d.serie}"
                if chave_unica in self._vistos:
                    self.duplicados += 1
                    continue
                self._vistos.add(chave_unica)
                self.documentos.append(classificar(d, self.padrao))

    def progresso(self) -> Dict[str, Any]:
        """Contagem barata para a barra de progresso entre os lotes (não monta as empresas)."""
        return {"arquivos": self.arquivos, "documentos": len(self.documentos), "erros": len(self.erros),
                "duplicados_ignorados": self.duplicados, "arquivos_ignorados": self.ignorados}

    def resultado(self) -> Dict[str, Any]:
        documentos = self.documentos
        por_empresa: Dict[str, Dict[str, Any]] = {}
        for d in documentos:
            doc_emp, nome_emp = (d.emit_doc, d.emit_nome) if self.agrupar_por != "participante" else (d.part_doc, d.part_nome)
            chave = doc_emp or "SEM_CNPJ"
            e = por_empresa.setdefault(chave, {"doc": doc_emp, "nome": nome_emp or "(sem nome)", "documentos": [], "total_docs": 0,
                                               "com_cbs": 0, "excecoes": 0, "sem_grupo": 0, "padrao_sem_cbs": 0,
                                               "vcbs": Decimal("0"), "valor_total": Decimal("0")})
            e["documentos"].append(d)
            e["total_docs"] += 1
            e["com_cbs"] += 1 if d.cbs_destacada else 0
            e["excecoes"] += 1 if "EXCECAO" in d.alertas else 0
            e["sem_grupo"] += 1 if "SEM_IBSCBS" in d.alertas else 0
            e["padrao_sem_cbs"] += 1 if "PADRAO_SEM_CBS" in d.alertas else 0
            e["vcbs"] += d.vcbs_total
            e["valor_total"] += d.valor_total
        empresas = sorted(por_empresa.values(), key=lambda x: (x["nome"] or "").upper())
        for e in empresas:
            e["documentos"].sort(key=lambda d: (d.emissao, d.numero))

        resumo = {
            **_quebras(documentos),
            "arquivos": self.arquivos,
            "documentos": len(documentos),
            "duplicados_ignorados": self.duplicados,
            "arquivos_ignorados": self.ignorados,
            "empresas": len(empresas),
            "com_cbs": sum(1 for d in documentos if d.cbs_destacada),
            "excecoes": sum(1 for d in documentos if "EXCECAO" in d.alertas),
            "sem_grupo": sum(1 for d in documentos if "SEM_IBSCBS" in d.alertas),
            "padrao_sem_cbs": sum(1 for d in documentos if "PADRAO_SEM_CBS" in d.alertas),
            "vcbs_total": sum((d.vcbs_total for d in documentos), Decimal("0")),
            "erros": len(self.erros),
            "agrupar_por": self.agrupar_por,
            "padrao": sorted(f"{a}/{b}" for a, b in self.padrao),
        }
        return {"documentos": documentos, "empresas": empresas, "resumo": resumo, "erros": self.erros}


def analisar(arquivos: Iterable[Tuple[str, bytes]], *, agrupar_por: str = "emitente",
             padrao: Optional[Set[Tuple[str, str]]] = None) -> Dict[str, Any]:
    """Lê tudo de uma vez e devolve {documentos, empresas, resumo, erros}. `agrupar_por`: 'emitente' (padrão) ou 'participante'
    (destinatário/tomador). Documentos duplicados (mesma chave, ou mesmo emitente+número+série) entram uma vez só."""
    acc = Acumulador(agrupar_por, padrao)
    acc.adicionar(arquivos)
    return acc.resultado()


# ---------------------------------------------------------------- exportação
ACAO_ALERTA = {
    "SEM_IBSCBS": "Conferir com o emissor/ERP se a nota já sai com os campos da Reforma (IBS/CBS); pode ser layout antigo.",
    "EXCECAO": "Conferir se a exceção está correta (redução, isenção, diferimento etc.) e se o cClassTrib bate com a operação.",
    "PADRAO_SEM_CBS": "CST padrão (tributação integral) sem CBS destacada: conferir alíquota e base de cálculo.",
}


def _data(txt: str):
    try:
        from datetime import date
        return date.fromisoformat((txt or "")[:10])
    except Exception:
        return txt or None


def exportar_xlsx(resultado: Dict[str, Any]) -> bytes:
    """Pasta de trabalho organizada para conferência: Resumo, Por empresa, Pendências, Documentos, Itens, CST x cClassTrib x CFOP
    e Erros de leitura. As listas viram tabelas do Excel (filtro, ordenação e listras prontos)."""
    from datetime import datetime
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter
    from openpyxl.worksheet.table import Table, TableStyleInfo

    resumo = resultado["resumo"]
    docs: List[Documento] = resultado["documentos"]
    agrup_part = resumo.get("agrupar_por") == "participante"

    AZUL = PatternFill("solid", start_color="1F3864")
    CINZA = PatternFill("solid", start_color="F2F2F2")
    AMARELO = PatternFill("solid", start_color="FFF2CC")
    VERMELHO = PatternFill("solid", start_color="F8CBAD")
    VERDE = PatternFill("solid", start_color="E2EFDA")
    BRANCO_B = Font(bold=True, color="FFFFFF")
    FINO = Side(style="thin", color="BFBFBF")
    MOEDA, PCT, INT, DATA = '"R$" #,##0.00', "0.0%", "#,##0", "dd/mm/yyyy"

    wb = Workbook()
    tabelas = {"n": 0}

    def larguras(ws, ws_larg):
        for i, w in enumerate(ws_larg, 1):
            ws.column_dimensions[get_column_letter(i)].width = w

    def tabela(ws, cab, linhas, larg, fmts=None, linha0=1, nome="Tab"):
        """Escreve cabeçalho + linhas a partir de `linha0` e transforma em tabela do Excel (se houver linhas)."""
        fmts = fmts or {}
        for j, c in enumerate(cab, 1):
            cel = ws.cell(row=linha0, column=j, value=c)
            cel.font, cel.fill = BRANCO_B, AZUL
            cel.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        for i, lin in enumerate(linhas, linha0 + 1):
            for j, v in enumerate(lin, 1):
                cel = ws.cell(row=i, column=j, value=v)
                if j in fmts:
                    cel.number_format = fmts[j]
        if linhas:
            tabelas["n"] += 1
            t = Table(displayName=f"{nome}{tabelas['n']}", ref=f"A{linha0}:{get_column_letter(len(cab))}{linha0 + len(linhas)}")
            t.tableStyleInfo = TableStyleInfo(name="TableStyleMedium2", showRowStripes=True)
            ws.add_table(t)
        larguras(ws, larg)
        ws.row_dimensions[linha0].height = 30

    def pct(a, b):
        return (a / b) if b else 0.0

    # ---------------- Resumo
    ws = wb.active
    ws.title = "Resumo"
    ws.sheet_view.showGridLines = False
    ws["A1"] = "Leitor de XML (CBS) - Resumo da análise"
    ws["A1"].font = Font(bold=True, size=16, color="1F3864")
    ws["A2"] = f"Gerado em {datetime.now():%d/%m/%Y %H:%M}  |  Empresas separadas por: {'destinatário/tomador' if agrup_part else 'emitente'}  |  CST/cClassTrib padrão: {', '.join(resumo.get('padrao', []))}"
    ws["A2"].font = Font(italic=True, color="595959")
    docs_n = resumo["documentos"]
    kpis = [
        ("Arquivos XML lidos", resumo["arquivos"], INT), ("Documentos", docs_n, INT), ("Empresas", resumo["empresas"], INT),
        ("Itens", resumo.get("itens", 0), INT), ("Valor total dos documentos", resumo.get("valor_total", 0.0), MOEDA),
        ("Base IBS/CBS (soma dos itens)", resumo.get("base_total", 0.0), MOEDA),
        ("CBS destacada (total)", float(resumo["vcbs_total"]), MOEDA), ("IBS destacado (total)", resumo.get("vibs_total", 0.0), MOEDA),
        ("Documentos com CBS destacada", resumo["com_cbs"], INT), ("  % do total", pct(resumo["com_cbs"], docs_n), PCT),
        ("Documentos com exceção (CST/cClassTrib fora do padrão)", resumo["excecoes"], INT), ("  % do total", pct(resumo["excecoes"], docs_n), PCT),
        ("Documentos sem grupo IBS/CBS", resumo["sem_grupo"], INT), ("  % do total", pct(resumo["sem_grupo"], docs_n), PCT),
        ("Padrão, mas CBS não destacada", resumo["padrao_sem_cbs"], INT),
        ("Repetidos ignorados", resumo["duplicados_ignorados"], INT), ("Arquivos que não são XML/ZIP (ignorados)", resumo.get("arquivos_ignorados", 0), INT),
        ("Arquivos com problema de leitura", resumo["erros"], INT),
    ]
    ws["A4"], ws["B4"] = "Indicador", "Valor"
    for c in ("A4", "B4"):
        ws[c].font, ws[c].fill = BRANCO_B, AZUL
    for i, (nome, val, fmt) in enumerate(kpis, 5):
        ws.cell(row=i, column=1, value=nome)
        cel = ws.cell(row=i, column=2, value=val)
        cel.number_format = fmt
        cel.alignment = Alignment(horizontal="right")
        for col in (1, 2):
            ws.cell(row=i, column=col).border = Border(bottom=FINO)
            if nome.strip().startswith("%") or nome.startswith("  %"):
                ws.cell(row=i, column=col).font = Font(italic=True, color="595959")
    lin = 5 + len(kpis) + 1

    # Atenção
    avisos = []
    if resumo["sem_grupo"]:
        avisos.append((VERMELHO, f"{resumo['sem_grupo']} documento(s) sem grupo IBS/CBS no XML. Se todos de um tipo estão assim, o emissor provavelmente ainda não gera os campos da Reforma (veja a quebra por tipo abaixo)."))
    if resumo["excecoes"]:
        avisos.append((AMARELO, f"{resumo['excecoes']} documento(s) com CST/cClassTrib de exceção. Veja a aba Pendências."))
    if resumo["padrao_sem_cbs"]:
        avisos.append((AMARELO, f"{resumo['padrao_sem_cbs']} documento(s) com CST padrão e CBS não destacada."))
    if resumo["erros"]:
        avisos.append((VERMELHO, f"{resumo['erros']} arquivo(s) não puderam ser lidos. Veja a aba Erros de leitura."))
    if not avisos:
        avisos.append((VERDE, "Nenhuma pendência encontrada."))
    ws.cell(row=lin, column=1, value="Atenção").font = Font(bold=True, size=12, color="1F3864")
    for k, (fill, txt) in enumerate(avisos, lin + 1):
        c = ws.cell(row=k, column=1, value=txt)
        c.fill, c.alignment = fill, Alignment(wrap_text=True, vertical="top")
        ws.merge_cells(start_row=k, start_column=1, end_row=k, end_column=8)
        ws.row_dimensions[k].height = 32
    lin += len(avisos) + 2

    def bloco(titulo, cab, linhas, fmts):
        nonlocal lin
        ws.cell(row=lin, column=1, value=titulo).font = Font(bold=True, size=12, color="1F3864")
        lin += 1
        for j, c in enumerate(cab, 1):
            cel = ws.cell(row=lin, column=j, value=c)
            cel.font, cel.fill = BRANCO_B, AZUL
            cel.alignment = Alignment(horizontal="center", wrap_text=True)
        for lx in linhas:
            lin += 1
            for j, v in enumerate(lx, 1):
                cel = ws.cell(row=lin, column=j, value=v)
                cel.border = Border(bottom=FINO)
                if j in fmts:
                    cel.number_format = fmts[j]
        lin += 2

    bloco("Por tipo de documento", ["Tipo", "Documentos", "Itens", "Com CBS destacada", "Com exceção", "Sem grupo IBS/CBS", "Valor (R$)", "CBS (R$)", "IBS (R$)"],
          [[t["tipo"], t["docs"], t["itens"], t["com_cbs"], t["excecoes"], t["sem_grupo"], t["valor"], t["cbs"], t["ibs"]] for t in resumo.get("por_tipo", [])],
          {2: INT, 3: INT, 4: INT, 5: INT, 6: INT, 7: MOEDA, 8: MOEDA, 9: MOEDA})
    bloco("Por CST / cClassTrib", ["CST", "cClassTrib", "Situação", "Documentos", "Itens", "Base (R$)", "CBS (R$)", "IBS (R$)"],
          [[c["cst"], c["cclass"], "EXCEÇÃO" if c.get("excecao") else ("sem grupo" if c["cst"] == "sem grupo" else "padrão"), c["docs"], c["itens"], c["base"], c["cbs"], c["ibs"]]
           for c in resumo.get("por_cst", [])], {4: INT, 5: INT, 6: MOEDA, 7: MOEDA, 8: MOEDA})
    bloco("Por CFOP", ["CFOP", "Documentos", "Itens", "Base (R$)", "CBS (R$)", "IBS (R$)"],
          [[c["cfop"], c["docs"], c["itens"], c["base"], c["cbs"], c["ibs"]] for c in resumo.get("por_cfop", [])], {2: INT, 3: INT, 4: MOEDA, 5: MOEDA, 6: MOEDA})
    bloco("Por mês de emissão", ["Mês", "Documentos", "Com CBS destacada", "Com exceção", "Sem grupo IBS/CBS", "Valor (R$)", "CBS (R$)", "IBS (R$)"],
          [[m["mes"], m["docs"], m["com_cbs"], m["excecoes"], m["sem_grupo"], m["valor"], m["cbs"], m["ibs"]] for m in resumo.get("por_mes", [])],
          {2: INT, 3: INT, 4: INT, 5: INT, 6: MOEDA, 7: MOEDA, 8: MOEDA})
    larguras(ws, [52, 16, 16, 18, 16, 20, 18, 16, 16])

    # ---------------- Por empresa
    ws2 = wb.create_sheet("Por empresa")
    linhas = []
    for e in resultado["empresas"]:
        linhas.append([formatar_doc(e["doc"]), e["nome"], e["total_docs"], sum(len(d.itens) for d in e["documentos"]), e["com_cbs"],
                       e["total_docs"] - e["com_cbs"], e["excecoes"], e["sem_grupo"], e["padrao_sem_cbs"],
                       pct(e["com_cbs"], e["total_docs"]), float(e["valor_total"]), float(e["vcbs"])])
    tabela(ws2, ["CNPJ/CPF", "Empresa", "Documentos", "Itens", "Com CBS destacada", "Sem CBS destacada", "Com exceção", "Sem grupo IBS/CBS",
                 "Padrão sem CBS", "% com CBS", "Valor (R$)", "CBS (R$)"], linhas,
           [20, 46, 12, 10, 14, 14, 12, 14, 12, 10, 18, 16], {3: INT, 4: INT, 5: INT, 6: INT, 7: INT, 8: INT, 9: INT, 10: PCT, 11: MOEDA, 12: MOEDA}, nome="Empresas")
    ws2.freeze_panes = "C2"

    # ---------------- Pendências
    ws3 = wb.create_sheet("Pendências")
    linhas = []
    for d in docs:
        if not d.alertas:
            continue
        emp_doc, emp_nome = (d.part_doc, d.part_nome) if agrup_part else (d.emit_doc, d.emit_nome)
        for a in d.alertas:
            motivo = ROTULO_ALERTA.get(a, a) + (f": {', '.join(d.excecoes)}" if a == "EXCECAO" and d.excecoes else "")
            linhas.append([formatar_doc(emp_doc), emp_nome, d.tipo, d.numero, d.serie, _data(d.emissao), motivo, ACAO_ALERTA.get(a, ""),
                           ", ".join(d.cfops()), float(d.valor_total), float(d.vcbs_total), d.arquivo])
    tabela(ws3, ["CNPJ/CPF", "Empresa", "Tipo", "Número", "Série", "Emissão", "Pendência", "O que conferir", "CFOP", "Valor (R$)", "CBS (R$)", "Arquivo"], linhas,
           [20, 40, 9, 12, 7, 12, 46, 60, 16, 16, 14, 40], {6: DATA, 10: MOEDA, 11: MOEDA}, nome="Pendencias")
    ws3.freeze_panes = "C2"
    for row in ws3.iter_rows(min_row=2, min_col=7, max_col=7):
        for cel in row:
            cel.fill = VERMELHO if "Sem grupo" in str(cel.value) else AMARELO
            cel.alignment = Alignment(wrap_text=True, vertical="top")

    # ---------------- Documentos
    ws4 = wb.create_sheet("Documentos")
    linhas = []
    for d in docs:
        emp_doc, emp_nome = (d.part_doc, d.part_nome) if agrup_part else (d.emit_doc, d.emit_nome)
        csts = sorted({i.cst for i in d.itens if i.tem_grupo and i.cst})
        classes = sorted({i.cclasstrib for i in d.itens if i.tem_grupo and i.cclasstrib})
        linhas.append([formatar_doc(emp_doc), emp_nome, d.tipo, d.numero, d.serie, _data(d.emissao),
                       f"{formatar_doc(d.emit_doc)} {d.emit_nome}".strip(), f"{formatar_doc(d.part_doc)} {d.part_nome}".strip(), d.part_papel,
                       float(d.valor_total), sum(float(i.vbc) for i in d.itens), "Sim" if d.cbs_destacada else "Não", float(d.vcbs_total), float(d.vibs_total),
                       len(d.itens), ", ".join(d.cfops()), ", ".join(csts), ", ".join(classes), "Sim" if "EXCECAO" in d.alertas else "Não",
                       ", ".join(d.excecoes), "; ".join(ROTULO_ALERTA.get(a, a) for a in d.alertas), d.chave, d.arquivo])
    tabela(ws4, ["CNPJ/CPF (empresa)", "Empresa", "Tipo", "Número", "Série", "Emissão", "Emitente", "Destinatário/Tomador", "Papel", "Valor (R$)",
                 "Base IBS/CBS (R$)", "CBS destacada", "CBS (R$)", "IBS (R$)", "Itens", "CFOP", "CST", "cClassTrib", "Exceção", "CST/cClassTrib de exceção",
                 "Alertas", "Chave", "Arquivo"], linhas,
           [20, 40, 9, 12, 7, 12, 44, 44, 13, 16, 16, 12, 14, 14, 8, 14, 12, 16, 10, 24, 50, 46, 40], {6: DATA, 10: MOEDA, 11: MOEDA, 13: MOEDA, 14: MOEDA, 15: INT}, nome="Documentos")
    ws4.freeze_panes = "E2"
    for row in ws4.iter_rows(min_row=2, min_col=12, max_col=12):
        for cel in row:
            cel.fill = VERDE if cel.value == "Sim" else CINZA
    for row in ws4.iter_rows(min_row=2, min_col=19, max_col=19):
        for cel in row:
            if cel.value == "Sim":
                cel.fill = AMARELO

    # ---------------- Itens
    ws5 = wb.create_sheet("Itens")
    linhas = []
    for d in docs:
        emp_doc, emp_nome = (d.part_doc, d.part_nome) if agrup_part else (d.emit_doc, d.emit_nome)
        for it in d.itens:
            linhas.append([formatar_doc(emp_doc), emp_nome, d.tipo, d.numero, _data(d.emissao), it.n_item, it.descricao, it.cfop, it.cst, it.cclasstrib,
                           "Sim" if it.excecao else ("Não" if it.tem_grupo else "sem grupo"), float(it.vbc), float(it.pcbs) / 100.0, float(it.vcbs), float(it.vibs)])
    tabela(ws5, ["CNPJ/CPF (empresa)", "Empresa", "Tipo", "Número", "Emissão", "Item", "Descrição", "CFOP", "CST", "cClassTrib", "Exceção",
                 "Base (R$)", "Alíquota CBS", "CBS (R$)", "IBS (R$)"], linhas,
           [20, 38, 9, 12, 12, 7, 50, 9, 8, 12, 11, 15, 12, 14, 14], {5: DATA, 12: MOEDA, 13: '0.00%', 14: MOEDA, 15: MOEDA}, nome="Itens")
    ws5.freeze_panes = "E2"

    # ---------------- CST x cClassTrib x CFOP
    ws6 = wb.create_sheet("CST x cClassTrib x CFOP")
    cont: Dict[Tuple[str, str, str], Dict[str, Any]] = {}
    for d in docs:
        vistos: Set[Tuple[str, str, str]] = set()
        for it in d.itens:
            k = (it.cst or "sem grupo", it.cclasstrib or "-", it.cfop or "(sem CFOP)") if it.tem_grupo else ("sem grupo", "-", it.cfop or "(sem CFOP)")
            a = cont.setdefault(k, {"docs": 0, "itens": 0, "base": 0.0, "cbs": 0.0, "ibs": 0.0, "excecao": it.excecao})
            a["itens"] += 1
            a["base"] += float(it.vbc)
            a["cbs"] += float(it.vcbs)
            a["ibs"] += float(it.vibs)
            if k not in vistos:
                vistos.add(k)
                a["docs"] += 1
    linhas = [[k[0], k[1], k[2], "EXCEÇÃO" if v["excecao"] else ("sem grupo" if k[0] == "sem grupo" else "padrão"), v["docs"], v["itens"], v["base"], v["cbs"], v["ibs"]]
              for k, v in sorted(cont.items(), key=lambda kv: -kv[1]["itens"])]
    tabela(ws6, ["CST", "cClassTrib", "CFOP", "Situação", "Documentos", "Itens", "Base (R$)", "CBS (R$)", "IBS (R$)"], linhas,
           [10, 14, 12, 12, 13, 10, 16, 14, 14], {5: INT, 6: INT, 7: MOEDA, 8: MOEDA, 9: MOEDA}, nome="Combinacoes")
    ws6.freeze_panes = "A2"

    # ---------------- Erros de leitura
    if resultado["erros"]:
        ws7 = wb.create_sheet("Erros de leitura")
        tabela(ws7, ["Arquivo", "Motivo"], [[a, m] for a, m in resultado["erros"]], [70, 80], nome="Erros")
        ws7.freeze_panes = "A2"

    wb.properties.title = "Leitor de XML (CBS)"
    wb.properties.creator = "Contai"
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
