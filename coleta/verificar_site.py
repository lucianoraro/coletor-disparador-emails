#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Verificador de site — diagnostico tecnico automatico de presenca digital.

O que faz: recebe o nome fantasia (e a razão social) de uma empresa, gera de dois a três
candidatos de domínio e devolve o diagnóstico em lista de defeitos, com a evidência de cada um.

Por que lista e não rótulo único: rótulo único mente. A mesma empresa pode estar registrada,
sem resposta e sem SSL ao mesmo tempo, e a oferta muda conforme o defeito citado no e-mail.

Uso:
    python3 verificar_site.py --dominio exemplo.com.br
    python3 verificar_site.py --nome "Móveis Silva" --razao "Silva Móveis Ltda"
    python3 verificar_site.py --csv leads.csv --saida diagnosticos.csv

Sem dependência além de requests. Nada é enviado: o script só consulta DNS, RDAP e HTTP.
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import socket
import ssl
import sys
import threading
import time
import unicodedata
from datetime import datetime, timezone
from urllib.parse import urlparse

import requests

UA_DESKTOP = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/126.0 Safari/537.36")
TIMEOUT_HTTP = 10
TIMEOUT_DNS = 5

# Sufixos societários e palavras que não viram domínio
SUFIXOS = {
    "ltda", "me", "mei", "eireli", "epp", "sa", "s", "a", "s/a", "cia", "comercio",
    "comercial", "industria", "ind", "servicos", "servico", "e", "de", "da", "do",
    "das", "dos", "em", "&",
}

MARCADORES_CONSTRUCAO = (
    "em construcao", "em construção", "under construction", "site em breve",
    "em breve", "coming soon", "breve estaremos", "estamos trabalhando",
    "site em manutencao", "site em manutenção", "pagina em construcao",
)

MARCADORES_ESTACIONAMENTO = (
    "dominio a venda", "domínio à venda", "this domain is for sale", "domain for sale",
    "dominio expirado", "domínio expirado", "comprar este dominio", "buy this domain",
    "parkingcrew", "sedoparking", "bodis.com", "acesso restrito a clientes",
    "suspended account", "conta suspensa", "hospedagem suspensa",
)

HOSPEDAGEM_GRATUITA = {
    "blogspot": "blogspot", "wixsite": "wix", "wordpress.com": "wordpress.com",
    "negocio.site": "google meu negocio", "webnode": "webnode", "000webhost": "000webhost",
    "infinityfree": "infinityfree", "github.io": "github pages", "netlify.app": "netlify",
    "vercel.app": "vercel", "herokuapp": "heroku", "business.site": "google meu negocio",
}

GERADOR_VELHO = ("wordpress", "joomla", "drupal", "magento", "woocommerce")


def sem_acento(txt: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", txt)
                   if unicodedata.category(c) != "Mn")


def slug(txt: str) -> str:
    txt = sem_acento(txt or "").lower()
    txt = re.sub(r"[^a-z0-9]+", " ", txt)
    return " ".join(txt.split())


def tokens_uteis(nome: str) -> list[str]:
    toks = [t for t in slug(nome).split() if t and t not in SUFIXOS]
    # descarta tokens de 1 letra e números longos (CNPJ, telefone)
    return [t for t in toks if len(t) > 1 and not t.isdigit()]


def candidatos_dominio(nome_fantasia: str, razao_social: str = "") -> list[str]:
    """Dois ou três candidatos, do mais provável ao menos provável."""
    base = nome_fantasia if nome_fantasia and nome_fantasia.strip() else razao_social
    toks = tokens_uteis(base)
    if not toks:
        return []

    out: list[str] = []

    def add(parts: list[str]) -> None:
        s = "".join(parts)
        if 3 <= len(s) <= 40 and s not in out:
            out.append(s)

    add(toks)                                  # moveissilva
    if len(toks) >= 2:
        add(toks[:2])                          # moveis + silva
    if len(toks) >= 3:
        add([toks[0], toks[-1]])               # primeira + última
    if len(toks) == 1:
        add([toks[0], "site"])

    dominios: list[str] = []
    for c in out[:3]:
        dominios.append(f"{c}.com.br")
    for c in out[:2]:
        dominios.append(f"{c}.com")          # .com genérico: só vale se a página citar o nome
    return dominios


