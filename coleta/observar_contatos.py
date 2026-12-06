#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Observatório de contatos — identifica quem realmente está atrás de um e-mail ou telefone.

O problema que este módulo resolve: empresa recém-aberta no cadastro da Receita costuma
declarar o contato do **contador**, não o próprio. Enviar a oferta para esse
endereço é entregar o e-mail a um terceiro — que recebe a mesma mensagem de dezenas de
"clientes" seus — e deixar o lead real sem canal. Pior: endereços de preenchimento
obrigatório (`naotem@gmail.com`, `email@email.com`) queimam reputação de domínio.

Como a classificação funciona, em ordem de força da evidência:

  1. VÍNCULO DIRETO — o contato é o mesmo de um estabelecimento com CNAE de contabilidade
     no dump da Receita (`--contabilidades`). Não é inferência: é o mesmo número/endereço
     declarado por uma contabilidade registrada.
  2. DOMÍNIO — domínio com termo contábil (`contabilidade`, `contab`, `assessoriacont`) ou
     plataforma de abertura de CNPJ (Contabilizei, MaisMei, AmigoTech, AccountTech...).
  3. CONCENTRAÇÃO — o mesmo contato em N empresas de CNAE ou município diferentes. É o
     sinal que sobrevive quando o contador usa Gmail e não tem domínio próprio.
  4. PLACEHOLDER — parte local genérica (`contato`, `email`, `naotem`, `gmail`) repetida em
     várias empresas: campo preenchido só para passar na validação.

Classe do contato: `proprio` | `contador` | `central` | `placeholder` | `duvida`.
  · `proprio`     → pode receber a oferta da linha.
  · `contador`    → vai para a fila de afiliados (`parceiros`), nunca recebe oferta de site
                    como se fosse a empresa.
  · `central`     → contato compartilhado que não se provou contábil (rede, franquia,
                    plataforma de saúde): não é canal da unidade.
  · `placeholder` → não enviar em nenhuma hipótese.
  · `duvida`      → duas empresas com o mesmo contato e nenhum sinal: revisão humana.

Uso:
    # 1) uma vez por competência: registra o universo e avalia
    python3 observar_contatos.py --csv ../../../../candidatos.csv \
        --contabilidades contabilidades_fatia0.csv --db ../banco/prospeccao.db

    # 2) só o relatório do que já está no banco
    python3 observar_contatos.py --db ../banco/prospeccao.db --relatorio
