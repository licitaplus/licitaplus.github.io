"""Atualiza editais.json com as licitações abertas das prefeituras da região (fonte: API pública do PNCP).

Regras:
- só órgãos municipais das seis cidades atendidas;
- nada de segurança pública, defesa civil ou atividades relacionadas;
- só pregão eletrônico e concorrência eletrônica, com situação "Divulgada" e prazo em aberto;
- se uma cidade não responder, mantém os editais dela que ainda estão no prazo;
- se nenhuma responder, sai com erro e não muda nada;
- edital aberto nunca some calado: fica em "editais" até o prazo acabar. Quando o prazo acaba, ou quando o órgão
  suspende, revoga ou anula, passa para "encerrados", com o motivo, e fica lá por 15 dias.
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
LINK = re.compile(r"https://pncp\.gov\.br/app/editais/(\d{14})/(\d{4})/(\d+)")
API = "https://pncp.gov.br/api/consulta/v1/contratacoes/proposta"
DIAS_ENCERRADO = 15
SITUACOES = {2: "Revogada", 3: "Anulada", 4: "Suspensa"}  # situacaoCompraId do PNCP; 1 é "Divulgada"
OUTROS = "Outros ramos"
# A primeira regra que servir decide. Os nomes são os mesmos dos ramos da parte "já passaram" do site
AREAS = [
    (OUTROS, r"\bracao\b"),
    ("Serviços e locações", r"^locacao|^servicos? funerari|seguranca do trabalho|residuos|transbordo|transporte escolar|leiloeir|buffet|sonoriza"),
    ("Construção e elétrica", r"\bobras?\b|construcao|reforma|ampliacao|engenharia|paviment|calcamento|drenagem|material eletrico|materiais eletricos|"
                              r"iluminacao|luminaria|concreto|\baco\b|\bcimento\b|tintas?\b|cobertura tensionada|hidraulic|ferragens"),
    ("Alimentação", r"cestas? basicas?|aliment|refeic|merenda|carnes?\b|\bpao\b|paes\b|panificad|\bcafe\b|leite|hortifruti|bebidas|lanches|agua mineral"),
    ("Medicamentos e farmácia", r"medicament|farmaceutic|\bremedios?\b|\binsulinas?\b|farmacia basica|drogaria|produtos? de farmacia"),
    ("Saúde", r"medic[ao]|hospitalar|odontolog|laborator|fraldas?|farmac|ambulancia|curativo|protese|\bexames?\b|fisioterap"),
    ("Veículos e pneus", r"veiculos?|pneus?|\bvans?\b|onibus|caminh|combustive|gasolina|diesel|lubrificante|automotiv|retroescavadeira|\btrator"),
    ("Papelaria e informática", r"expediente|papelaria|grafic|informatica|computador|notebook|tablets?|impressora|toner|didatic|escolar|software"),
    ("Limpeza, gás e casa", r"limpeza|higiene|\bgas\b|\bglp\b|\bcama\b|\bcopa\b|cozinha|descartave|uniforme|\bepis?\b|protecao individual|colch|cobertor"),
    ("Equipamentos e eletrônicos", r"eletroeletron|eletronic|eletrodomest|ar condicionado|ar-condicionado|climatiza|mobiliari|moveis|bens permanentes|equipamentos"),
    ("Serviços e locações", r"locacao|servicos?\b|manutencao|\bshows?\b|eventos?\b"),
]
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
                 r"conforme|em conformidade|com o fornecimento|incluindo|pelo per[íi]odo)", t, maxsplit=1, flags=re.I)[0].strip(" ,.;-")
    if len(t) < 6:
        t = inteiro
    if sum(c.isupper() for c in t) > len(t) / 4:
        t = t.lower()
        for nome in [*CIDADES.values(), "UTI", "LED", "EPI", "GLP", "SUS", "Policlínica"]:
            t = re.sub(rf"\b{nome}\b", nome, t, flags=re.I)
    t = t[:1].upper() + t[1:]
    return t if len(t) <= 130 else t[:127].rsplit(" ", 1)[0] + "…"


def area(t, objeto=""):
    """Ramo do edital, pelo título; se o título não disser, pelo texto completo do objeto."""
    for texto in (t, objeto):
        for nome, regra in AREAS:
            if re.search(regra, sem_acento(texto)):
                return nome
    return OUTROS


def ficha(link):
    """Ficha oficial do edital no PNCP, ou None se o portal não responder."""
    cnpj, ano, seq = LINK.fullmatch(link).groups()
    pedido = urllib.request.Request(f"https://pncp.gov.br/api/consulta/v1/orgaos/{cnpj}/compras/{ano}/{seq}",
                                    headers={"User-Agent": "Mozilla/5.0", "Accept": "application/json"})
    for tentativa in range(4):
        try:
            with urllib.request.urlopen(pedido, timeout=60) as r:
                return json.load(r)
        except (OSError, ValueError):
            time.sleep(4 * (tentativa + 1))
    return None


def quem_saiu(antes, novos, agora, buscar=ficha):
    """Confere na ficha oficial cada edital que estava aberto e não voltou na consulta. Devolve (ainda abertos, encerrados)."""
    links, ficam, saem = {e["link"] for e in novos}, [], []
    for e in antes:
        if e["link"] in links:
            continue
        f = buscar(e["link"])
        if f is None:  # sem resposta: vale o que já se sabia
            ate = datetime.fromisoformat(e["ate"])
            if ate > agora:
                ficam.append(e)
            else:
                saem.append({**e, "situacao": "Encerrada", "fim": e["ate"]})
            continue
        ate = datetime.fromisoformat(f["dataEncerramentoProposta"]).replace(tzinfo=BR).isoformat()
        e = {**e, "ate": ate, "area": e.get("area") or area(e["titulo"], f["objetoCompra"])}
        if f["situacaoCompraId"] in SITUACOES:
            saem.append({**e, "situacao": SITUACOES[f["situacaoCompraId"]], "fim": agora.isoformat(timespec="minutes")})
        elif datetime.fromisoformat(ate) <= agora:
            saem.append({**e, "situacao": "Encerrada", "fim": ate})
        elif aberto := servir(f, e["cidade"], agora):
            ficam.append(aberto)
    return ficam, saem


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
    nome = titulo(x["objetoCompra"])
    return {"cidade": cidade, "titulo": nome, "area": area(nome, x["objetoCompra"]), "publicado": x["dataPublicacaoPncp"][:10],
            "modalidade": MODALIDADES[x["modalidadeId"]], "numero": x["numeroCompra"],
            "saude": "saude" in sem_acento(x["orgaoEntidade"]["razaoSocial"]), "ate": ate.isoformat(),
            "valor": x["valorTotalEstimado"] or None,
            "link": f"https://pncp.gov.br/app/editais/{x['orgaoEntidade']['cnpj']}/{x['anoCompra']}/{x['sequencialCompra']}"}


def main():
    agora = datetime.now(BR)
    arquivo = json.loads(ARQ.read_text("utf-8")) if ARQ.exists() else {}
    antes = arquivo.get("editais", [])
    novos, falhas = [], []
    for ibge, cidade in CIDADES.items():
        try:
            novos += [e for x in baixar(ibge, agora) if (e := servir(x, cidade, agora))]
        except (OSError, ValueError, KeyError) as erro:
            print(f"{cidade}: sem resposta ({erro})")
            falhas.append(cidade)
    if len(falhas) == len(CIDADES):
        sys.exit("Nenhuma cidade respondeu. Nada foi mudado.")
    ficam, saem = quem_saiu(antes, novos, agora)
    novos += ficam
    links = {e["link"] for e in novos + saem}
    encerrados = saem + [e for e in arquivo.get("encerrados", []) if e["link"] not in links]
    encerrados = [e for e in encerrados if datetime.fromisoformat(e["fim"]) > agora - timedelta(days=DIAS_ENCERRADO)]
    encerrados.sort(key=lambda e: e["fim"], reverse=True)
    novos.sort(key=lambda e: (e["ate"], e["cidade"]))
    ARQ.write_text(json.dumps({"consultado": agora.isoformat(timespec="minutes"), "semResposta": falhas, "editais": novos, "encerrados": encerrados},
                              ensure_ascii=False, indent=1) + "\n", "utf-8")
    print(f"{len(novos)} editais, {len(encerrados)} encerrados há pouco; sem resposta: {falhas or 'nenhuma'}")


if __name__ == "__main__":
    main()