# ---------------------------------------------------------------------------
# Checagens
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# Freio de cortesia com o registro.br
# ---------------------------------------------------------------------------

class _Freio:
    """Intervalo mínimo entre consultas ao registro.br, compartilhado entre threads.

    O RDAP devolve 403 quando o consultante excede o limite. Em vez de insistir, o freio
    dobra o intervalo na recusa e o alivia devagar quando a resposta volta a ser boa:
    o lote noturno se adapta ao servidor em vez de gravar "não sei" como se fosse fato.
    """

    MIN, MAX = 0.5, 10.0

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._intervalo = 1.0
        self._proximo = 0.0
        self.recusas = 0

    @property
    def intervalo(self) -> float:
        with self._lock:
            return self._intervalo

    def esperar(self) -> None:
        with self._lock:
            agora = time.monotonic()
            alvo = max(agora, self._proximo)
            self._proximo = alvo + self._intervalo
            espera = alvo - agora
        if espera > 0:
            time.sleep(espera)

    def recusou(self) -> None:
        with self._lock:
            self.recusas += 1
            self._intervalo = min(max(self._intervalo * 2, 1.0), self.MAX)

    def aliviou(self) -> None:
        with self._lock:
            if self._intervalo > self.MIN:
                self._intervalo = max(self._intervalo * 0.9, self.MIN)


FREIO_REGISTRO = _Freio()


def whois_registrado(dominio: str) -> bool | None:
    """WHOIS do registro.br na porta 43. Alternativa ao RDAP, que bloqueia por excesso de consultas."""
    try:
        FREIO_REGISTRO.esperar()
        with socket.create_connection(("whois.registro.br", 43), timeout=10) as s:
            s.sendall((dominio + "\r\n").encode())
            partes = []
            while True:
                bloco = s.recv(4096)
                if not bloco:
                    break
                partes.append(bloco)
        txt = b"".join(partes).decode("latin-1", errors="replace").lower()
        if not txt.strip():
            return None
        if "% no match" in txt or "não encontrado" in txt or "nao encontrado" in txt:
            return False
        if "domain:" in txt or "domain name:" in txt or "status:" in txt:
            return True
        return None
    except Exception:
        return None


def registro_via_ns(dominio: str) -> bool | None:
    """O domínio está registrado? Resolve pelo NS no DNS público, sem tocar no registro.br.

    Todo domínio .com.br registrado tem NS. Se o DNS público responde NXDOMAIN, o domínio
    está livre. É a fonte primária porque o RDAP e o WHOIS do registro.br bloqueiam IPs de
    servidor — e quando eles calam, a resposta não pode virar "registrado" nem "livre".
    """
    for url, cabecalho, params in (
        ("https://dns.google/resolve",
         {"User-Agent": UA_DESKTOP},
         {"name": dominio, "type": "NS"}),
        # segundo resolvedor: o Google devolve SERVFAIL para uma minoria e, sem esta
        # segunda opinião, esses casos caem no registro.br, que responde 403 e trava o lote
        ("https://cloudflare-dns.com/dns-query",
         {"User-Agent": UA_DESKTOP, "accept": "application/dns-json"},
         {"name": dominio, "type": "NS"}),
    ):
        try:
            r = requests.get(url, params=params, timeout=TIMEOUT_HTTP, headers=cabecalho)
            if r.status_code != 200:
                continue
            j = r.json()
            status = j.get("Status")
            if status == 0:
                return bool(j.get("Answer"))
            if status == 3:          # NXDOMAIN: o domínio não existe
                return False
        except Exception:
            continue
    return None


