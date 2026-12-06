#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
sincronizar_respostas.py - Le a caixa de entrada via IMAP e atualiza o funil no SQLite.

Detecta automaticamente:
- Respostas humanas -> muda etapa para RESPONDIDO e interrompe follow-ups
- Respostas automaticas (ferias / protocolo) -> adia proximo follow-up em +3 dias uteis
- Bounces (mailer-daemon / delivery status) -> marca BOUNCE e adiciona na supressao

Uso:
    python envio/sincronizar_respostas.py --dias 14
    python envio/sincronizar_respostas.py --dias 14 --seco
"""
from __future__ import annotations

import argparse
import datetime
import email
from email.header import decode_header
from email.utils import parseaddr
import imaplib
import os
import re
import sqlite3
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import acompanhamento
from disparador_email import load_email_config

EMAIL_RE = re.compile(r"[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+")

BOUNCE_SENDERS = (
    "mailer-daemon",
    "postmaster",
    "mail delivery",
    "noreply@zoho",
    "bounce",
)

BOUNCE_SUBJECTS = (
    "undelivered",
    "undeliverable",
    "delivery status",
    "failure notice",
    "returned mail",
    "nao entregue",
    "não entregue",
    "address not found",
)

AUTO_REPLY_PATTERNS = (
    "fora do escritorio",
    "fora do escritório",
    "out of office",
    "automatic reply",
    "resposta automatica",
    "resposta automática",
    "ausencia temporaria",
    "ausência temporária",
    "ferias",
    "férias",
    "recebemos sua mensagem",
    "protocolo",
)


def _decode(valor: str | None) -> str:
    if not valor:
        return ""
    partes = []
    for chunk, enc in decode_header(valor):
        if isinstance(chunk, bytes):
            partes.append(chunk.decode(enc or "utf-8", errors="replace"))
        else:
            partes.append(str(chunk))
    return "".join(partes).strip()


def _extrair_texto(msg: email.message.Message) -> str:
    if msg.is_multipart():
        for part in msg.walk():
            ctype = part.get_content_type()
            if ctype == "text/plain" and "attachment" not in str(part.get("Content-Disposition") or "").lower():
                payload = part.get_payload(decode=True)
                if payload:
                    return payload.decode(part.get_content_charset() or "utf-8", errors="replace")
    else:
        payload = msg.get_payload(decode=True)
        if payload:
            return payload.decode(msg.get_content_charset() or "utf-8", errors="replace")
    return ""


def sincronizar(conn: sqlite3.Connection, dias: int = 14, seco: bool = False) -> None:
    cfg = load_email_config()
    imap_host = cfg.get("imap_host")
    imap_port = int(cfg.get("imap_port", 993))
    user = cfg.get("email_user")
    pwd = cfg.get("app_password")

    if not imap_host or not user or not pwd:
        print("[ERRO] IMAP nao configurado em configuracao/email_config.json. Rode --configurar ou preencha imap_host.")
        return

    # Mapa de e-mails ja disparados no banco -> lead_id
    cur = conn.cursor()
    cur.execute(
        """
        SELECT id, LOWER(COALESCE(email_disparado, email)), etapa
        FROM leads
        WHERE COALESCE(email_disparado, email, '') <> ''
          AND toques >= 1
        """
    )
    mapa_leads = {em: (lid, etapa) for lid, em, etapa in cur.fetchall() if em}
    if not mapa_leads:
        print("Nenhum lead com disparo registrado no banco para sincronizar.")
        return

    desde = (datetime.date.today() - datetime.timedelta(days=dias)).strftime("%d-%b-%Y")
    print(f"Conectando em {imap_host}:{imap_port} (mensagens desde {desde})...")

    mail = imaplib.IMAP4_SSL(imap_host, imap_port)
    try:
        mail.login(user, pwd)
        mail.select("INBOX")
        status, data = mail.search(None, f'(SINCE "{desde}")')
        if status != "OK" or not data or not data[0]:
            print("Nenhuma mensagem encontrada no periodo.")
            return

        ids = data[0].split()
        print(f"Analisando {len(ids)} mensagem(ns)...")
        respostas = 0
        autos = 0
        bounces = 0

        for mid in ids:
            st, raw = mail.fetch(mid, "(RFC822)")
            if st != "OK" or not raw or not raw[0]:
                continue
            msg = email.message_from_bytes(raw[0][1])
            remetente_raw = _decode(msg.get("From"))
            _, remetente_email = parseaddr(remetente_raw)
            remetente_email = remetente_email.lower().strip()
            assunto = _decode(msg.get("Subject"))
            corpo = _extrair_texto(msg)
            texto_busca = f"{assunto}\n{corpo[:1500]}".lower()

            # 1. Verifica se e bounce
            eh_bounce = any(k in remetente_email for k in BOUNCE_SENDERS) or any(
                k in assunto.lower() for k in BOUNCE_SUBJECTS
            )
            if eh_bounce:
                encontrados = {e.lower() for e in EMAIL_RE.findall(corpo)}
                for em in encontrados:
                    if em in mapa_leads:
                        lid, etapa = mapa_leads[em]
                        if etapa != "BOUNCE":
                            bounces += 1
                            print(f"  [BOUNCE] {em} -> {assunto[:60]}")
                            if not seco:
                                acompanhamento.registrar_bounce(conn, lid, em, assunto[:120])
                continue

            # 2. Verifica se o remetente e um lead tocado
            if remetente_email not in mapa_leads:
                continue

            lid, etapa = mapa_leads[remetente_email]
            if etapa in ("RESPONDIDO", "REUNIAO", "PROPOSTA", "FECHADO"):
                continue

            # 3. Auto-resposta (ferias / protocolo)
            auto_header = str(msg.get("Auto-Submitted") or "").lower()
            eh_auto = (auto_header and auto_header != "no") or any(p in texto_busca for p in AUTO_REPLY_PATTERNS)
            resumo = f"{assunto} — {corpo.strip()[:180]}".replace("\n", " ")

            if eh_auto:
                autos += 1
                print(f"  [AUTO-RESPOSTA] {remetente_email} -> adiando +3 dias uteis")
                if not seco:
                    acompanhamento.registrar_auto_resposta(conn, lid, resumo)
            else:
                respostas += 1
                print(f"  [RESPOSTA] {remetente_email} -> {assunto[:60]}")
                if not seco:
                    acompanhamento.registrar_resposta(conn, lid, resumo)

        if not seco:
            conn.commit()
        print(f"Sincronizacao concluida: {respostas} resposta(s) | {autos} auto-resposta(s) | {bounces} bounce(s).")
    finally:
        try:
            mail.logout()
        except Exception:
            pass


def main() -> None:
    parser = argparse.ArgumentParser(description="Sincroniza respostas e bounces via IMAP.")
    parser.add_argument("--dias", type=int, default=14, help="Janela de busca em dias (padrao: 14)")
    parser.add_argument("--seco", action="store_true", help="Simula leitura sem alterar o banco")
    args = parser.parse_args()

    db = acompanhamento.get_db_path()
    if not os.path.exists(db):
        print(f"[ERRO] Banco nao encontrado em {db}. Rode primeiro: python banco/init_db.py")
        return

    conn = sqlite3.connect(db)
    try:
        sincronizar(conn, args.dias, args.seco)
    finally:
        conn.close()


if __name__ == "__main__":
    main()