"""

from __future__ import annotations

import argparse
import collections
import csv
import json
import os
import re
import sqlite3
import sys
import time

csv.field_size_limit(10 ** 9)

# --------------------------------------------------------------------------- #
# Normalização
# --------------------------------------------------------------------------- #

RE_NAO_DIGITO = re.compile(r"\D")

# Domínios de plataformas que abrem CNPJ para o cliente (não é escritório local, é
# fornecedor de abertura — o contato é do fornecedor, o cliente final está por trás).
PLATAFORMAS_ABERTURA = {
    "maismei.com.br", "contabilizei.com.br", "amigotech.com.br", "accounttech.com.br",
    "medcontabil.com.br", "fordoctor.com.br", "contmatic.com.br", "alterdata.com.br",
    "dominioweb.com.br", "sinaxyscontabilidade.com", "acantomed.com.br",
    "contaagil.com", "contax.com.br", "sage.com.br", "totvs.com.br",
}

# Termo contábil no domínio: pega escritório local com domínio próprio.
RE_DOMINIO_CONTABIL = re.compile(
    r"contab|contador|contabil|assessoriacont|escritoriocont|contax|folhacontabil", re.I)

# Parte local genérica: nome de caixa, não de pessoa. Repetida, é placeholder.
LOCAIS_GENERICOS = {
    "contato", "contatos", "email", "email1", "e-mail", "naotem", "nao_tem", "gmail",
    "comercio", "comercial", "administrativo", "adm", "financeiro", "sac", "suporte",
    "empresa", "minhaempresa", "cnpj", "meucnpj", "cadastro", "societario", "legalizacao",
    "abertura", "registro", "contabilidade", "celular", "telefone", "whatsapp", "geral",
    "atendimento", "vendas", "info", "teste", "teste123", "abc", "empresa1",
}

DOMINIOS_PESSOAIS = {
    "gmail.com", "hotmail.com", "outlook.com", "yahoo.com", "yahoo.com.br", "icloud.com",
    "bol.com.br", "uol.com.br", "terra.com.br", "live.com", "msn.com", "ig.com.br",
    "globomail.com", "oi.com.br", "zipmail.com.br", "homail.com", "hotmail.com.br",
    "r7.com", "aol.com", "protonmail.com", "gmail.com.br",
}

# Domínios que são eles próprios o placeholder (`contato@contato.com.br`, `email@email.com`).
DOMINIOS_PLACEHOLDER = {
    "contato.com.br", "contato.com", "email.com", "email.com.br", "naotem.com.br",
    "teste.com.br", "exemplo.com", "exemplo.com.br", "dominio.com.br", "site.com.br",
    "empresa.com.br", "cnpj.com.br",
}

TELS_LIXO = {
    "0", "00", "0000000", "00000000", "000000000", "1111111", "11111111", "111111111",
    "1111111111", "1234567", "12345678", "123456789", "1234567890", "12345678901",
    "9999999", "99999999", "999999999", "9999999999", "88888888", "888888888",
    "55555555", "44444444", "33333333", "22222222", "77777777", "66666666",
}


def normalizar_email(e: str | None) -> str | None:
    e = (e or "").strip().lower()
    if "@" not in e or len(e) < 6 or " " in e:
        return None
    local, _, dominio = e.rpartition("@")
    if not local or "." not in dominio:
        return None
    return e


def normalizar_telefone(ddd: str | None, numero: str | None) -> str | None:
    """Devolve `DDDNNNNNNNNN` (só dígitos) ou None se o número é lixo/ inválido."""
    d = RE_NAO_DIGITO.sub("", ddd or "").lstrip("0")
    n = RE_NAO_DIGITO.sub("", numero or "")
    if len(d) > 2:                       # alguns registros trazem 0 + DDD
        d = d[-2:]
    if not d or len(d) != 2 or not n:
        return None
    if len(n) < 8 or len(n) > 9:
        return None
    if n in TELS_LIXO or len(set(n)) <= 2:
        return None
    if d in ("00", "01", "02", "03", "04", "05", "06", "07", "08", "09"):
        return None
    return d + n


def dominio_de(email: str) -> str:
    return email.rpartition("@")[2].lower()


# --------------------------------------------------------------------------- #
# Índice de contabilidades (CNAE 6920-6/*) extraído do dump da Receita
# --------------------------------------------------------------------------- #

def carregar_contabilidades(caminhos: list[str]) -> dict[str, dict]:
    """Devolve {"tipo:valor": {"cnpj":..., "nome":..., "fonte":...}} para e-mail e telefone."""
    indice: dict[str, dict] = {}
    for caminho in caminhos:
        if not caminho or not os.path.exists(caminho):
            continue
        with open(caminho, encoding="utf-8", newline="") as f:
            for row in csv.DictReader(f):
                cnpj = (row.get("cnpj") or "").strip()
                if len(cnpj) != 14:
                    continue
                ref = {"cnpj": cnpj,
                       "nome": (row.get("nome_fantasia") or "").strip() or
                               (row.get("razao_social") or "").strip(),
                       "municipio": (row.get("municipio") or "").strip(),
                       "uf": (row.get("uf") or "").strip()}
                e = normalizar_email(row.get("email"))
                if e:
                    indice.setdefault(f"email:{e}", ref)
                for ddd, tel in ((row.get("ddd1"), row.get("telefone1")),
                                 (row.get("ddd2"), row.get("telefone2"))):
                    t = normalizar_telefone(ddd, tel)
                    if t:
                        indice.setdefault(f"telefone:{t}", ref)
    return indice


# --------------------------------------------------------------------------- #
# Universo: registro dos vínculos contato ↔ CNPJ
# --------------------------------------------------------------------------- #

class Universo:
    """Agrega, em memória, quantas empresas compartilham cada e-mail/telefone.

    `historico` vem de `contato_vinculos` (o que já foi visto em competências anteriores).
    A avaliação usa o MAIOR entre o lote atual e o histórico: sem isso, no mês em que a
    coleta é só a janela de 60 dias, o contador de dez clientes volta a parecer contato
    próprio e o lead recebe oferta no endereço do contador.
    """

    def __init__(self) -> None:
        self.email: dict[str, set[str]] = collections.defaultdict(set)
        self.tel: dict[str, set[str]] = collections.defaultdict(set)
        self.perfil: dict[str, dict[str, set]] = {}   # "tipo:valor" -> {divisao, municipio, cnpj}
        self.meta: dict[str, tuple[str, str]] = {}    # cnpj -> (cnae, municipio)
        self.historico: dict[str, tuple[int, int, int]] = {}   # chave -> (n, div, mun)

    def _perfil(self, chave: str) -> dict[str, set]:
        p = self.perfil.get(chave)
        if p is None:
            p = self.perfil[chave] = {"divisao": set(), "municipio": set(), "cnpj": set(),
                                      "cnae": set()}
        return p

    def add(self, cnpj: str, email: str | None, telefones: list[str],
            cnae: str, municipio: str) -> None:
        div = (cnae or "")[:2]
        mun = (municipio or "").strip().upper()
        self.meta[cnpj] = (cnae or "", mun)
        if email:
            self.email[email].add(cnpj)
            p = self._perfil(f"email:{email}")
            p["divisao"].add(div); p["municipio"].add(mun); p["cnpj"].add(cnpj)
            p["cnae"].add((cnae or "")[:5])
        for t in telefones:
            self.tel[t].add(cnpj)
            p = self._perfil(f"telefone:{t}")
            p["divisao"].add(div); p["municipio"].add(mun); p["cnpj"].add(cnpj)
            p["cnae"].add((cnae or "")[:5])

    def tamanho(self, tipo: str, valor: str) -> int:
        return len(self.email[valor]) if tipo == "email" else len(self.tel[valor])

    def contagens(self, tipo: str, valor: str) -> tuple[int, int, int]:
        """(empresas, divisões de CNAE, municípios) — o maior entre lote atual e histórico."""
        p = self.perfil.get(f"{tipo}:{valor}", {})
        h = self.historico.get(f"{tipo}:{valor}", (0, 0, 0))
        return (max(len(p.get("cnpj", ())), h[0]),
                max(len(p.get("divisao", ())), h[1]),
                max(len(p.get("municipio", ())), h[2]))


# --------------------------------------------------------------------------- #
# Classificação de um contato
# --------------------------------------------------------------------------- #

def classificar_email(valor: str, universo: Universo, contabilidades: dict) -> tuple[str, str, dict]:
    """Devolve (classe, motivo, extras)."""
    dominio = dominio_de(valor)
    local = valor.rpartition("@")[0]
    base_local = re.sub(r"[._-]?\d{1,6}$", "", local)
    n, div, mun = universo.contagens("email", valor)

    # 1) Caixa genérica em domínio pessoal ou em domínio que é ele próprio um placeholder
    #    (`contato@contato.com.br`, `email@email.com`, `naotem@gmail.com`). Vem antes de tudo
    #    porque nem contabilidade real que usa esse endereço é contatável — e mandar oferta
    #    para ela volta como bounce e suja a reputação do domínio de envio.
    if base_local in LOCAIS_GENERICOS and (dominio in DOMINIOS_PESSOAIS or
                                           dominio in DOMINIOS_PLACEHOLDER):
        return "placeholder", "caixa_generica", {"ocorrencias": n or 1}

    # 2) Plataforma que abre CNPJ para o cliente: o contato é do fornecedor.
    if dominio in PLATAFORMAS_ABERTURA:
        return "contador", "plataforma_de_abertura", {"contador_dominio": dominio}

    # 3) Domínio contábil — escritório local com domínio próprio.
    if RE_DOMINIO_CONTABIL.search(dominio):
        return "contador", "dominio_contabil", {"contador_dominio": dominio}

    # 4) O endereço é o mesmo declarado por uma contabilidade registrada (CNAE 6920-6/*).
    ref = contabilidades.get(f"email:{valor}")
    if ref:
        return "contador", "vinculo_cnae_contabil", {"contador_cnpj": ref["cnpj"],
                                                    "contador_nome": ref.get("nome")}

    # 5) Concentração: o mesmo endereço em N empresas que não são a mesma empresa.
    if n >= 3 and (div >= 2 or mun >= 2):
        return "contador", "concentracao", {"ocorrencias": n, "divisoes": div, "municipios": mun}
    if n >= 10:
        return "contador", "concentracao_alta", {"ocorrencias": n}
    if n == 2:
        return "duvida", "duas_empresas", {"ocorrencias": n}
    return "proprio", "sem_indicio", {"ocorrencias": n or 1}


def classificar_telefone(valor: str, universo: Universo, contabilidades: dict) -> tuple[str, str, dict]:
    ref = contabilidades.get(f"telefone:{valor}")
    if ref:
        return "contador", "vinculo_cnae_contabil", {"contador_cnpj": ref["cnpj"],
                                                    "contador_nome": ref.get("nome")}
    n, div, mun = universo.contagens("telefone", valor)
    if n >= 10:
        return "central", "concentracao_alta", {"ocorrencias": n}
    if n >= 3 and (div >= 2 or mun >= 2):
        return "central", "concentracao", {"ocorrencias": n, "divisoes": div, "municipios": mun}
    if n == 2:
        return "duvida", "duas_empresas", {"ocorrencias": n}
    return "proprio", "sem_indicio", {"ocorrencias": n or 1}


# --------------------------------------------------------------------------- #
# Banco
# --------------------------------------------------------------------------- #

DDL_OBSERVATORIO = """
CREATE TABLE IF NOT EXISTS contato_vinculos (
    valor      TEXT NOT NULL,
    tipo       TEXT NOT NULL,              -- email | telefone
    cnpj       TEXT NOT NULL,
    cnae       TEXT,
    municipio  TEXT,
    visto_em   TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    PRIMARY KEY (valor, tipo, cnpj)
);
CREATE INDEX IF NOT EXISTS idx_vinculos_busca ON contato_vinculos (tipo, valor);