def rdap_registrado(dominio: str) -> bool | None:
    """Registro do domínio, em camadas: DNS, NS público, RDAP e WHOIS como último recurso.

    O registro.br devolve 403 no RDAP e fecha o WHOIS sem resposta para IP de servidor.
    Nesse caso a resposta é "não sei", e "não sei" nunca pode virar "registrado sem DNS".
    """
    if resolve_dns(dominio):
        return True
    via_ns = registro_via_ns(dominio)
    if via_ns is not None:
        return via_ns
    FREIO_REGISTRO.esperar()
    try:
        r = requests.get(f"https://rdap.registro.br/domain/{dominio}",
                         timeout=TIMEOUT_HTTP, headers={"User-Agent": UA_DESKTOP})
    except Exception:
        return whois_registrado(dominio)      # falha de rede é outra coisa: aí vale perguntar ao WHOIS
    if r.status_code == 200:
        FREIO_REGISTRO.aliviou()
        return True
    if r.status_code == 404:
        FREIO_REGISTRO.aliviou()
        return False
    if r.status_code in (403, 429):
        # O WHOIS é o mesmo servidor e responde vazio quando bloqueia: insistir só gasta tempo.
        FREIO_REGISTRO.recusou()
        return None
    return whois_registrado(dominio)


def resolve_dns(dominio: str) -> list[str]:
    try:
        return sorted({ai[4][0] for ai in socket.getaddrinfo(dominio, 443, proto=socket.IPPROTO_TCP)})
    except Exception:
        return []


def certificado(dominio: str) -> dict:
    """Lê o certificado apresentado. Separa 'não existe' de 'inválido' e de 'vencido'."""
    info = {"ok": False, "dias_restantes": None, "emissor": None, "erro": None,
            "vencido": False, "nome_confere": None}
    try:
        ctx = ssl.create_default_context()
        with socket.create_connection((dominio, 443), timeout=TIMEOUT_DNS) as sock:
            with ctx.wrap_socket(sock, server_hostname=dominio) as ssock:
                der = ssock.getpeercert()
        if not der:
            info["erro"] = "sem certificado"
            return info
        expira = datetime.strptime(der["notAfter"], "%b %d %H:%M:%S %Y %Z").replace(tzinfo=timezone.utc)
        info["dias_restantes"] = (expira - datetime.now(timezone.utc)).days
        info["emissor"] = next((v for rdn in der.get("issuer", ()) for k, v in rdn if k == "organizationName"), None)
        info["ok"] = info["dias_restantes"] >= 0
        info["vencido"] = info["dias_restantes"] < 0
        info["nome_confere"] = True
        return info
    except ssl.SSLCertVerificationError as e:
        msg = str(e)
        info["erro"] = msg
        info["nome_confere"] = "Hostname mismatch" not in msg
        # tenta ler as datas mesmo com verificação falhando
        try:
            ctx = ssl._create_unverified_context()
            with socket.create_connection((dominio, 443), timeout=TIMEOUT_DNS) as sock:
                with ctx.wrap_socket(sock, server_hostname=dominio) as ssock:
                    der = ssock.getpeercert()
            if der:
                expira = datetime.strptime(der["notAfter"], "%b %d %H:%M:%S %Y %Z").replace(tzinfo=timezone.utc)
                info["dias_restantes"] = (expira - datetime.now(timezone.utc)).days
                info["vencido"] = info["dias_restantes"] < 0
                info["emissor"] = next((v for rdn in der.get("issuer", ()) for k, v in rdn if k == "organizationName"), None)
        except Exception:
            pass
        return info
    except Exception as e:
        info["erro"] = f"{type(e).__name__}: {e}"
        return info


def ler_html(dominio: str) -> dict:
    """Busca a home. Devolve status, HTML, título, cabeçalhos. Segue redirecionamento."""
    out = {"status": None, "html": "", "titulo": "", "final_url": None, "server": None,
           "erro": None, "tls_falhou": False}
    for esquema in ("https", "http"):
        url = f"{esquema}://{dominio}/"
        try:
            r = requests.get(url, timeout=TIMEOUT_HTTP, headers={"User-Agent": UA_DESKTOP},
                             allow_redirects=True, verify=(esquema == "https"))
            out.update(status=r.status_code, html=r.text[:200000], final_url=str(r.url),
                       server=r.headers.get("Server"))
            m = re.search(r"<title[^>]*>(.*?)</title>", r.text, re.S | re.I)
            out["titulo"] = re.sub(r"\s+", " ", m.group(1)).strip()[:200] if m else ""
            return out
        except requests.exceptions.SSLError as e:
            out["tls_falhou"] = True
            out["erro"] = f"SSL: {e}"[:300]
            continue
        except Exception as e:
            out["erro"] = f"{type(e).__name__}: {e}"[:300]
            continue
    return out


