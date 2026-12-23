"""Atualiza editais.json com as licitações abertas das prefeituras da região (fonte: API pública do PNCP).

Regras:
- só órgãos municipais das seis cidades atendidas;
- nada de segurança pública, defesa civil ou atividades relacionadas;
- só pregão eletrônico e concorrência eletrônica, com situação "Divulgada" e prazo em aberto;
- se uma cidade não responder, mantém os editais dela que ainda estão no prazo;
- se nenhuma responder, sai com erro e não muda nada.
"""
import json, re, sys, time, unicodedata, urllib.request, urllib.error
from datetime import datetime, timedelta, timezone
from pathlib import Path

BR = timezone(timedelta(hours=-3))
CIDADES = {"3300159": "Aperibé", "3304706": "Santo Antônio de Pádua", "3303005": "Miracema",
           "3302106": "Itaocara", "3300902": "Cambuci", "3305133": "São José de Ubá"}
MODALIDADES = {4: "Concorrência eletrônica", 6: "Pregão eletrônico"}
VETO = re.compile(r"seguranca publica|defesa civil|ordem publica|guarda (civil|municipal)|policia|bombeiro|"
                  r"penitenciari|presidio|armamento|municao|municoes|videomonitoramento|seguranca viaria|transito|vigilancia (armada|patrimonial)")
API = "https://pncp.gov.br/api/consulta/v1/contratacoes/proposta"
ARQ = Path(sys.argv[1] if len(sys.argv) > 1 else "editais.json")


def sem_acento(t):
    return "".join(c for c in unicodedata.normalize("NFD", t.lower()) if unicodedata.category(c) != "Mn")


def baixar(ibge, agora):
    itens, pagina = [], 1
    while True:
        url = (f"{API}?dataFinal={agora + timedelta(days=365):%Y%m%d}&uf=RJ&codigoMunicipioIbge={ibge}"
               f"&pagina={pagina}&tamanhoPagina=50")
        for tentativa in range(4):
            try:
                pedido = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0", "Accept": "application/json"})
                with urllib.request.urlopen(pedido, timeout=60) as r:
                    if r.status == 204:
                        return itens
                    d = json.load(r)
                break
            except (OSError, ValueError):
                if tentativa == 3:
                    raise
                time.sleep(5 * (tentativa + 1))
        itens += d["data"]
        if pagina >= d["totalPaginas"]:
            return itens
        pagina += 1


def titulo(t):
    """Tira do objeto o palavreado de edital e deixa só o que está sendo comprado."""
    inteiro = re.sub(r"\s+", " ", re.sub(r"^\s*\[[^\]]*\]\s*-?\s*", "", t)).strip(' “”"\'.')
    ops = [r"aquisi[çc]\w*(?: ?\([^)]*\))?(?: parceladas?(?: ?\(s\))?)?(?: de forma parceladas?(?: ?\(s\))?)? d[eo]s? (.+)",
           r"((?:loca[çc][ãa]o|servi[çc]os?(?: ?\(s\))? (?!especializad|visando|referente|concernente)|fornecimento|obras?|reforma|constru[çc][ãa]o)\b.*)"]
    t = next((m[1] for o in ops if (m := re.search(o, inteiro, re.I))), inteiro)
    t = re.sub(r"^servi[çc]os?(?: ?\(s\))? de (?=loca[çc][ãa]o)", "", t, flags=re.I)
    t = re.split(r",? (?:para (?:serem|ser|atender|suprir|adequar|uso |o atendimento|as? |os? )|destinad[oa]s?|visando|a fim de|com o objetivo|objetivando|atrav[ée]s d|com recursos|"
                 r"conforme|em conformidade|com o fornecimento|pelo per[íi]odo)", t, maxsplit=1, flags=re.I)[0].strip(" ,.;-")
    if len(t) < 6:
        t = inteiro
    if sum(c.isupper() for c in t) > len(t) / 4:
        t = t.lower()
        for nome in [*CIDADES.values(), "UTI", "LED", "EPI", "GLP", "SUS", "Policlínica"]:
            t = re.sub(rf"\b{nome}\b", nome, t, flags=re.I)
    t = t[:1].upper() + t[1:]
    return t if len(t) <= 130 else t[:127].rsplit(" ", 1)[0] + "…"


def servir(x, cidade, agora):
    if x["orgaoEntidade"].get("esferaId") != "M" or x["modalidadeId"] not in MODALIDADES or x["situacaoCompraId"] != 1:
        return None
    if VETO.search(sem_acento(" ".join([x["objetoCompra"], x["orgaoEntidade"]["razaoSocial"], x["unidadeOrgao"]["nomeUnidade"],
                                        x.get("informacaoComplementar") or ""]))):
        return None
    if re.match(r"\W*(\[.*?\]\W*)?ades[ãa]o", x["objetoCompra"], re.I):  # adesão a ata não tem disputa
        return None
    ate = datetime.fromisoformat(x["dataEncerramentoProposta"]).replace(tzinfo=BR)
    if ate <= agora:
        return None
    return {"cidade": cidade, "titulo": titulo(x["objetoCompra"]), "modalidade": MODALIDADES[x["modalidadeId"]], "numero": x["numeroCompra"],
            "saude": "saude" in sem_acento(x["orgaoEntidade"]["razaoSocial"]), "ate": ate.isoformat(),
            "valor": x["valorTotalEstimado"] or None,
            "link": f"https://pncp.gov.br/app/editais/{x['orgaoEntidade']['cnpj']}/{x['anoCompra']}/{x['sequencialCompra']}"}


def main():
    agora = datetime.now(BR)
    antes = json.loads(ARQ.read_text("utf-8"))["editais"] if ARQ.exists() else []
    novos, falhas = [], []
    for ibge, cidade in CIDADES.items():
        try:
            novos += [e for x in baixar(ibge, agora) if (e := servir(x, cidade, agora))]
        except (OSError, ValueError, KeyError) as erro:
            print(f"{cidade}: sem resposta ({erro})")
            falhas.append(cidade)
            novos += [e for e in antes if e["cidade"] == cidade and datetime.fromisoformat(e["ate"]) > agora]
    if len(falhas) == len(CIDADES):
        sys.exit("Nenhuma cidade respondeu. Nada foi mudado.")
    novos.sort(key=lambda e: (e["ate"], e["cidade"]))
    ARQ.write_text(json.dumps({"consultado": agora.isoformat(timespec="minutes"), "semResposta": falhas, "editais": novos},
                              ensure_ascii=False, indent=1) + "\n", "utf-8")
    print(f"{len(novos)} editais; sem resposta: {falhas or 'nenhuma'}")


if __name__ == "__main__":
    main()
