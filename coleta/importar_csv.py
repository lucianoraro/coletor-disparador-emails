#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
importar_csv.py - Importa qualquer planilha CSV de leads para `banco/prospeccao.db`.

Aceita colunas opcionais (veja `coleta/exemplo_leads.example.csv`).
Aplica automaticamente a lista de supressao na entrada.

Uso:
    python coleta/importar_csv.py --csv minha_lista.csv --origem csv --campanha 2026-05
"""
from __future__ import annotations

import argparse
import csv
import os
import sqlite3
import sys

ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT_DIR, "envio"))
import acompanhamento


def importar(csv_path: str, db_path: str, origem: str, campanha: str) -> None:
    if not os.path.exists(db_path):
        raise SystemExit(f"[ERRO] Banco nao encontrado em {db_path}. Rode: python banco/init_db.py")

    conn = sqlite3.connect(db_path)
    inseridos = 0
    ignorados = 0
    suprimidos = 0

    try:
        with open(csv_path, "r", encoding="utf-8-sig", newline="") as f:
            reader = csv.DictReader(f)
            for idx, row in enumerate(reader, start=1):
                email = (row.get("email") or "").strip().lower()
                cnpj = "".join(c for c in (row.get("cnpj") or "") if c.isdigit())
                site = (row.get("site") or "").strip()
                chave = (row.get("chave_externa") or cnpj or email or site or f"csv-{idx}").strip().lower()

                destino = "fila_principal"
                if acompanhamento.esta_suprimido(conn, email, cnpj, row.get("telefone1", "")):
                    destino = "descartado"
                    suprimidos += 1

                cur = conn.execute(
                    """
                    INSERT OR IGNORE INTO leads (
                        chave_externa, cnpj, razao_social, nome_fantasia, nome_contato,
                        segmento, uf, municipio, email, telefone1, site,
                        origem, campanha, prioridade, destino, rota, diagnostico
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        chave,
                        cnpj,
                        (row.get("razao_social") or "").strip(),
                        (row.get("nome_fantasia") or row.get("empresa") or "").strip(),
                        (row.get("nome_contato") or "").strip(),
                        (row.get("segmento") or "").strip(),
                        (row.get("uf") or "").strip().upper(),
                        (row.get("municipio") or "").strip(),
                        email,
                        (row.get("telefone1") or row.get("telefone") or "").strip(),
                        site,
                        origem,
                        campanha,
                        (row.get("prioridade") or "B").strip().upper(),
                        destino,
                        (row.get("rota") or "padrao").strip(),
                        (row.get("diagnostico") or "").strip(),
                    ),
                )
                if cur.rowcount > 0:
                    inseridos += 1
                else:
                    ignorados += 1
        conn.commit()
    finally:
        conn.close()

    print(f"[OK] Importacao concluida: {inseridos} inseridos | {ignorados} ja existentes | {suprimidos} suprimidos.")


def main() -> None:
    parser = argparse.ArgumentParser(description="Importa CSV de leads para o banco SQLite.")
    parser.add_argument("--csv", required=True, help="Caminho do arquivo CSV de entrada")
    parser.add_argument("--db", default=acompanhamento.get_db_path(), help="Caminho do banco SQLite")
    parser.add_argument("--origem", default="csv", help="Etiqueta de origem (padrao: csv)")
    parser.add_argument("--campanha", default="", help="Nome da campanha/onda (opcional)")
    args = parser.parse_args()
    importar(args.csv, args.db, args.origem, args.campanha)


if __name__ == "__main__":
    main()
