#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
disparar_followup.py - 2o e 3o toque no mesmo fio do e-mail original, com intervalo aleatorio.

Regras:
- Toque 2: D+3 dias uteis apos o 1o contato
- Toque 3: D+8 dias uteis apos o 2o contato (ultimo toque -> etapa SEM_RETORNO)
- Resposta em qualquer momento encerra a cadencia automaticamente.

Uso:
    python envio/disparar_followup.py --ver
    python envio/disparar_followup.py --disparar --limite 15 --min-delay 120 --max-delay 240
"""
from __future__ import annotations

import argparse
import datetime
import os
import random
import sqlite3
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import acompanhamento
from disparador_email import load_email_config, send_single_email
from gerador_mensagens import gerar_followup


def selecionar_vencidos(conn: sqlite3.Connection, limite: int, vencer_ate: str = "") -> list[dict]:
    alvo = vencer_ate or acompanhamento.hoje().isoformat()
    cur = conn.cursor()
    cur.execute(
        """
        SELECT id, chave_externa, cnpj, razao_social, nome_fantasia, nome_contato,
               municipio, uf, segmento, email_disparado, assunto_disparado,
               toques, data_ultimo_contato, message_id
        FROM leads
        WHERE etapa = 'CONTATO_FEITO'
          AND COALESCE(proximo_followup, '') <> ''
          AND proximo_followup <= ?
          AND COALESCE(toques, 0) >= 1
          AND COALESCE(toques, 0) < ?
          AND COALESCE(email_disparado, '') <> ''
        ORDER BY proximo_followup ASC, id ASC
        LIMIT ?
        """,
        (alvo, acompanhamento.MAX_TOQUES, limite),
    )
    cols = [d[0] for d in cur.description]
    return [dict(zip(cols, r)) for r in cur.fetchall()]


def _assunto_fio(assunto_original: str) -> str:
    base = (assunto_original or "").strip()
    while base.lower().startswith("re:"):
        base = base[3:].strip()
    return f"Re: {base}" if base else "Re: contato anterior"


def _formatar_data(data_str: str) -> str:
    d = acompanhamento.parse_data(data_str)
    return d.strftime("%d/%m") if d else "dias atras"


def executar(
    conn: sqlite3.Connection,
    limite: int,
    min_delay: int,
    max_delay: int,
    teto_diario: int,
    seco: bool,
    ate: str,
) -> int:
    if teto_diario > 0 and not seco:
        ja_hoje = acompanhamento.followups_hoje(conn)
        restante = teto_diario - ja_hoje
        if restante <= 0:
            print(f"[TETO] Limite diario de {teto_diario} follow-ups ja atingido hoje ({ja_hoje}).")
            return 0
        limite = min(limite, restante)

    itens = selecionar_vencidos(conn, limite, ate)
    if not itens:
        print("Nenhum follow-up vencido no momento.")
        return 0

    cfg = load_email_config()
    if not seco and (not cfg.get("email_user") or not cfg.get("app_password")):
        print("[ERRO] Conta de e-mail nao configurada. Rode: python envio/disparador_email.py --configurar")
        return 0

    remetente = cfg.get("sender_name", "Equipe")
    print(f"Follow-ups na fila: {len(itens)}")
    enviados = 0

    for idx, lead in enumerate(itens, start=1):
        if acompanhamento.esta_suprimido(conn, lead["email_disparado"], lead.get("cnpj", "")):
            conn.execute("UPDATE leads SET proximo_followup = '', etapa = 'PERDIDO' WHERE id = ?", (lead["id"],))
            conn.commit()
            continue

        prox_toque = int(lead["toques"]) + 1
        assunto = _assunto_fio(lead["assunto_disparado"])
        mail = gerar_followup(lead, prox_toque, _formatar_data(lead["data_ultimo_contato"]), remetente=remetente)
        nome = lead.get("nome_fantasia") or lead.get("razao_social") or lead.get("chave_externa")

        if seco:
            print("=" * 72)
            print(f"[{idx}] {nome} | Toque {prox_toque} | {lead['email_disparado']}")
            print(f"Assunto: {assunto}")
            print("-" * 72)
            print(mail["corpo"])
            continue

        try:
            send_single_email(
                cfg,
                lead["email_disparado"],
                assunto,
                mail["corpo"],
                in_reply_to=lead.get("message_id") or "",
                references=lead.get("message_id") or "",
            )
            acompanhamento.registrar_toque(
                conn,
                lead["id"],
                toques_novos=prox_toque,
                quando=datetime.date.today(),
                email_destino=lead["email_disparado"],
                assunto=assunto,
            )
            conn.commit()
            enviados += 1
            print(f"[{idx}/{len(itens)}] Follow-up (toque {prox_toque}) enviado -> {nome} ({lead['email_disparado']})", flush=True)
        except Exception as e:
            acompanhamento.registrar_bounce(conn, lead["id"], lead["email_disparado"], str(e))
            conn.commit()
            print(f"[{idx}/{len(itens)}] FALHA -> {lead['email_disparado']}: {e}", flush=True)

        if idx < len(itens):
            espera = random.randint(min_delay, max_delay)
            print(f"      Aguardando {espera}s ({espera / 60:.1f} min)...", flush=True)
            time.sleep(espera)

    if not seco:
        print(f"Concluido: {enviados}/{len(itens)} follow-ups enviados.")
    return enviados


def main() -> None:
    parser = argparse.ArgumentParser(description="Disparador de follow-up (toques 2 e 3 no mesmo fio).")
    parser.add_argument("--ver", action="store_true", help="Previa dos follow-ups vencidos sem enviar")
    parser.add_argument("--disparar", action="store_true", help="Enviar os follow-ups vencidos")
    parser.add_argument("--limite", type=int, default=15, help="Limite nesta execucao (padrao: 15)")
    parser.add_argument("--limite-diario", type=int, default=15, help="Teto diario de follow-ups (padrao: 15)")
    parser.add_argument("--min-delay", type=int, default=120, help="Espera minima aleatoria em segundos (padrao: 120)")
    parser.add_argument("--max-delay", type=int, default=240, help="Espera maxima aleatoria em segundos (padrao: 240)")
    parser.add_argument("--ate", default="", help="Considerar vencidos ate a data YYYY-MM-DD (padrao: hoje)")
    args = parser.parse_args()

    db = acompanhamento.get_db_path()
    if not os.path.exists(db):
        print(f"[ERRO] Banco nao encontrado em {db}. Rode primeiro: python banco/init_db.py")
        return

    conn = sqlite3.connect(db)
    try:
        seco = not args.disparar
        executar(conn, args.limite, args.min_delay, args.max_delay, args.limite_diario, seco, args.ate)
    finally:
        conn.close()


if __name__ == "__main__":
    main()