def detectar_gerador(html: str) -> str | None:
    baixo = html.lower()
    m = re.search(r'<meta[^>]+name=["\']generator["\'][^>]+content=["\']([^"\']+)', baixo)
    if m:
        return m.group(1)[:60]
    for marca, nome in (("wp-content", "wordpress"), ("wix.com", "wix"), ("blogspot", "blogspot"),
                        ("webnode", "webnode"), ("sites.google.com", "google sites"),
                        ("joomla", "joomla"), ("cdn.shopify", "shopify"), ("squarespace", "squarespace")):
        if marca in baixo:
            return nome
    return None


def host_gratuito(dominio: str, html: str, final_url: str | None) -> str | None:
    alvo = f"{dominio} {(final_url or '')}".lower()
    for marca, nome in HOSPEDAGEM_GRATUITA.items():
        if marca in alvo:
            return nome
    return None


def vinculo_nivel(amostra: str, nome: str, municipio: str = "", uf: str = "") -> str | None:
    """Devolve 'forte', 'provavel' ou None.

    forte    — nome completo + município/UF, ou nome completo e distintivo (tokens longos)
    provavel — nome completo, sem confirmação de lugar: homônimo é possível → revisão humana
    None     — o nome não aparece na página
    """
    if not amostra:
        return None
    toks = [t for t in tokens_uteis(nome) if len(t) > 2]
    if not toks or not all(t in amostra for t in toks):
        return None
    local = sem_acento(f"{municipio} {uf}").lower().strip()
    local_ok = bool(local) and any(p in amostra for p in local.split() if len(p) > 3)
    if local_ok or min(len(t) for t in toks) >= 7:
        return "forte"
    return "provavel"


def vinculo_nome(amostra: str, nome: str, municipio: str = "", uf: str = "") -> bool:
    """A página é mesmo dessa empresa? Duas provas aceitas:

    1. todos os tokens significativos do nome aparecem; ou
    2. ao menos um token do nome e o município (ou a UF) aparecem.

    Por que tão exigente: na revisão de 21/11/2026, três dos seis domínios aceitos eram
    homônimos (carolinegomes.com.br de uma loja de arte, centro.com.br genérico e
    oticasim.com.br de uma ótica de outra cidade). Nome curto não identifica empresa.
    """
    if not amostra:
        return False
    toks = [t for t in tokens_uteis(nome) if len(t) > 2]
    if not toks:
        return False
    presentes = [t for t in toks if t in amostra]
    if not presentes:
        return False

    local = sem_acento(f"{municipio} {uf}").lower().strip()
    local_ok = bool(local) and any(p in amostra for p in local.split() if len(p) > 3)

    nome_ok = len(presentes) == len(toks)
    if nome_ok and local_ok:
        return True
    # nome completo e distintivo (nenhum token curto ou genérico) dispensa a cidade
    if nome_ok and min(len(t) for t in toks) >= 7:
        return True
    return False


