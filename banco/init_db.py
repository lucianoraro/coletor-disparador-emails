#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Inicializa o banco SQLite vazio a partir de banco/schema.sql e carrega
opcionalmente a lista de supressao (banco/supressao.txt).

Uso:
    python banco/init_db.py
    python banco/init_db.py --db banco/prospeccao.db --supressao banco/supressao.txt
"""
from __future__ import annotations

import argparse
import os
import re
import sqlite3

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_DB = os.path.join(BASE_DIR, "prospeccao.db")
DEFAULT_SCHEMA = os.path.join(BASE_DIR, "schema.sql")
DEFAULT_SUPRESSAO = os.path.join(BASE_DIR, "supressao.txt")


def detectar_tipo_supressao(valor: str) -> str:
    v = valor.strip().lower()
    if "@" in v:
        return "email"
    digitos = re.sub(r"\D", "", v)
    if len(digitos) == 14 and digitos == v.replace(".", "").replace("/", "").replace("-", ""):
        return "cnpj"
    if len(digitos) in (10, 11) and digitos == re.sub(r"[\s()+-]", "", v):
        return "telefone"
    return "dominio"


def carregar_supressao(conn: sqlite3.Connection, arquivo: str) -> int:
    if not os.path.exists(arquivo):
        return 0
    cur = conn.cursor()
    inseridos = 0
    with open(arquivo, "r", encoding="utf-8") as f:
        for linha in f:
            texto = linha.split("#", 1)[0].strip().lower()
            if not texto:
                continue
            partes = [p.strip() for p in texto.split("|")]
            valor = partes[0]
            motivo = partes[1] if len(partes) > 1 else "lista_supressao"
            tipo = detectar_tipo_supressao(valor)
            if tipo in ("cnpj", "telefone"):
                valor = re.sub(r"\D", "", valor)
            cur.execute(
                """
                INSERT OR IGNORE INTO supressao (valor, tipo, motivo, origem)
                VALUES (?, ?, ?, 'supressao.txt')
                """,
                (valor, tipo, motivo),
            )
            if cur.rowcount > 0:
                inseridos += 1
    conn.commit()
    return inseridos


def init_db(db_path: str = DEFAULT_DB, schema_path: str = DEFAULT_SCHEMA, supressao_path: str = DEFAULT_SUPRESSAO) -> None:
    os.makedirs(os.path.dirname(os.path.abspath(db_path)), exist_ok=True)
    with open(schema_path, "r", encoding="utf-8") as f:
        schema_sql = f.read()

    conn = sqlite3.connect(db_path)
    try:
        conn.executescript(schema_sql)
        qtd_sup = carregar_supressao(conn, supressao_path)
    finally:
        conn.close()

    print(f"[OK] Banco inicializado em: {db_path}")
    if os.path.exists(supressao_path):
        print(f"[OK] Lista de supressao carregada ({qtd_sup} novos registros).")
    else:
        print(f"[INFO] Nenhuma lista de supressao em {supressao_path} (opcional: copie supressao.example.txt).")


def main() -> None:
    parser = argparse.ArgumentParser(description="Inicializa o banco SQLite de prospeccao.")
    parser.add_argument("--db", default=DEFAULT_DB, help="Caminho do arquivo SQLite.")
    parser.add_argument("--schema", default=DEFAULT_SCHEMA, help="Caminho do schema.sql.")
    parser.add_argument("--supressao", default=DEFAULT_SUPRESSAO, help="Arquivo texto com supressoes.")
    args = parser.parse_args()
    init_db(args.db, args.schema, args.supressao)


if __name__ == "__main__":
    main()
