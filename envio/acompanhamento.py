#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
acompanhamento.py - Nucleo de acompanhamento do funil de prospeccao.

Responsabilidades:
- centralizar etapas, rotulos e calculo de cadencia em dias uteis;
- registrar envios, respostas, auto-respostas e bounces no SQLite;
- exibir painel resumido do funil no terminal.

Uso:
    python envio/acompanhamento.py
"""
from __future__ import annotations

import datetime
import os
import sqlite3

ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
DEFAULT_DB = os.path.join(ROOT_DIR, "banco", "prospeccao.db")

MAX_TOQUES = 3
# Dias uteis entre o toque N e o toque N+1
DIAS_ATE_PROXIMO_TOQUE = {1: 3, 2: 8}

ETAPAS = [
    "NOVO",
    "CONTATO_FEITO",
    "RESPONDIDO",
    "REUNIAO",
    "PROPOSTA",
    "FECHADO",
    "SEM_RETORNO",
    "PERDIDO",
    "BOUNCE",
]

ETAPA_LABEL = {
    "NOVO": "Nao iniciado",
    "CONTATO_FEITO": "Contato feito",
    "RESPONDIDO": "Conversa",
    "REUNIAO": "Reuniao / Demo",
    "PROPOSTA": "Proposta",
    "FECHADO": "Fechado",
    "SEM_RETORNO": "Sem retorno (nutrir)",
    "PERDIDO": "Perdido",
    "BOUNCE": "E-mail invalido",
}


def get_db_path() -> str:
    return DEFAULT_DB


def hoje() -> datetime.date:
    return datetime.date.today()


def add_business_days(inicio: datetime.date, dias: int) -> datetime.date:
    """Soma dias uteis (pula sabado e domingo)."""
    d = inicio
    restantes = dias
    while restantes > 0:
        d += datetime.timedelta(days=1)
        if d.weekday() < 5:
            restantes -= 1
    return d


def proximo_followup(toques_apos: int, data_contato: datetime.date) -> str:
    """Data ISO do proximo toque apos 'toques_apos'. Vazio quando a cadencia termina."""
    if toques_apos >= MAX_TOQUES:
        return ""
    dias = DIAS_ATE_PROXIMO_TOQUE.get(toques_apos)
    if not dias:
        return ""
    return add_business_days(data_contato, dias).isoformat()


def parse_data(valor, default=None):
    if not valor:
        return default
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            return datetime.datetime.strptime(str(valor)[:19], fmt).date()
        except ValueError:
            continue
    return default


def esta_suprimido(conn: sqlite3.Connection, email: str = "", cnpj: str = "", telefone: str = "") -> bool:
    """Retorna True se e-mail, dominio, CNPJ ou telefone estiver na tabela supressao."""
    cur = conn.cursor()
    candidatos = []
    if email:
        em = email.strip().lower()
        candidatos.append(em)
        if "@" in em:
            candidatos.append(em.split("@", 1)[1])
    if cnpj:
        candidatos.append("".join(c for c in cnpj if c.isdigit()))
    if telefone:
        candidatos.append("".join(c for c in telefone if c.isdigit()))
    candidatos = [c for c in candidatos if c]
    if not candidatos:
        return False
    placeholders = ",".join("?" for _ in candidatos)
    cur.execute(f"SELECT 1 FROM supressao WHERE valor IN ({placeholders}) LIMIT 1", candidatos)
    return cur.fetchone() is not None


def adicionar_supressao(conn: sqlite3.Connection, valor: str, tipo: str, motivo: str, origem: str = "sistema") -> None:
    v = (valor or "").strip().lower()
    if not v:
        return
    conn.execute(
        "INSERT OR IGNORE INTO supressao (valor, tipo, motivo, origem) VALUES (?, ?, ?, ?)",
        (v, tipo, motivo, origem),
    )


def novos_hoje(conn: sqlite3.Connection) -> int:
    dia = hoje().isoformat()
    cur = conn.cursor()
    cur.execute(
        "SELECT COUNT(*) FROM leads WHERE toques = 1 AND substr(COALESCE(data_envio_email, ''), 1, 10) = ?",
        (dia,),
    )
    return int(cur.fetchone()[0])


def followups_hoje(conn: sqlite3.Connection) -> int:
    dia = hoje().isoformat()
    cur = conn.cursor()
    cur.execute(
        "SELECT COUNT(*) FROM leads WHERE toques >= 2 AND substr(COALESCE(data_ultimo_contato, ''), 1, 10) = ?",
        (dia,),
    )
    return int(cur.fetchone()[0])


def registrar_toque(
    conn: sqlite3.Connection,
    lead_id: int,
    toques_novos: int,
    quando: datetime.date,
    email_destino: str,
    assunto: str,
    message_id: str = "",
) -> None:
    """Atualiza o lead e grava o toque na tabela `toques`."""
    prox = proximo_followup(toques_novos, quando)
    nova_etapa = "SEM_RETORNO" if toques_novos >= MAX_TOQUES else "CONTATO_FEITO"
    agora = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    cur = conn.cursor()
    cur.execute(
        """
        UPDATE leads SET
            status_envio_email = 'ENVIADO',
            data_envio_email = COALESCE(NULLIF(data_envio_email, ''), ?),
            email_disparado = COALESCE(NULLIF(email_disparado, ''), ?),
            assunto_disparado = COALESCE(NULLIF(assunto_disparado, ''), ?),
            etapa = CASE WHEN etapa IN ('NOVO', 'CONTATO_FEITO', 'SEM_RETORNO') THEN ? ELSE etapa END,
            toques = ?,
            data_ultimo_contato = ?,
            proximo_followup = ?,
            message_id = CASE WHEN ? <> '' AND COALESCE(message_id, '') = '' THEN ? ELSE message_id END,
            atualizado_em = ?
        WHERE id = ?
        """,
        (
            agora,
            email_destino,
            assunto,
            nova_etapa,
            toques_novos,
            quando.isoformat(),
            prox,
            message_id,
            message_id,
            agora,
            lead_id,
        ),
    )
    cur.execute(
        """
        INSERT INTO toques (lead_id, canal, direcao, assunto, status, message_id)
        VALUES (?, 'email', 'saida', ?, 'enviado', ?)
        """,
        (lead_id, assunto, message_id),
    )


def registrar_resposta(conn: sqlite3.Connection, lead_id: int, resumo: str, quando: str = "") -> None:
    data_resp = quando or hoje().isoformat()
    agora = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    conn.execute(
        """
        UPDATE leads SET
            etapa = 'RESPONDIDO',
            proximo_followup = '',
            data_resposta = COALESCE(NULLIF(data_resposta, ''), ?),
            resumo_resposta = ?,
            atualizado_em = ?
        WHERE id = ? AND etapa NOT IN ('REUNIAO', 'PROPOSTA', 'FECHADO')
        """,
        (data_resp, resumo[:400], agora, lead_id),
    )
    conn.execute(
        "INSERT INTO toques (lead_id, canal, direcao, assunto, status) VALUES (?, 'email', 'entrada', ?, 'respondido')",
        (lead_id, resumo[:200]),
    )


def registrar_auto_resposta(conn: sqlite3.Connection, lead_id: int, resumo: str) -> None:
    novo_alvo = add_business_days(hoje(), 3).isoformat()
    agora = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    conn.execute(
        """
        UPDATE leads SET
            proximo_followup = ?,
            resumo_resposta = ?,
            atualizado_em = ?
        WHERE id = ? AND etapa = 'CONTATO_FEITO'
        """,
        (novo_alvo, f"[AUTO] {resumo[:350]}", agora, lead_id),
    )


def registrar_bounce(conn: sqlite3.Connection, lead_id: int, email: str, detalhe: str) -> None:
    agora = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    conn.execute(
        """
        UPDATE leads SET
            etapa = 'BOUNCE',
            status_envio_email = ?,
            proximo_followup = '',
            resumo_resposta = ?,
            atualizado_em = ?
        WHERE id = ?
        """,
        (f"ERRO: {detalhe[:80]}", f"[BOUNCE] {detalhe[:300]}", agora, lead_id),
    )
    adicionar_supressao(conn, email, "email", f"bounce: {detalhe[:80]}", origem="sincronizar_respostas")
    conn.execute(
        "INSERT INTO toques (lead_id, canal, direcao, status, erro) VALUES (?, 'email', 'entrada', 'bounce', ?)",
        (lead_id, detalhe[:200]),
    )


def imprimir_painel(conn: sqlite3.Connection) -> None:
    cur = conn.cursor()
    cur.execute("SELECT COUNT(*) FROM leads")
    total = cur.fetchone()[0]

    cur.execute("SELECT etapa, COUNT(*) FROM leads GROUP BY etapa")
    por_etapa = dict(cur.fetchall())

    dia = hoje().isoformat()
    cur.execute(
        """
        SELECT COUNT(*) FROM leads
        WHERE etapa = 'CONTATO_FEITO'
          AND COALESCE(proximo_followup, '') <> ''
          AND proximo_followup <= ?
        """,
        (dia,),
    )
    fu_vencidos = cur.fetchone()[0]

    cur.execute("SELECT COUNT(*) FROM supressao")
    total_sup = cur.fetchone()[0]

    print("=" * 64)
    print(f"  PAINEL DE PROSPECCAO  ({dia})")
    print("=" * 64)
    print(f"  Total de leads no banco : {total}")
    print(f"  Lista de supressao      : {total_sup}")
    print(f"  Enviados hoje (novos)   : {novos_hoje(conn)}")
    print(f"  Follow-ups hoje         : {followups_hoje(conn)}")
    print(f"  Follow-ups vencidos     : {fu_vencidos}")
    print("-" * 64)
    for etapa in ETAPAS:
        qtd = por_etapa.get(etapa, 0)
        print(f"  {ETAPA_LABEL[etapa]:<24}: {qtd}")
    print("=" * 64)


if __name__ == "__main__":
    db = get_db_path()
    if not os.path.exists(db):
        print(f"[AVISO] Banco nao encontrado em {db}. Rode primeiro: python banco/init_db.py")
    else:
        c = sqlite3.connect(db)
        try:
            imprimir_painel(c)
        finally:
            c.close()