def verificar_dominio(dominio: str) -> dict:
    """Diagnóstico completo de um domínio candidato."""
    inicio = time.time()
    res = {
        "dominio": dominio, "registrado": None, "dns": [], "http_status": None,
        "final_url": None, "https": None, "tls": {}, "titulo": "", "gerador": None,
        "hospedagem_gratuita": None, "tem_viewport": None, "defeitos": [], "erro": None,
    }

    # 1) DNS é o que decide se existe site ativo no domínio
    res["dns"] = resolve_dns(dominio)
    if not res["dns"]:
        # 2) só quando não há site é que vale saber se o domínio está registrado
        res["registrado"] = rdap_registrado(dominio)
        res["defeitos"].append("sem_site_ativo")
        if res["registrado"] is False:
            res["defeitos"].append("sem_dominio")
        elif res["registrado"] is True:
            res["defeitos"].append("dominio_registrado_sem_site")
        else:
            res["defeitos"].append("registro_nao_verificado")
        res["duracao_ms"] = int((time.time() - inicio) * 1000)
        return res

    res["registrado"] = True

    cert = certificado(dominio)
    res["tls"] = cert
    if cert.get("vencido"):
        res["defeitos"].append("certificado_vencido")
    elif cert.get("erro"):
        res["defeitos"].append("sem_ssl" if "CERTIFICATE_VERIFY_FAILED" not in str(cert.get("erro")) else "certificado_invalido")
    if cert.get("nome_confere") is False:
        res["defeitos"].append("certificado_nome_errado")

    html = ler_html(dominio)
    res["http_status"] = html["status"]
    res["final_url"] = html["final_url"]
    res["erro"] = html["erro"]
    res["https"] = bool(html["final_url"] and html["final_url"].startswith("https://"))
    if html["final_url"] and html["final_url"].startswith("http://"):
        res["defeitos"].append("sem_ssl")

    corpo = html["html"] or ""
    titulo = html["titulo"] or ""
    res["titulo"] = titulo
    res["amostra"] = sem_acento(f"{titulo} {re.sub(r'<[^>]+>', ' ', corpo[:8000])}").lower()

    if html["status"] is None:
        res["defeitos"].append("registrado_sem_resposta")
    elif html["status"] >= 400:
        res["defeitos"].append(f"erro_http_{html['status']}")

    texto = sem_acento(f"{titulo} {corpo[:20000]}").lower()
    if any(m in texto for m in (sem_acento(m) for m in MARCADORES_CONSTRUCAO)):
        res["defeitos"].append("em_construcao")
    if any(m in texto for m in (sem_acento(m) for m in MARCADORES_ESTACIONAMENTO)):
        res["defeitos"].append("dominio_parado_ou_a_venda")

    res["gerador"] = detectar_gerador(corpo)
    res["hospedagem_gratuita"] = host_gratuito(dominio, corpo, html["final_url"])
    if res["hospedagem_gratuita"]:
        res["defeitos"].append("hospedagem_gratuita")

    res["tem_viewport"] = bool(re.search(r'<meta[^>]+name=["\']viewport["\']', corpo, re.I))
    if corpo and not res["tem_viewport"]:
        res["defeitos"].append("sem_viewport")

    if res["gerador"] and any(g in res["gerador"].lower() for g in GERADOR_VELHO):
        if "wordpress" in res["gerador"].lower():
            res["defeitos"].append("gerador_wordpress")

    # página praticamente vazia também é defeito
    texto_visivel = re.sub(r"<[^>]+>", " ", corpo)
    if corpo and len(" ".join(texto_visivel.split())) < 300:
        res["defeitos"].append("conteudo_irrelevante")

    # dedup preservando ordem
    vistos, limpos = set(), []
    for d in res["defeitos"]:
        if d not in vistos:
            vistos.add(d)
            limpos.append(d)
    res["defeitos"] = limpos
    res["duracao_ms"] = int((time.time() - inicio) * 1000)
    return res


DEFEITOS_GRAVES = {
    "sem_site_ativo", "sem_dominio", "registrado_sem_resposta", "em_construcao",
    "dominio_parado_ou_a_venda", "certificado_vencido", "sem_ssl", "certificado_invalido",
    "registro_nao_verificado",
}
DEFEITOS_LEVES = {"sem_viewport", "hospedagem_gratuita", "gerador_wordpress", "conteudo_irrelevante"}


