#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
coletor_emails_web.py - Coletor automatizado de e-mails em sites de empresas/instituicoes.

Recursos:
- Percorre a pagina inicial e paginas de contato/sobre/equipe de cada site
- Decodifica e-mails protegidos pelo Cloudflare (data-cfemail / email-protection)
- Controle de taxa por IP resolvido (evita bloqueio em hospedagens compartilhadas)
- Filtragem de falsos positivos (sentry, w3.org, imagens, placeholders)
- Priorizacao de e-mails por palavras-chave do seu mercado (--priorizar)
- Grava automaticamente no banco SQLite (`leads`) ou exporta em CSV

Uso:
    # 1) Coletar a partir dos leads ja cadastrados no banco que possuem `site` e estao sem `email`
    python coleta/coletor_emails_web.py --do-banco --limite 50 --threads 6

    # 2) Coletar a partir de um arquivo texto com 1 dominio/URL por linha
    python coleta/coletor_emails_web.py --lista sites.txt --saida emails_coletados.csv

    # 3) Priorizar setores especificos (ex: comercial, vendas, compras, diretoria)
    python coleta/coletor_emails_web.py --do-banco --priorizar "comercial,vendas,diretoria"
"""
from __future__ import annotations

import argparse
import concurrent.futures
import csv
import os
import re
import socket
import sqlite3
import sys
import threading
import time
from urllib.parse import urljoin, urlparse

import requests
import urllib3

urllib3.disable_warnings()
socket.setdefaulttimeout(5.0)

ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT_DIR, "envio"))
import acompanhamento

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "pt-BR,pt;q=0.9,en;q=0.7",
}

EMAIL_RE = re.compile(r"[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+")
CF_ATTR_RE = re.compile(r'data-cfemail=["\']([0-9a-fA-F]+)["\']')
CF_HREF_RE = re.compile(r"email-protection#([0-9a-fA-F]+)")
HREF_RE = re.compile(r'href=["\']([^"\']+)["\']', re.I)

IGNORED_DOMAINS = (
    "sentry.io",
    "example.com",
    "exemplo.com",
    "dominio.com",
    "seuemail.com",
    "email.com",
    "wordpress.org",
    "w3.org",
    "schema.org",
    "google.com",
    "gstatic.com",
    "whatsapp.com",
    "wixpress.com",
)

IGNORED_EXTENSIONS = (
    ".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp", ".css", ".js",
    ".woff", ".woff2", ".ttf", ".eot", ".ico", ".pdf", ".mp4", ".zip",
)

CONTACT_LINK_HINTS = (
    "contato", "contact", "fale-conosco", "faleconosco", "sobre",
    "quem-somos", "equipe", "atendimento", "ouvidoria", "comercial",
)

_IP_LOCKS: dict[str, threading.Lock] = {}
_IP_LAST_HIT: dict[str, float] = {}
_GLOBAL_LOCK = threading.Lock()


def _rate_limit_host(host: str, min_interval: float = 0.8) -> None:
    """Limita requisicoes simultaneas ao mesmo IP para evitar bloqueios."""
    try:
        ip = socket.gethostbyname(host)
    except Exception:
        ip = host
    with _GLOBAL_LOCK:
        lock = _IP_LOCKS.setdefault(ip, threading.Lock())
    with lock:
        agora = time.time()
        ultimo = _IP_LAST_HIT.get(ip, 0.0)
        if agora - ultimo < min_interval:
            time.sleep(min_interval - (agora - ultimo))
        _IP_LAST_HIT[ip] = time.time()


def decodificar_cloudflare_email(hex_str: str) -> str:
    """Decodifica protecao padrao de e-mail do Cloudflare (XOR pelo primeiro byte)."""
    try:
        chave = int(hex_str[:2], 16)
        return "".join(
            chr(int(hex_str[i:i + 2], 16) ^ chave)
            for i in range(2, len(hex_str), 2)
        ).strip().lower()
    except Exception:
        return ""


def extrair_emails_html(html: str) -> set[str]:
    encontrados: set[str] = set()
    for hex_val in CF_ATTR_RE.findall(html) + CF_HREF_RE.findall(html):
        dec = decodificar_cloudflare_email(hex_val)
        if "@" in dec:
            encontrados.add(dec)

    for raw in EMAIL_RE.findall(html):
        em = raw.strip().lower().strip(".")
        if any(em.endswith(ext) for ext in IGNORED_EXTENSIONS):
            continue
        dom = em.split("@", 1)[-1]
        if any(bad in dom for bad in IGNORED_DOMAINS):
            continue
        if len(em) < 6 or len(em) > 120:
            continue
        encontrados.add(em)
    return encontrados


def normalizar_url(raw: str) -> str:
    u = (raw or "").strip()
    if not u:
        return ""
    if not u.startswith(("http://", "https://")):
        u = "https://" + u
    return u


def coletar_de_site(url_raw: str, priorizar: list[str], max_subpaginas: int = 3) -> dict:
    url = normalizar_url(url_raw)
    if not url:
        return {"url": url_raw, "melhor_email": "", "todos_emails": [], "erro": "url_vazia"}

    parsed = urlparse(url)
    host = parsed.netloc
    sess = requests.Session()
    sess.headers.update(HEADERS)

    emails: set[str] = set()
    sublinks: list[str] = []

    try:
        _rate_limit_host(host)
        resp = sess.get(url, timeout=10, verify=False, allow_redirects=True)
        html = resp.text or ""
        emails.update(extrair_emails_html(html))

        # Descobre links internos de contato/sobre
        for href in HREF_RE.findall(html):
            hl = href.lower()
            if any(h in hl for h in CONTACT_LINK_HINTS):
                full = urljoin(resp.url, href)
                if urlparse(full).netloc == urlparse(resp.url).netloc and full not in sublinks and full != resp.url:
                    sublinks.append(full)
                    if len(sublinks) >= max_subpaginas:
                        break

        for sub in sublinks:
            try:
                _rate_limit_host(host)
                r2 = sess.get(sub, timeout=8, verify=False, allow_redirects=True)
                emails.update(extrair_emails_html(r2.text or ""))
            except Exception:
                continue
    except Exception as e:
        return {"url": url, "melhor_email": "", "todos_emails": [], "erro": str(e)[:100]}

    ordenados = sorted(
        emails,
        key=lambda e: (
            0 if any(k in e.split("@")[0] for k in priorizar) else 1,
            0 if host.replace("www.", "") in e else 1,
            len(e),
        ),
    )
    melhor = ordenados[0] if ordenados else ""
    return {"url": url, "melhor_email": melhor, "todos_emails": ordenados, "erro": ""}


def rodar_do_banco(db_path: str, limite: int, threads: int, priorizar: list[str]) -> None:
    conn = sqlite3.connect(db_path)
    cur = conn.cursor()
    cur.execute(
        """
        SELECT id, COALESCE(url_encontrada, site)
        FROM leads
        WHERE COALESCE(email, '') = ''
          AND COALESCE(url_encontrada, site, '') <> ''
          AND destino = 'fila_principal'
        LIMIT ?
        """,
        (limite,),
    )
    alvo = cur.fetchall()
    if not alvo:
        print("Nenhum lead sem e-mail com site cadastrado no banco.")
        conn.close()
        return

    print(f"Coletando e-mails de {len(alvo)} sites ({threads} threads)...")
    achados = 0

    with concurrent.futures.ThreadPoolExecutor(max_workers=threads) as ex:
        futuros = {ex.submit(coletar_de_site, url, priorizar): (lid, url) for lid, url in alvo}
        for fut in concurrent.futures.as_completed(futuros):
            lid, url = futuros[fut]
            res = fut.result()
            if res["melhor_email"]:
                achados += 1
                extras = ";".join(res["todos_emails"])
                conn.execute(
                    "UPDATE leads SET email = ?, emails_extras = ?, atualizado_em = datetime('now','localtime') WHERE id = ?",
                    (res["melhor_email"], extras, lid),
                )
                print(f"  [OK] {url} -> {res['melhor_email']} ({len(res['todos_emails'])} total)")
            else:
                print(f"  [--] {url} -> nenhum e-mail encontrado ({res['erro'] or 'sem email'})")
        conn.commit()
    conn.close()
    print(f"Concluido: e-mail encontrado em {achados}/{len(alvo)} sites.")


def rodar_de_lista(lista_path: str, saida_csv: str, threads: int, priorizar: list[str]) -> None:
    with open(lista_path, "r", encoding="utf-8") as f:
        urls = [l.strip() for l in f if l.strip() and not l.strip().startswith("#")]
    if not urls:
        print("Nenhuma URL encontrada na lista.")
        return

    print(f"Coletando e-mails de {len(urls)} sites ({threads} threads)...")
    resultados = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=threads) as ex:
        for res in ex.map(lambda u: coletar_de_site(u, priorizar), urls):
            resultados.append(res)
            status = res["melhor_email"] or f"vazio ({res['erro'] or 'sem email'})"
            print(f"  -> {res['url']} : {status}")

    with open(saida_csv, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["url", "melhor_email", "todos_emails", "erro"])
        for r in resultados:
            w.writerow([r["url"], r["melhor_email"], ";".join(r["todos_emails"]), r["erro"]])
    print(f"[OK] Resultado salvo em: {saida_csv}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Coletor de e-mails em sites (com decodificacao Cloudflare).")
    parser.add_argument("--do-banco", action="store_true", help="Busca sites de leads sem e-mail no banco SQLite")
    parser.add_argument("--lista", default="", help="Arquivo texto com 1 dominio/URL por linha")
    parser.add_argument("--saida", default="emails_coletados.csv", help="CSV de saida (quando usar --lista)")
    parser.add_argument("--limite", type=int, default=50, help="Limite de sites ao rodar --do-banco")
    parser.add_argument("--threads", type=int, default=6, help="Numero de threads simultaneas (padrao: 6)")
    parser.add_argument(
        "--priorizar",
        default="comercial,vendas,contato,atendimento,diretoria",
        help="Palavras-chave separadas por virgula para priorizar e-mails",
    )
    args = parser.parse_args()
    priorizar = [p.strip().lower() for p in args.priorizar.split(",") if p.strip()]

    if args.do_banco:
        rodar_do_banco(acompanhamento.get_db_path(), args.limite, args.threads, priorizar)
    elif args.lista:
        rodar_de_lista(args.lista, args.saida, args.threads, priorizar)
    else:
        parser.print_help()


if __name__ == "__main__":
    main()
