#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
exportar_crm.py - Gera a tabela de acompanhamento (CRM) em Excel a partir do SQLite.

Abas geradas em `banco/CRM_Prospeccao.xlsx`:
  1. CRM             - Lista completa de leads com etapa, toques, datas, proxima acao e resumo
  2. Acompanhamento  - Fila do dia: follow-ups vencidos, proximos 7 dias e respostas recebidas
  3. Resumo          - Indicadores consolidados do funil e taxas de conversao

Regra: o SQLite e a fonte da verdade; a planilha Excel e o espelho visual.
Se o arquivo estiver aberto no Excel, grava em `banco/CRM_Prospeccao_Atualizado.xlsx`.

Uso:
    python envio/exportar_crm.py
"""
from __future__ import annotations

import datetime
import os
import sqlite3
import sys

import openpyxl
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import acompanhamento

ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
OUT_PATH = os.path.join(ROOT_DIR, "banco", "CRM_Prospeccao.xlsx")
FALLBACK_PATH = os.path.join(ROOT_DIR, "banco", "CRM_Prospeccao_Atualizado.xlsx")

PROXIMA_ACAO = {
    "NOVO": "Enviar 1o contato",
    "CONTATO_FEITO": "Aguardar / Follow-up",
    "RESPONDIDO": "Responder e conduzir conversa",
    "REUNIAO": "Realizar reuniao / demo",
    "PROPOSTA": "Acompanhar proposta",
    "FECHADO": "Iniciar onboarding",
    "SEM_RETORNO": "Nutrir apos 30-60 dias",
    "PERDIDO": "Encerrado",
    "BOUNCE": "Buscar outro contato",
}

COR_HEADER = "1F2937"
COR_VERDE = "047857"
COR_AMBAR = "B45309"
COR_CINZA = "4B5563"
COR_VERMELHO = "B91C1C"

FONT_HEADER = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
FONT_TITULO = Font(name="Calibri", size=13, bold=True, color="111827")
FONT_BOLD = Font(name="Calibri", size=11, bold=True)


def _ajustar_larguras(ws, limite: int = 45) -> None:
    ws.freeze_panes = "A2"
    for col in ws.columns:
        if not col:
            continue
        max_len = max(len(str(c.value or "")) for c in col[:200])
        ws.column_dimensions[get_column_letter(col[0].column)].width = min(max(max_len + 3, 12), limite)


def _estilo_cabecalho(ws, num_cols: int, cor: str = COR_HEADER) -> None:
    fill = PatternFill(start_color=cor, end_color=cor, fill_type="solid")
    for c in range(1, num_cols + 1):
        cell = ws.cell(row=1, column=c)
        cell.font = FONT_HEADER
        cell.fill = fill
        cell.alignment = Alignment(horizontal="center", vertical="center")


def _fill_etapa(etapa: str):
    cor = {
        "FECHADO": COR_VERDE,
        "PROPOSTA": COR_VERDE,
        "REUNIAO": COR_VERDE,
        "RESPONDIDO": COR_VERDE,
        "CONTATO_FEITO": COR_AMBAR,
        "SEM_RETORNO": COR_CINZA,
        "BOUNCE": COR_VERMELHO,
        "PERDIDO": COR_VERMELHO,
    }.get(etapa or "")
    return PatternFill(start_color=cor, end_color=cor, fill_type="solid") if cor else None


def exportar(conn: sqlite3.Connection) -> str:
    cur = conn.cursor()
    cur.execute(
        """
        SELECT
            id, chave_externa, COALESCE(nome_fantasia, razao_social, ''),
            COALESCE(nome_contato, ''), COALESCE(segmento, ''),
            COALESCE(municipio, ''), COALESCE(uf, ''), COALESCE(prioridade, 'B'),
            COALESCE(email_disparado, email, ''), COALESCE(telefone1, ''),
            COALESCE(url_encontrada, site, ''), COALESCE(destino, ''),
            COALESCE(etapa, 'NOVO'), COALESCE(toques, 0),
            COALESCE(data_ultimo_contato, ''), COALESCE(proximo_followup, ''),
            COALESCE(data_resposta, ''), COALESCE(resumo_resposta, ''),
            COALESCE(proximo_passo, ''), COALESCE(origem, '')
        FROM leads
        ORDER BY
            CASE etapa
                WHEN 'RESPONDIDO' THEN 1
                WHEN 'REUNIAO' THEN 2
                WHEN 'PROPOSTA' THEN 3
                WHEN 'CONTATO_FEITO' THEN 4
                WHEN 'NOVO' THEN 5
                WHEN 'FECHADO' THEN 6
                WHEN 'SEM_RETORNO' THEN 7
                WHEN 'BOUNCE' THEN 8
                ELSE 9 END,
            proximo_followup ASC,
            id ASC
        """
    )
    rows = cur.fetchall()

    wb = openpyxl.Workbook()

    # --- Aba 1: CRM ---
    ws_crm = wb.active
    ws_crm.title = "CRM"
    headers = [
        "ID", "Chave / CNPJ", "Empresa", "Contato", "Segmento",
        "Municipio", "UF", "Prioridade", "E-mail", "Telefone",
        "Site", "Destino", "Etapa", "Toques", "Ultimo Contato",
        "Proximo Follow-up", "Proxima Acao", "Data Resposta", "Resumo / Notas", "Origem",
    ]
    ws_crm.append(headers)
    _estilo_cabecalho(ws_crm, len(headers), COR_HEADER)

    for r in rows:
        etapa = r[12]
        acao = r[18] or PROXIMA_ACAO.get(etapa, "")
        ws_crm.append(
            [
                r[0], r[1], r[2], r[3], r[4],
                r[5], r[6], r[7], r[8], r[9],
                r[10], r[11], acompanhamento.ETAPA_LABEL.get(etapa, etapa), r[13], r[14],
                r[15], acao, r[16], r[17], r[19],
            ]
        )
        fill = _fill_etapa(etapa)
        if fill:
            cell = ws_crm.cell(row=ws_crm.max_row, column=13)
            cell.fill = fill
            cell.font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")

    ws_crm.auto_filter.ref = ws_crm.dimensions
    _ajustar_larguras(ws_crm)

    # --- Aba 2: Acompanhamento (Hoje) ---
    ws_ac = wb.create_sheet("Acompanhamento")
    hoje_iso = acompanhamento.hoje().isoformat()
    em_7d = (acompanhamento.hoje() + datetime.timedelta(days=7)).isoformat()

    ws_ac.append(["FILA DE ACAO DO DIA", f"Gerado em {datetime.datetime.now().strftime('%d/%m/%Y %H:%M')}"])
    ws_ac["A1"].font = FONT_TITULO
    ws_ac.append([])

    ws_ac.append(["1) RESPOSTAS RECEBIDAS (ATENDER PRIMEIRO)"])
    ws_ac.cell(row=ws_ac.max_row, column=1).font = FONT_BOLD
    ws_ac.append(["Empresa", "UF", "E-mail", "Data Resposta", "Resumo"])
    for r in rows:
        if r[12] == "RESPONDIDO":
            ws_ac.append([r[2], r[6], r[8], r[16], r[17]])

    ws_ac.append([])
    ws_ac.append(["2) FOLLOW-UPS VENCIDOS ATE HOJE (" + hoje_iso + ")"])
    ws_ac.cell(row=ws_ac.max_row, column=1).font = FONT_BOLD
    ws_ac.append(["Empresa", "UF", "E-mail", "Toques", "Ultimo Contato", "Vencimento"])
    for r in rows:
        if r[12] == "CONTATO_FEITO" and r[15] and r[15] <= hoje_iso:
            ws_ac.append([r[2], r[6], r[8], r[13], r[14], r[15]])

    ws_ac.append([])
    ws_ac.append(["3) PROXIMOS FOLLOW-UPS (7 DIAS)"])
    ws_ac.cell(row=ws_ac.max_row, column=1).font = FONT_BOLD
    ws_ac.append(["Empresa", "UF", "E-mail", "Toques", "Data Programada"])
    for r in rows:
        if r[12] == "CONTATO_FEITO" and r[15] and hoje_iso < r[15] <= em_7d:
            ws_ac.append([r[2], r[6], r[8], r[13], r[15]])

    _ajustar_larguras(ws_ac)

    # --- Aba 3: Resumo ---
    ws_res = wb.create_sheet("Resumo")
    ws_res.append(["INDICADORES DO FUNIL", datetime.datetime.now().strftime("%d/%m/%Y %H:%M")])
    ws_res["A1"].font = FONT_TITULO
    ws_res.append([])
    ws_res.append(["Etapa", "Quantidade"])
    _estilo_cabecalho(ws_res, 2, COR_VERDE)

    contagem: dict[str, int] = {}
    for r in rows:
        contagem[r[12]] = contagem.get(r[12], 0) + 1

    for etapa in acompanhamento.ETAPAS:
        ws_res.append([acompanhamento.ETAPA_LABEL[etapa], contagem.get(etapa, 0)])

    total = len(rows)
    tocados = sum(1 for r in rows if r[13] >= 1)
    respondidos = sum(1 for r in rows if r[12] in ("RESPONDIDO", "REUNIAO", "PROPOSTA", "FECHADO"))
    bounces = contagem.get("BOUNCE", 0)
    taxa_resp = (respondidos / tocados * 100) if tocados else 0.0
    taxa_bounce = (bounces / tocados * 100) if tocados else 0.0

    ws_res.append([])
    ws_res.append(["Total na base", total])
    ws_res.append(["Leads tocados (1+ envio)", tocados])
    ws_res.append(["Taxa de resposta (%)", round(taxa_resp, 2)])
    ws_res.append(["Taxa de bounce (%)", round(taxa_bounce, 2)])
    _ajustar_larguras(ws_res)

    try:
        wb.save(OUT_PATH)
        return OUT_PATH
    except PermissionError:
        wb.save(FALLBACK_PATH)
        return FALLBACK_PATH


def main() -> None:
    db = acompanhamento.get_db_path()
    if not os.path.exists(db):
        print(f"[ERRO] Banco nao encontrado em {db}. Rode primeiro: python banco/init_db.py")
        return
    conn = sqlite3.connect(db)
    try:
        destino = exportar(conn)
        print(f"[OK] Tabela de acompanhamento exportada em: {destino}")
    finally:
        conn.close()


if __name__ == "__main__":
    main()