def diagnosticar(nome_fantasia: str, razao_social: str = "", municipio: str = "", uf: str = "") -> dict:
    """Roda os candidatos e conclui destino + confiança."""
    cands = candidatos_dominio(nome_fantasia, razao_social)
    resultados = []
    for d in cands:
        resultados.append(verificar_dominio(d))
        time.sleep(0.4)  # cortesia com registro.br e com o servidor do lead

    melhor = None
    provavel = None
    for r in resultados:
        if not (r["registrado"] and r["dns"] and r["http_status"] and r["http_status"] < 400):
            continue
        if set(r["defeitos"]) & DEFEITOS_GRAVES:
            continue
        nivel = vinculo_nivel(r.get("amostra", ""), nome_fantasia or razao_social, municipio, uf)
        if nivel == "forte":
            melhor = r
            break
        if nivel == "provavel" and provavel is None:
            provavel = r
            continue
        if nivel is None:
            # domínio responde mas não cita a empresa: não é dela
            r["defeitos"].append("dominio_de_terceiro")

    if melhor:
        leves = [d for d in melhor["defeitos"] if d in DEFEITOS_LEVES]
        return {
            "candidatos": cands, "resultados": resultados, "dominio": melhor["dominio"],
            "destino": "fila_principal" if leves else "lista_espera",
            "diagnostico": leves or ["site_ok"],
            "confianca": "alta" if leves else "media",
            "url_encontrada": melhor["final_url"] or f"https://{melhor['dominio']}",
        }

    # nenhum candidato respondeu: escolhe o mais informativo (o que tem mais evidência)
    if provavel is not None:
        return {
            "candidatos": cands, "resultados": resultados, "dominio": provavel["dominio"],
            "destino": "revisao",
            "diagnostico": ["dominio_provavel"] + [d for d in provavel["defeitos"]],
            "confianca": "media",
            "url_encontrada": provavel["final_url"] or f"https://{provavel['dominio']}",
        }

    if resultados:
        peso = {"sem_site_ativo": 3, "sem_dominio": 3, "registrado_sem_resposta": 2,
                "em_construcao": 2, "dominio_parado_ou_a_venda": 2}
        resultados.sort(key=lambda r: sum(peso.get(d, 0) for d in r["defeitos"]), reverse=True)
        topo = resultados[0]
        if topo["defeitos"]:
            return {
                "candidatos": cands, "resultados": resultados, "dominio": topo["dominio"],
                "destino": "fila_principal",
                "diagnostico": topo["defeitos"],
                "confianca": "alta" if topo["registrado"] else "baixa",
                "url_encontrada": topo["final_url"],
            }

    # nada encontrado em nenhum candidato: "sem site" é inferência, não fato
    return {
        "candidatos": cands, "resultados": resultados, "dominio": None,
        "destino": "fila_principal", "diagnostico": ["sem_site_inferido"],
        "confianca": "baixa", "url_encontrada": None,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Verificador automatico de sites")
    ap.add_argument("--dominio", help="verifica um domínio específico")
    ap.add_argument("--nome", help="nome fantasia para gerar candidatos")
    ap.add_argument("--razao", default="", help="razão social (usada quando não há nome fantasia)")
    ap.add_argument("--csv", help="CSV com colunas nome_fantasia,razao_social[,cnpj]")
    ap.add_argument("--saida", help="CSV de saída quando --csv é usado")
    ap.add_argument("--limite", type=int, default=0, help="máximo de linhas a processar")
    args = ap.parse_args()

    if args.dominio:
        print(json.dumps(verificar_dominio(args.dominio), ensure_ascii=False, indent=2))
        return 0

    if args.nome:
        print(json.dumps(diagnosticar(args.nome, args.razao), ensure_ascii=False, indent=2))
        return 0

    if args.csv:
        linhas = list(csv.DictReader(open(args.csv, encoding="utf-8")))
        if args.limite:
            linhas = linhas[:args.limite]
        saida = args.saida or args.csv.replace(".csv", "_diagnostico.csv")
        with open(saida, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["cnpj", "nome_fantasia", "razao_social", "candidatos", "dominio",
                        "destino", "diagnostico", "confianca", "url_encontrada", "titulo",
                        "tls_dias", "gerador", "http_status"])
            for i, l in enumerate(linhas, 1):
                d = diagnosticar(l.get("nome_fantasia", ""), l.get("razao_social", ""))
                primeiro = d["resultados"][0] if d["resultados"] else {}
                w.writerow([l.get("cnpj", ""), l.get("nome_fantasia", ""), l.get("razao_social", ""),
                            "|".join(d["candidatos"]), d["dominio"] or "", d["destino"],
                            "|".join(d["diagnostico"]), d["confianca"], d["url_encontrada"] or "",
                            primeiro.get("titulo", ""), primeiro.get("tls", {}).get("dias_restantes"),
                            primeiro.get("gerador") or "", primeiro.get("http_status")])
                print(f"[{i}/{len(linhas)}] {l.get('nome_fantasia','')[:30]:30} -> {d['destino']:14} {'|'.join(d['diagnostico'])}", flush=True)
        print(f"\nok: {saida}")
        return 0

    ap.print_help()
    return 1


if __name__ == "__main__":
    sys.exit(main())