CREATE TABLE IF NOT EXISTS contato_avaliacao (
    valor         TEXT NOT NULL,
    tipo          TEXT NOT NULL,           -- email | telefone
    classe        TEXT NOT NULL,           -- proprio | contador | central | placeholder | duvida
    motivo        TEXT,
    ocorrencias   INTEGER NOT NULL DEFAULT 1,
    divisoes      INTEGER,
    municipios    INTEGER,
    contador_cnpj TEXT,
    evidencia     TEXT,                    -- JSON
    avaliado_em   TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    PRIMARY KEY (valor, tipo)
);
CREATE INDEX IF NOT EXISTS idx_avaliacao_classe ON contato_avaliacao (classe);
"""

COLUNAS_LEAD = [
    ("email_classe", "TEXT"), ("telefone1_classe", "TEXT"), ("telefone2_classe", "TEXT"),
    ("canal_preferido", "TEXT"), ("contador_cnpj", "TEXT"),
]
COLUNAS_PARCEIRO = [
    ("chave", "TEXT"), ("tipo_contato", "TEXT"), ("fonte_deteccao", "TEXT"),
    ("empresas_vinculadas", "INTEGER"), ("confianca", "TEXT"), ("detectado_em", "TEXT"),
]


def garantir_colunas(con: sqlite3.Connection) -> None:
    """Garante tabelas/colunas do observatório. Prefere o schema oficial da linha para não
    criar divergência entre o DDL daqui e o `banco/schema.sql` (view `fila_afiliados`)."""
    banco_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "banco")
    if banco_dir not in sys.path:
        sys.path.insert(0, banco_dir)
    try:
        from init_db import aplicar_schema          # noqa: PLC0415
        aplicar_schema(con)
        return
    except Exception:                                # noqa: BLE001
        pass
    con.executescript(DDL_OBSERVATORIO)
    for tabela, colunas in (("leads", COLUNAS_LEAD), ("parceiros", COLUNAS_PARCEIRO)):
        existentes = {r[1] for r in con.execute(f"PRAGMA table_info({tabela})")}
        if not existentes:
            continue
        for nome, tipo in colunas:
            if nome not in existentes:
                con.execute(f"ALTER TABLE {tabela} ADD COLUMN {nome} {tipo}")
    con.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_parceiros_chave ON parceiros (chave)")
    con.commit()


def gravar_avaliacao(con: sqlite3.Connection, tipo: str, valor: str, classe: str,
                     motivo: str, extras: dict, universo: Universo,
                     contabilidades: dict) -> None:
    p = universo.perfil.get(f"{tipo}:{valor}", {})
    n, div, mun = universo.contagens(tipo, valor)
    evidencia = {
        "amostra_cnpjs": sorted(p.get("cnpj", []))[:5],
        "cnaes": sorted(p.get("cnae", []))[:10],
        **extras,
    }
    con.execute("""
        INSERT INTO contato_avaliacao (valor, tipo, classe, motivo, ocorrencias, divisoes,
                                       municipios, contador_cnpj, evidencia, avaliado_em)
        VALUES (?,?,?,?,?,?,?,?,?, datetime('now','localtime'))
        ON CONFLICT(valor, tipo) DO UPDATE SET
            classe=excluded.classe, motivo=excluded.motivo, ocorrencias=excluded.ocorrencias,
            divisoes=excluded.divisoes, municipios=excluded.municipios,
            contador_cnpj=excluded.contador_cnpj, evidencia=excluded.evidencia,
            avaliado_em=datetime('now','localtime')
    """, (valor, tipo, classe, motivo, n, div or None, mun or None,
          extras.get("contador_cnpj"), json.dumps(evidencia, ensure_ascii=False)))

    # Contador identificado → fila de afiliados. Uma linha por CNPJ de contabilidade:
    # e-mail e telefone do mesmo escritório se completam em vez de criar dois parceiros.
    # Plataforma de abertura de CNPJ (Contabilizei, MaisMei…) fica FORA da fila: não indica
    # cliente, vende o mesmo serviço. Ela continua marcada como `contador` para não receber
    # oferta de site como se fosse a empresa.
    if classe == "contador" and motivo != "plataforma_de_abertura":
        cnpj_contador = extras.get("contador_cnpj")
        confianca = "alta" if motivo.startswith("vinculo") else "media"
        nome = extras.get("contador_nome") or None
        email_parceiro = valor if tipo == "email" else None
        tel_parceiro = valor if tipo == "telefone" else None
        chave = f"cnpj:{cnpj_contador}" if cnpj_contador else f"{tipo}:{valor}"
        obs = f"detectado em {tipo} compartilhado por {n} empresas ({motivo})"
        existente = con.execute(
            "SELECT id FROM parceiros WHERE chave=? OR (cnpj IS NOT NULL AND cnpj=?) LIMIT 1",
            (chave, cnpj_contador)).fetchone()
        if existente:
            con.execute("""
                UPDATE parceiros SET
                    empresas_vinculadas = MAX(COALESCE(empresas_vinculadas,0), ?),
                    email = COALESCE(NULLIF(email,''), ?),
                    telefone = COALESCE(NULLIF(telefone,''), ?),
                    confianca = CASE WHEN confianca='alta' THEN confianca ELSE ? END
                WHERE id = ?
            """, (n, email_parceiro, tel_parceiro, confianca, existente[0]))
        else:
            con.execute("""
                INSERT INTO parceiros (cnpj, nome, email, telefone, situacao, chave, tipo_contato,
                                       fonte_deteccao, empresas_vinculadas, confianca, detectado_em,
                                       observacao)
                VALUES (?,?,?,?, 'nao_conferido', ?,?,?,?,?, datetime('now','localtime'), ?)
            """, (cnpj_contador, nome, email_parceiro, tel_parceiro, chave, tipo, motivo,
                  n, confianca, obs))


def registrar_vinculos(con: sqlite3.Connection, universo: Universo) -> int:
    """Grava o fato bruto contato ↔ CNPJ. É o que faz a concentração sobreviver entre
    competências: mês que vem a coleta é só a janela de 60 dias, e sem este registro o
    contador de dez clientes voltaria a parecer contato próprio."""
    lote = []
    total = 0
    for tipo, mapa in (("email", universo.email), ("telefone", universo.tel)):
        for valor, cnpjs in mapa.items():
            for cnpj in cnpjs:
                cnae, mun = universo.meta.get(cnpj, ("", ""))
                lote.append((valor, tipo, cnpj, cnae, mun))
            if len(lote) >= 20000:
                con.executemany("""INSERT OR IGNORE INTO contato_vinculos
                                   (valor, tipo, cnpj, cnae, municipio) VALUES (?,?,?,?,?)""", lote)
                total += len(lote)
                lote.clear()
    if lote:
        con.executemany("""INSERT OR IGNORE INTO contato_vinculos
                           (valor, tipo, cnpj, cnae, municipio) VALUES (?,?,?,?,?)""", lote)
        total += len(lote)
    con.commit()
    return total


def carregar_historico(con: sqlite3.Connection) -> dict[str, tuple[int, int, int]]:
    """(empresas, divisões de CNAE, municípios) por contato, de tudo que já foi visto."""
    out: dict[str, tuple[int, int, int]] = {}
    for valor, tipo, n, div, mun in con.execute("""
            SELECT valor, tipo, COUNT(DISTINCT cnpj), COUNT(DISTINCT substr(cnae,1,2)),
                   COUNT(DISTINCT municipio)
            FROM contato_vinculos GROUP BY valor, tipo"""):
        out[f"{tipo}:{valor}"] = (n, div, mun)
    return out


def reprocessar_leads(con: sqlite3.Connection, universo: Universo,
                      contabilidades: dict) -> dict:
    """Aplica a classe em cada lead e define o canal."""
    contagem = collections.Counter()
    linhas = con.execute("SELECT id, cnpj, email, ddd1, telefone1, ddd2, telefone2 FROM leads").fetchall()
    for lead_id, cnpj, email, ddd1, tel1, ddd2, tel2 in linhas:
        e = normalizar_email(email)
        t1 = normalizar_telefone(ddd1, tel1)
        t2 = normalizar_telefone(ddd2, tel2)

        e_classe = motivo_e = None
        contador_cnpj = None
        if e:
            e_classe, motivo_e, extras = classificar_email(e, universo, contabilidades)
            contador_cnpj = extras.get("contador_cnpj")
        classes_tel = []
        for t in (t1, t2):
            if not t:
                classes_tel.append(None)
                continue
            classe, motivo, extras = classificar_telefone(t, universo, contabilidades)
            classes_tel.append((classe, motivo, t, extras))
            contador_cnpj = contador_cnpj or extras.get("contador_cnpj")

        tel_util = next((c for c in classes_tel if c and c[0] in ("proprio", "duvida")), None)
        if e_classe == "proprio":
            canal = "email"
        elif tel_util:
            canal = "whatsapp"
        elif t1 or t2:
            canal = "nenhum_contato_proprio"
        else:
            canal = "sem_contato"

        con.execute("""
            UPDATE leads SET email_classe=?, telefone1_classe=?, telefone2_classe=?,
                            canal_preferido=?, contador_cnpj=COALESCE(?, contador_cnpj),
                            atualizado_em=datetime('now','localtime')
            WHERE id=?
        """, (e_classe,
              classes_tel[0][0] if classes_tel and classes_tel[0] else None,
              classes_tel[1][0] if len(classes_tel) > 1 and classes_tel[1] else None,
              canal, contador_cnpj, lead_id))
        contagem[canal] += 1
        contagem[f"email:{e_classe or 'vazio'}"] += 1
        for c in classes_tel:
            contagem[f"telefone:{(c[0] if c else 'vazio')}"] += 1
    con.commit()
    return contagem


# --------------------------------------------------------------------------- #
# Relatório
# --------------------------------------------------------------------------- #

def relatorio(con: sqlite3.Connection) -> None:
    print("== canal preferido entre os leads ==")
    for canal, n in con.execute("SELECT canal_preferido, COUNT(*) FROM leads "
                                "GROUP BY canal_preferido ORDER BY 2 DESC"):
        print(f"  {str(canal):22} {n:>8,}")
    print("\n== classe do e-mail ==")
    for c, n in con.execute("SELECT COALESCE(email_classe,'(nao avaliado)'), COUNT(*) FROM leads "
                            "GROUP BY 1 ORDER BY 2 DESC"):
        print(f"  {c:22} {n:>8,}")
    print("\n== classe do telefone 1 ==")
    for c, n in con.execute("SELECT COALESCE(telefone1_classe,'(nao avaliado)'), COUNT(*) FROM leads "
                            "GROUP BY 1 ORDER BY 2 DESC"):
        print(f"  {c:22} {n:>8,}")
    print("\n== motivos de contato de contador (e-mail) ==")
    for m, n in con.execute("SELECT motivo, COUNT(*) FROM contato_avaliacao WHERE tipo='email' "
                            "AND classe='contador' GROUP BY motivo ORDER BY 2 DESC"):
        print(f"  {m:32} {n:>8,}")
    print("\n== fila de afiliados (parceiros) ==")
    tot = con.execute("SELECT COUNT(*) FROM parceiros").fetchone()[0]
    com_cnpj = con.execute("SELECT COUNT(*) FROM parceiros WHERE cnpj IS NOT NULL").fetchone()[0]
    print(f"  parceiros: {tot:,} | com CNPJ: {com_cnpj:,}")
    for r in con.execute("SELECT fonte_deteccao, empresas_vinculadas, nome, email, telefone "
                         "FROM parceiros ORDER BY empresas_vinculadas DESC LIMIT 15"):
        print(f"  {r[1]:>6} empresas | {str(r[0]):28} | {str(r[2])[:32]:32} | {r[3] or r[4] or ''}")


# --------------------------------------------------------------------------- #

def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--csv", help="CSV de candidatos (universo a observar)")
    ap.add_argument("--contabilidades", nargs="*", default=[],
                    help="CSV(s) de contabilidades extraídos do dump da Receita")
    ap.add_argument("--db", required=True)
    ap.add_argument("--relatorio", action="store_true")
    ap.add_argument("--limite", type=int, default=0)
    args = ap.parse_args()

    con = sqlite3.connect(args.db, timeout=60)
    con.row_factory = sqlite3.Row
    garantir_colunas(con)

    if args.relatorio and not args.csv:
        relatorio(con)
        return 0

    if not args.csv:
        ap.error("--csv é obrigatório (ou use --relatorio)")

    contabilidades = carregar_contabilidades(args.contabilidades)
    print(f"índice de contabilidades: {len(contabilidades):,} contatos "
          f"({sum(1 for k in contabilidades if k.startswith('email:')):,} e-mails)")

    universo = Universo()
    t0 = time.time()
    n = 0
    with open(args.csv, encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            n += 1
            if args.limite and n > args.limite:
                break
            tels = [t for t in (normalizar_telefone(row.get("ddd1"), row.get("telefone1")),
                                normalizar_telefone(row.get("ddd2"), row.get("telefone2"))) if t]
            universo.add(row["cnpj"], normalizar_email(row.get("email")), tels,
                         row.get("cnae", ""), row.get("municipio", ""))
            if n % 200000 == 0:
                print(f"· {n:,} lidos ({time.time()-t0:.0f}s)", flush=True)
    print(f"universo: {n:,} empresas | {len(universo.email):,} e-mails | "
          f"{len(universo.tel):,} telefones ({time.time()-t0:.0f}s)")

    # Histórico antes de gravar: o que já foi visto em competências anteriores reforça a
    # concentração do lote atual (que num mês normal é só a janela de 60 dias).
    universo.historico = carregar_historico(con)
    gravados = registrar_vinculos(con, universo)
    print(f"vínculos: {gravados:,} registros no lote | histórico: {len(universo.historico):,} contatos")

    # só vale avaliar contato que aparece em mais de uma empresa ou que toca contabilidade
    avaliados = 0
    for valor, cnpjs in universo.email.items():
        if len(cnpjs) > 1 or f"email:{valor}" in contabilidades:
            classe, motivo, extras = classificar_email(valor, universo, contabilidades)
            gravar_avaliacao(con, "email", valor, classe, motivo, extras, universo, contabilidades)
            avaliados += 1
    for valor, cnpjs in universo.tel.items():
        if len(cnpjs) > 1 or f"telefone:{valor}" in contabilidades:
            classe, motivo, extras = classificar_telefone(valor, universo, contabilidades)
            gravar_avaliacao(con, "telefone", valor, classe, motivo, extras, universo, contabilidades)
            avaliados += 1
    con.commit()
    print(f"contatos avaliados: {avaliados:,}")

    contagem = reprocessar_leads(con, universo, contabilidades)
    con.execute("""INSERT INTO execucoes (rotina, terminado_em, registros, detalhe)
                   VALUES ('observar_contatos', datetime('now','localtime'), ?, ?)""",
                (n, json.dumps(dict(contagem), ensure_ascii=False)))
    con.commit()
    print()
    relatorio(con)
    return 0


if __name__ == "__main__":
    sys.exit(main())
