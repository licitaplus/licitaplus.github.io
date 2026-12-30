"""Trava do site: confere tudo de novo e sai com erro se achar algo errado. Uso: python3 verificar_site.py [PASTA] [--sem-internet]

1. Abertas (editais.json): prazo no futuro, cidade atendida, sem órgão proibido, sem repetição. Cada edital é conferido
   outra vez na ficha oficial do PNCP: mesmo prazo, ainda aberto e de órgão municipal.
   Encerradas há pouco (editais.json): prazo vencido ou situação suspensa, revogada ou anulada, também conferidas na ficha.
2. Encerradas (index.html): todas com a etiqueta "Encerrada" e com data que já passou.
3. Páginas: nenhum link interno para arquivo que não existe.
4. Licitações por cidade (licitacoes-da-regiao.html): os mesmos editais e a mesma data de consulta do editais.json.
"""
import html, json, re, sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path

from atualizar_editais import AREAS, BR, CIDADES, DIAS_ENCERRADO, LINK, MODALIDADES, OUTROS, SITUACOES, VETO, ficha, sem_acento

def conferir_abertas(dados, agora, internet=True):
    erros, avisos, vistos = [], [], set()
    consulta = datetime.fromisoformat(dados["consultado"])
    if consulta < agora - timedelta(days=4):
        erros.append("a consulta ao PNCP tem mais de 4 dias")
    for e in dados["editais"]:
        nome, ate = f"{e['titulo']} ({e['cidade']})", datetime.fromisoformat(e["ate"])
        if ate <= consulta:  # o que vence depois da consulta some sozinho da página
            erros.append(f"{nome}: prazo vencido na lista de abertas, {ate:%d/%m/%Y}")
        if ate > agora + timedelta(days=366):
            erros.append(f"{nome}: prazo a mais de um ano, {ate:%d/%m/%Y}")
        if e["cidade"] not in CIDADES.values() or e["modalidade"] not in MODALIDADES.values():
            erros.append(f"{nome}: cidade ou modalidade fora da lista")
        if VETO.search(sem_acento(e["titulo"])):
            erros.append(f"{nome}: assunto proibido")
        if not LINK.fullmatch(e["link"]):
            erros.append(f"{nome}: link fora do PNCP")
        if e["link"] in vistos:
            erros.append(f"{nome}: repetido")
        vistos.add(e["link"])
    if internet:
        lista = [e for e in dados["editais"] if LINK.fullmatch(e["link"]) and datetime.fromisoformat(e["ate"]) > agora]
        with ThreadPoolExecutor(4) as grupo:
            fichas = list(grupo.map(lambda e: ficha(e["link"]), lista))
        for e, f in zip(lista, fichas):
            nome = f"{e['titulo']} ({e['cidade']})"
            if f is None:
                avisos.append(f"{nome}: o PNCP não respondeu, falta conferir na ficha")
                continue
            oficial = datetime.fromisoformat(f["dataEncerramentoProposta"]).replace(tzinfo=BR)
            if oficial != datetime.fromisoformat(e["ate"]):
                erros.append(f"{nome}: prazo diferente da ficha oficial, {oficial:%d/%m/%Y %Hh%M}")
            if f["situacaoCompraId"] != 1:
                erros.append(f"{nome}: situação no PNCP é {f['situacaoCompraNome']}")
            if f["orgaoEntidade"]["esferaId"] != "M":
                erros.append(f"{nome}: não é órgão municipal")
            if VETO.search(sem_acento(" ".join([f["objetoCompra"], f["orgaoEntidade"]["razaoSocial"], f["unidadeOrgao"]["nomeUnidade"],
                                                f.get("informacaoComplementar") or ""]))):
                erros.append(f"{nome}: órgão ou assunto proibido")
    return erros, avisos


