#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
coletar_cnpjs.py - Coleta empresas a partir dos Dados Abertos do CNPJ (Receita Federal).

Le os arquivos ZIP oficiais da Receita Federal em streaming (sem estourar RAM) e gera
um CSV de candidatos filtrados por:
- situacao cadastral ativa
- inicio de atividade nos ultimos N dias (--dias)
- natureza juridica empresarial
- divisoes de CNAE do seu mercado (--cnaes)
- UF opcional (--uf)
- presenca de telefone ou e-mail

Fonte oficial dos arquivos:
    https://arquivos.receitafederal.gov.br/dados/cnpj/dados_abertos_cnpj/

Uso:
    python coleta/coletar_cnpjs.py --dir dados/2026-11 --dias 60 --cnaes 47,56,86 --saida candidatos.csv --limite 500
"""
from __future__ import annotations

import argparse
import csv
import io
import os
import re
import zipfile
from datetime import date, timedelta

# Padrao inicial (comercio, alimentacao, saude, servicos). Altere via --cnaes conforme seu mercado.
DIVISOES_CNAE_PADRAO = {"45", "47", "55", "56", "75", "85", "86", "93", "96"}

# Naturezas juridicas empresariais (2xx)
NATUREZAS_EMPRESA = ("206", "230", "213", "214", "223", "224", "225", "226", "228", "229")


def abrir_csv_do_zip(caminho_zip: str):
    z = zipfile.ZipFile(caminho_zip)
    entradas = [i for i in z.infolist() if not i.is_dir() and i.file_size > 0]
    if not entradas:
        raise SystemExit(f"ZIP vazio: {caminho_zip}")
    entrada = max(entradas, key=lambda i: i.file_size)
    fluxo = io.TextIOWrapper(z.open(entrada.filename), encoding="latin-1", errors="replace", newline="")
    return csv.reader(fluxo, delimiter=";", quotechar='"')


def carregar_mapa(caminho_zip: str, pattern_chave: str) -> dict[str, str]:
    if not os.path.exists(caminho_zip):
        return {}
    out = {}
    rx = re.compile(pattern_chave)
    for row in abrir_csv_do_zip(caminho_zip):
        if len(row) >= 2 and rx.match(row[0].strip()):
            out[row[0].strip()] = row[1].strip()
    return out


def iso(data: str) -> str:
    d = (data or "").strip()
    return f"{d[:4]}-{d[4:6]}-{d[6:8]}" if len(d) == 8 and d.isdigit() else d


def empresas_por_basico(caminho_zip: str, basicos: set[str]) -> dict[str, dict]:
    out = {}
    for row in abrir_csv_do_zip(caminho_zip):
        if len(row) < 6:
            continue
        basico = row[0].strip()
        if basico not in basicos:
            continue
        out[basico] = {
            "razao_social": row[1].strip(),
            "natureza": row[2].strip(),
            "capital_social": row[4].strip().replace(",", ".") if len(row) > 4 else "",
            "porte": row[5].strip() if len(row) > 5 else "",
        }
    return out


def coletar(dir_dados: str, dias: int, divisoes: set[str], uf_filtro: str, limite: int) -> list[dict]:
    corte = (date.today() - timedelta(days=dias)).isoformat() if dias > 0 else "0000-00-00"
    cnaes = carregar_mapa(os.path.join(dir_dados, "Cnaes.zip"), r"^\d{7}$")
    municipios = carregar_mapa(os.path.join(dir_dados, "Municipios.zip"), r"^\d{4,5}$")

    zips_estab = sorted(f for f in os.listdir(dir_dados) if f.startswith("Estabelecimentos") and f.endswith(".zip"))
    if not zips_estab:
        raise SystemExit(f"Nenhum Estabelecimentos*.zip encontrado em {dir_dados}")

    candidatos_estab = []
    basicos: set[str] = set()

    for nome_zip in zips_estab:
        caminho = os.path.join(dir_dados, nome_zip)
        print(f"Lendo {nome_zip}...")
        for row in abrir_csv_do_zip(caminho):
            if len(row) < 28:
                continue
            situacao = row[5].strip()
            if situacao != "02":  # 02 = ATIVA
                continue
            inicio = iso(row[10])
            if inicio < corte:
                continue
            cnae = row[11].strip()
            if divisoes and cnae[:2] not in divisoes:
                continue
            uf = row[19].strip().upper()
            if uf_filtro and uf != uf_filtro:
                continue

            ddd1, tel1 = row[21].strip(), row[22].strip()
            ddd2, tel2 = row[23].strip(), row[24].strip()
            email = row[27].strip().lower()
            if not email and not (ddd1 and tel1) and not (ddd2 and tel2):
                continue

            basico = row[0].strip()
            cnpj = f"{basico}{row[1].strip()}{row[2].strip()}"
            basicos.add(basico)
            candidatos_estab.append(
                {
                    "chave_externa": cnpj,
                    "cnpj": cnpj,
                    "cnpj_basico": basico,
                    "nome_fantasia": row[4].strip(),
                    "data_inicio_atividade": inicio,
                    "cnae_principal": cnae,
                    "cnae_descricao": cnaes.get(cnae, ""),
                    "segmento": cnaes.get(cnae, "")[:80],
                    "bairro": row[17].strip(),
                    "cep": row[18].strip(),
                    "uf": uf,
                    "municipio": municipios.get(row[20].strip(), row[20].strip()),
                    "telefone1": f"{ddd1}{tel1}" if ddd1 and tel1 else "",
                    "telefone2": f"{ddd2}{tel2}" if ddd2 and tel2 else "",
                    "email": email,
                }
            )
            if limite > 0 and len(candidatos_estab) >= limite * 2:
                break
        if limite > 0 and len(candidatos_estab) >= limite * 2:
            break

    # Cruza com Empresas*.zip para pegar razao social e natureza juridica
    empresas: dict[str, dict] = {}
    zips_emp = sorted(f for f in os.listdir(dir_dados) if f.startswith("Empresas") and f.endswith(".zip"))
    for nome_zip in zips_emp:
        print(f"Cruzando razoes sociais em {nome_zip}...")
        empresas.update(empresas_por_basico(os.path.join(dir_dados, nome_zip), basicos))

    saida = []
    for item in candidatos_estab:
        emp = empresas.get(item["cnpj_basico"], {})
        nat = emp.get("natureza", "")
        if nat and not nat.startswith(NATUREZAS_EMPRESA):
            continue
        item["razao_social"] = emp.get("razao_social", "")
        item["porte"] = emp.get("porte", "")
        saida.append(item)
        if limite > 0 and len(saida) >= limite:
            break
    return saida


def main() -> None:
    parser = argparse.ArgumentParser(description="Coleta empresas dos Dados Abertos do CNPJ (Receita Federal).")
    parser.add_argument("--dir", required=True, help="Pasta com os ZIPs baixados da Receita Federal")
    parser.add_argument("--dias", type=int, default=60, help="Inicio de atividade nos ultimos N dias (0 = sem filtro)")
    parser.add_argument("--cnaes", default="", help="Divisoes de CNAE separadas por virgula (ex: 47,56,86)")
    parser.add_argument("--uf", default="", help="Filtrar por UF (ex: SC, SP)")
    parser.add_argument("--limite", type=int, default=500, help="Limite maximo de empresas (padrao: 500)")
    parser.add_argument("--saida", default="candidatos.csv", help="Arquivo CSV de saida")
    args = parser.parse_args()

    divisoes = {c.strip() for c in args.cnaes.split(",") if c.strip()} if args.cnaes else DIVISOES_CNAE_PADRAO
    registros = coletar(args.dir, args.dias, divisoes, args.uf.upper().strip(), args.limite)
    if not registros:
        print("Nenhuma empresa encontrada para os filtros informados.")
        return

    campos = [
        "chave_externa", "cnpj", "razao_social", "nome_fantasia", "segmento",
        "cnae_principal", "cnae_descricao", "porte", "data_inicio_atividade",
        "uf", "municipio", "bairro", "cep", "telefone1", "telefone2", "email",
    ]
    with open(args.saida, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=campos, extrasaction="ignore")
        w.writeheader()
        w.writerows(registros)
    print(f"[OK] {len(registros)} empresas salvas em: {args.saida}")


if __name__ == "__main__":
    main()
