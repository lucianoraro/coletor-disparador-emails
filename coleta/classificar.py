#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
classificar.py - Classifica candidatos de um CSV usando `verificar_site.py`,
grava no SQLite (`banco/prospeccao.db`) respeitando a lista de supressao
e exporta uma amostra para revisao manual antes do disparo.

Uso:
    python coleta/classificar.py --csv candidatos.csv --campanha 2026-05 --limite 100 --revisao 20
"""
from __future__ import annotations

import argparse
import concurrent.futures
import csv
import json
import os
import sqlite3
import sys

ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT_DIR, "envio"))

import acompanhamento
import verificar_site


def classificar_lote(
    csv_path: str,
    db_path: str,
    campanha: str,
    limite: int,
    threads: int,
    qtd_revisao: int,
    saida_revisao: str,
) -> None:
    if not os.path.exists(db_path):
        raise SystemExit(f"[ERRO] Banco nao encontrado em {db_path}. Rode primeiro: python banco/init_db.py")

    conn = sqlite3.connect(db_path)
    cur = conn.cursor()
    cur.execute("SELECT chave_externa FROM leads")
    existentes = {r[0] for r in cur.fetchall()}

    candidatos = []
    with open(csv_path, "r", encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            chave = (row.get("chave_externa") or row.get("cnpj") or "").strip()
            if not chave or chave in existentes:
                continue
            candidatos.append(row)
            if limite > 0 and len(candidatos) >= limite:
                break

    if not candidatos:
        print("Nenhum candidato novo para classificar (todos ja estao no banco).")
        conn.close()
        return

    print(f"Classificando {len(candidatos)} leads ({threads} threads)...")

    def _checar(row: dict) -> tuple[dict, dict]:
        res = verificar_site.verificar_empresa(
            row.get("nome_fantasia", ""),
            row.get("razao_social", ""),
        )
        return row, res

    revisao_rows = []
    fila_principal = 0
    lista_espera = 0
    descartados = 0

    with concurrent.futures.ThreadPoolExecutor(max_workers=threads) as ex:
        for idx, (row, res) in enumerate(ex.map(_checar, candidatos), start=1):
            chave = (row.get("chave_externa") or row.get("cnpj") or "").strip()
            cnpj = "".join(c for c in (row.get("cnpj") or chave) if c.isdigit())
            email = (row.get("email") or "").strip().lower()
            tel1 = (row.get("telefone1") or "").strip()

            defeitos = res.get("defeitos") or []
            url_ok = res.get("url") or ""
            confianca = res.get("confianca") or "media"

            if acompanhamento.esta_suprimido(conn, email, cnpj, tel1):
                destino = "descartado"
                descartados += 1
            elif not defeitos and url_ok:
                destino = "lista_espera"
                lista_espera += 1
            else:
                destino = "fila_principal"
                fila_principal += 1

            conn.execute(
                """
                INSERT OR IGNORE INTO leads (
                    chave_externa, cnpj, razao_social, nome_fantasia,
                    segmento, cnae_principal, cnae_descricao, porte,
                    data_inicio_atividade, uf, municipio, bairro, cep,
                    email, telefone1, telefone2,
                    origem, campanha, destino, diagnostico, evidencia,
                    url_encontrada, confianca
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'cnpj_receita', ?, ?, ?, ?, ?, ?)
                """,
                (
                    chave,
                    cnpj,
                    row.get("razao_social", ""),
                    row.get("nome_fantasia", ""),
                    row.get("segmento", ""),
                    row.get("cnae_principal", ""),
                    row.get("cnae_descricao", ""),
                    row.get("porte", ""),
                    row.get("data_inicio_atividade", ""),
                    row.get("uf", ""),
                    row.get("municipio", ""),
                    row.get("bairro", ""),
                    row.get("cep", ""),
                    email,
                    tel1,
                    row.get("telefone2", ""),
                    campanha,
                    destino,
                    json.dumps(defeitos, ensure_ascii=False),
                    json.dumps(res.get("evidencia") or {}, ensure_ascii=False),
                    url_ok,
                    confianca,
                ),
            )
            if idx % 20 == 0:
                conn.commit()

            if len(revisao_rows) < qtd_revisao and destino != "descartado":
                revisao_rows.append(
                    {
                        "chave_externa": chave,
                        "nome_fantasia": row.get("nome_fantasia", ""),
                        "municipio": row.get("municipio", ""),
                        "uf": row.get("uf", ""),
                        "email": email,
                        "destino": destino,
                        "url_encontrada": url_ok,
                        "defeitos": ", ".join(defeitos),
                        "revisao_ok": "",
                        "observacao": "",
                    }
                )
            print(f"  [{idx}/{len(candidatos)}] {row.get('nome_fantasia') or row.get('razao_social') or chave} -> {destino} {defeitos}")

    conn.commit()
    conn.close()

    if revisao_rows and saida_revisao:
        with open(saida_revisao, "w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(revisao_rows[0].keys()))
            w.writeheader()
            w.writerows(revisao_rows)
        print(f"[OK] Amostra de revisao manual salva em: {saida_revisao} ({len(revisao_rows)} leads)")

    print(
        f"[OK] Classificacao concluida: {fila_principal} fila_principal | "
        f"{lista_espera} lista_espera | {descartados} descartados."
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Classifica leads com verificar_site.py e grava no SQLite.")
    parser.add_argument("--csv", required=True, help="CSV de candidatos (gerado por coletar_cnpjs.py)")
    parser.add_argument("--db", default=acompanhamento.get_db_path(), help="Banco SQLite alvo")
    parser.add_argument("--campanha", default="padrao", help="Identificador da campanha/onda")
    parser.add_argument("--limite", type=int, default=100, help="Maximo de leads nesta rodada")
    parser.add_argument("--threads", type=int, default=4, help="Threads simultaneas (padrao: 4)")
    parser.add_argument("--revisao", type=int, default=20, help="Quantidade de leads para revisao manual")
    parser.add_argument("--saida-revisao", default="revisao_manual.csv", help="CSV de revisao manual")
    args = parser.parse_args()
    classificar_lote(args.csv, args.db, args.campanha, args.limite, args.threads, args.revisao, args.saida_revisao)


if __name__ == "__main__":
    main()