def conferir_recentes(dados, agora, internet=True):
    erros, avisos, abertas = [], [], {e["link"] for e in dados["editais"]}
    lista, consulta = dados.get("encerrados", []), datetime.fromisoformat(dados["consultado"])
    for e in lista:
        nome, ate, fim = f"{e['titulo']} ({e['cidade']})", datetime.fromisoformat(e["ate"]), datetime.fromisoformat(e["fim"])
        if e["situacao"] not in {"Encerrada", *SITUACOES.values()}:
            erros.append(f"{nome}: situação desconhecida, {e['situacao']}")
        if e["situacao"] == "Encerrada" and ate > agora:
            erros.append(f"{nome}: marcada como encerrada, mas o prazo vai até {ate:%d/%m/%Y}")
        if fim > agora or fim < consulta - timedelta(days=DIAS_ENCERRADO):
            erros.append(f"{nome}: fora dos {DIAS_ENCERRADO} dias das encerradas há pouco")
        if e["link"] in abertas:
            erros.append(f"{nome}: aparece como aberta e como encerrada")
        if e["cidade"] not in CIDADES.values() or not LINK.fullmatch(e["link"]) or VETO.search(sem_acento(e["titulo"])):
            erros.append(f"{nome}: cidade, link ou assunto fora da regra")
    for e in lista + dados["editais"]:
        if e.get("area") not in {OUTROS, *(a for a, _ in AREAS)}:
            erros.append(f"{e['titulo']}: ramo desconhecido, {e.get('area')}")
    if internet:
        lista = [e for e in lista if LINK.fullmatch(e["link"])]
        with ThreadPoolExecutor(4) as grupo:
            fichas = list(grupo.map(lambda e: ficha(e["link"]), lista))
        for e, f in zip(lista, fichas):
            nome = f"{e['titulo']} ({e['cidade']})"
            if f is None:
                avisos.append(f"{nome}: o PNCP não respondeu, falta conferir na ficha")
            elif SITUACOES.get(f["situacaoCompraId"], "Encerrada") != e["situacao"]:
                erros.append(f"{nome}: situação no PNCP é {f['situacaoCompraNome']}")
            elif f["situacaoCompraId"] == 1 and datetime.fromisoformat(f["dataEncerramentoProposta"]).replace(tzinfo=BR) > agora:
                erros.append(f"{nome}: marcada como encerrada, mas está aberta no PNCP")
    return erros, avisos


def conferir_encerradas(html, agora):
    erros = []
    bloco = re.search(r'(?s)<section[^>]*id="compras".*?</section>', html)
    itens = re.findall(r'(?s)<article class="buy".*?</article>', html)
    if not bloco or not itens:
        return ["não achei o bloco das licitações encerradas"]
    if "já passaram" not in bloco[0] or "Nenhuma destas licitações está aberta" not in bloco[0]:
        erros.append("o bloco das encerradas não avisa que elas já passaram")
    for i in itens:
        nome = re.search(r"<h3>(.*?)</h3>", i)[1]
        if i not in bloco[0]:
            erros.append(f"{nome}: encerrada fora do bloco das encerradas")
        if '<span class="fim">Encerrada</span>' not in i:
            erros.append(f"{nome}: sem a etiqueta Encerrada")
        data = re.search(r"(?:Disputa realizada|Prazo encerrado) em (\d\d/\d\d/\d{4})", i)
        if not data:
            erros.append(f"{nome}: sem a data em que encerrou")
        elif datetime.strptime(data[1], "%d/%m/%Y").date() >= agora.date():
            erros.append(f"{nome}: marcada como encerrada, mas a data {data[1]} não passou")
        if VETO.search(sem_acento(i)):
            erros.append(f"{nome}: assunto proibido")
    return erros


def conferir_links(pasta):
    return [f"{p.name}: link quebrado, {alvo}" for p in sorted(pasta.glob("*.html"))
            for alvo in sorted(set(re.findall(r'(?:href|src)="([^"#:]+?)(?:#[^"]*)?"', p.read_text("utf-8"))))
            if not (pasta / alvo).exists()]


def conferir_regiao(pasta, dados):
    s = (pasta / "licitacoes-da-regiao.html").read_text("utf-8")
    na_pagina = sorted(re.findall(r'<li data-ate="([^"]+)">.*?href="([^"]+)"', s))
    if na_pagina != sorted((e["ate"], html.escape(e["link"])) for e in dados["editais"]):
        return ["licitacoes-da-regiao.html diferente do editais.json: rode pagina_regiao.py"]
    return []


def main():
    resto = [a for a in sys.argv[1:] if a != "--sem-internet"]
    pasta, agora = Path(resto[0] if resto else "."), datetime.now(BR)
    dados = json.loads((pasta / "editais.json").read_text("utf-8"))
    erros, avisos = conferir_abertas(dados, agora, "--sem-internet" not in sys.argv)
    mais_erros, mais_avisos = conferir_recentes(dados, agora, "--sem-internet" not in sys.argv)
    erros, avisos = erros + mais_erros, avisos + mais_avisos
    erros += conferir_encerradas((pasta / "index.html").read_text("utf-8"), agora) + conferir_links(pasta) + conferir_regiao(pasta, dados)
    for a in avisos:
        print("AVISO:", a)
    for e in erros:
        print("ERRO:", e)
    if erros:
        sys.exit(f"{len(erros)} erro(s). Nada deve ser publicado.")
    print(f"Tudo certo: {len(dados['editais'])} editais na lista, {len(avisos)} sem resposta do PNCP.")


if __name__ == "__main__":
    main()
