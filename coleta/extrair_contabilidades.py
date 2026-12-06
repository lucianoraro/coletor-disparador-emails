#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Extrai o índice de contabilidades do dump de Estabelecimentos da Receita.

Por que existe: para saber se um telefone ou e-mail captado num lead é de contador, o
caminho determinístico é verificar se esse contato pertence a um estabelecimento com CNAE
de contabilidade (6920-6/01 e vizinhos). Isso não depende de buscador web — que bloqueia
IP de servidor — e não depende de sorte.

Memória: o dump de Empresas tem dezenas de milhões de linhas; carregar razão social num
dicionário derruba o processo. Aqui a primeira passada coleta as contabilidades e guarda
só o conjunto de raízes (CNPJ básico), e a segunda passada em Empresas filtra por esse
conjunto. Custo de memória proporcional ao número de contabilidades, não ao dump.

Saída: CSV com cnpj, razão social, nome fantasia, cnae, UF, município, telefones e e-mail.

Uso:
    python3 extrair_contabilidades.py \
        --estabelecimentos Estabelecimentos0.zip Estabelecimentos1.zip \
        --empresas Empresas0.zip Empresas1.zip \
        --municipios Municipios.zip \
        --saida contabilidades.csv
"""
from __future__ import annotations

import argparse
import csv
import io
import re
import sys
import zipfile
from typing import Iterator


CNAES_CONTABEIS = ("69206",)   # 6920-6/01 contabilidade, /02 auditoria, /03 perícia


def abrir_zip(caminho: str) -> Iterator[list[str]]:
    z = zipfile.ZipFile(caminho)
    entradas = [i for i in z.infolist() if not i.is_dir() and i.file_size > 0]
    if not entradas:
        raise ValueError("zip vazio")
    entrada = max(entradas, key=lambda i: i.file_size)
    return csv.reader(io.TextIOWrapper(z.open(entrada.filename), encoding="latin-1",
                                       errors="replace", newline=""), delimiter=";", quotechar='"')


def somente_digitos(s: str | None) -> str:
    return re.sub(r"\D", "", s or "")


def carregar_municipios(caminho: str | None) -> dict[str, str]:
    out: dict[str, str] = {}
    if not caminho:
        return out
    for row in abrir_zip(caminho):
        if len(row) >= 2 and row[0].strip().isdigit():
            out[row[0].strip()] = row[1].strip()
    return out


def coletar_estabelecimentos(caminhos: list[str]) -> tuple[list[list[str]], set[str]]:
    """Devolve as linhas de contabilidade (sem razão social) e as raízes vistas."""
    linhas: list[list[str]] = []
    raizes: set[str] = set()
    total = 0
    for caminho in caminhos:
        try:
            leitor = abrir_zip(caminho)
        except Exception as e:                          # noqa: BLE001
            print(f"!! {caminho}: {e}", file=sys.stderr)
            continue
        for row in leitor:
            if len(row) < 28:
                continue
            total += 1
            if not row[11].strip().startswith(CNAES_CONTABEIS):
                continue
            raiz = somente_digitos(row[0])
            cnpj = raiz + somente_digitos(row[1]) + somente_digitos(row[2])
            if len(cnpj) != 14:
                continue
            raizes.add(raiz)
            linhas.append([cnpj, raiz, "", row[4].strip(), row[11].strip(), row[19].strip(),
                           row[20].strip(), somente_digitos(row[21]), somente_digitos(row[22]),
                           somente_digitos(row[23]), somente_digitos(row[24]),
                           (row[27] or "").strip().lower()])
            if len(linhas) % 10000 == 0:
                print(f"· {total:,} linhas | {len(linhas):,} contabilidades", flush=True)
    print(f"estabelecimentos: {total:,} linhas | {len(linhas):,} contabilidades "
          f"| {len(raizes):,} raízes", flush=True)
    return linhas, raizes


def mapear_razoes(caminhos: list[str], raizes: set[str]) -> dict[str, str]:
    out: dict[str, str] = {}
    for caminho in caminhos:
        try:
            leitor = abrir_zip(caminho)
        except Exception as e:                          # noqa: BLE001
            print(f"!! {caminho}: {e}", file=sys.stderr)
            continue
        for row in leitor:
            if len(row) >= 2 and row[0].strip() in raizes:
                out[row[0].strip()] = row[1].strip()
        print(f"razões em {caminho}: {len(out):,} de {len(raizes):,} raízes", flush=True)
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--estabelecimentos", nargs="+", required=True)
    ap.add_argument("--empresas", nargs="*", default=[])
    ap.add_argument("--municipios", default=None)
    ap.add_argument("--saida", required=True)
    args = ap.parse_args()

    municipios = carregar_municipios(args.municipios)
    linhas, raizes = coletar_estabelecimentos(args.estabelecimentos)
    razoes = mapear_razoes(args.empresas, raizes)

    with open(args.saida, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["cnpj", "cnpj_basico", "razao_social", "nome_fantasia", "cnae", "uf",
                    "municipio", "municipio_codigo", "ddd1", "telefone1", "ddd2", "telefone2",
                    "email"])
        for cnpj, raiz, _, fantasia, cnae, uf, mun_cod, ddd1, tel1, ddd2, tel2, email in linhas:
            w.writerow([cnpj, raiz, razoes.get(raiz, ""), fantasia, cnae, uf,
                        municipios.get(mun_cod, mun_cod), mun_cod, ddd1, tel1, ddd2, tel2, email])
    print(f"gravado: {args.saida} ({len(linhas):,} contabilidades)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
