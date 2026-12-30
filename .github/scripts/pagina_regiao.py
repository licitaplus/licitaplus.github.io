"""Reescreve a parte variável de licitacoes-da-regiao.html (editais por cidade) e a data dela no sitemap.
Uso: python3 pagina_regiao.py [PASTA]. Roda todo dia, depois de atualizar_editais.py."""
import html, json, re, sys
from datetime import datetime
from pathlib import Path

CIDADES = ["Aperibé", "Santo Antônio de Pádua", "Itaocara", "Miracema", "Cambuci", "São José de Ubá"]
PAGINA = "licitacoes-da-regiao.html"
INICIO, FIM = "<!--LISTA-->", "<!--/LISTA-->"
esc = html.escape
reais = lambda v: "R$&nbsp;" + f"{v:,.2f}".translate(str.maketrans(",.", ".,"))
hora = lambda d: f"{d.hour}h{d.minute:02d}" if d.minute else f"{d.hour}h"

def aberto(e):
    d = datetime.fromisoformat(e["ate"])
    valor = f"Valor estimado: {reais(e['valor'])}." if e.get("valor") else "Valor estimado não informado."
    return (f'<li data-ate="{esc(e["ate"])}"><h4>{esc(e["titulo"])}</h4><p><b>Propostas até {d:%d/%m/%Y}, às {hora(d)}.</b> '
            f'{esc(e["modalidade"])} {esc(e["numero"])}{", Saúde" if e.get("saude") else ""}. {valor} '
            f'<a href="{esc(e["link"])}" target="_blank" rel="noopener" aria-label="Ver edital: {esc(e["titulo"])}">Ver edital</a></p></li>')

def ja_comprado(inicial):
    """Compras de 2026 já encerradas, lidas da página inicial"""
    achados = re.findall(r'<article class="buy"[^>]*>.*?<h3>(.*?)</h3></div><span class="v">(.*?)<small>valor final</small></span>'
                         r'<p>([^.]+)\. (?:Prazo encerrado|Disputa realizada) em (\d\d/\d\d/\d{4})', inicial, re.S)
    return {c: [(t, v, q) for t, v, cid, q in achados if cid == c] for c in CIDADES}

def lista(dados, inicial):
    antes, partes = ja_comprado(inicial), []
    for i, c in enumerate(CIDADES):
        meus = sorted((e for e in dados["editais"] if e["cidade"] == c), key=lambda e: e["ate"])
        p = [f'<section class="cid" id="c{i}"><h2>Licitações em {c}</h2>']
        p += [f'<h3 class="ab">{len(meus)} {"edital aberto" if len(meus) == 1 else "editais abertos"}</h3><ul class="lst">', *map(aberto, meus), "</ul>"] if meus else \
             ['<p class="nada">Nenhum edital aberto desta cidade na nossa lista agora.</p>']
        if antes[c]:
            p.append('<h3>O que já foi licitado em 2026 <span class="fim">Encerradas</span></h3><ul class="foi">'
                     + "".join(f"<li>{t}: {v}, em {q}</li>" for t, v, q in antes[c]) + "</ul>")
        partes.append("\n".join(p) + "</section>")
    quando = datetime.fromisoformat(dados["consultado"])
    return (f'<p class="nota">Lista renovada todos os dias. Última consulta ao Portal Nacional de Contratações Públicas (PNCP): '
            f'{quando:%d/%m/%Y}, às {hora(quando)}. Antes de disputar, confira o edital e os avisos do órgão. Nas encerradas, o valor é o final; no registro de preços, o órgão compra aos poucos e pode não chegar ao total.</p>\n' + "\n".join(partes))

def main():
    pasta = Path(sys.argv[1] if len(sys.argv) > 1 else ".")
    dados = json.loads((pasta / "editais.json").read_text("utf-8"))
    arq, mapa = pasta / PAGINA, pasta / "sitemap.xml"
    s = arq.read_text("utf-8")
    a, b = s.index(INICIO) + len(INICIO), s.index(FIM)
    arq.write_text(s[:a] + "\n" + lista(dados, (pasta / "index.html").read_text("utf-8")) + "\n" + s[b:], "utf-8")
    dia = dados["consultado"][:10]
    mapa.write_text(re.sub(rf"({re.escape(PAGINA)}</loc><lastmod>)[\d-]+", rf"\g<1>{dia}", mapa.read_text("utf-8")), "utf-8")

if __name__ == "__main__":
    main()
