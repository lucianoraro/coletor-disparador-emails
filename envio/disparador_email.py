#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
disparador_email.py - Disparador cadenciado de e-mails com tempo aleatorio (jitter).

Suporta Zoho Mail, Gmail / Google Workspace e qualquer servidor SMTP personalizado.
Regras de seguranca embutidas:
- Intervalo aleatorio entre envios (--min-delay e --max-delay, padrao 120s a 240s)
- Teto diario de envios novos (--limite-diario)
- Checagem obrigatoria da lista de supressao antes de cada envio
- Gravacao do Message-ID no SQLite para follow-ups no mesmo fio
- Modo previa (--preview) e envio de teste (--teste) antes do disparo real

Uso:
    python envio/disparador_email.py --configurar
    python envio/disparador_email.py --preview 3
    python envio/disparador_email.py --teste seu-email@exemplo.com
    python envio/disparador_email.py --disparar --limite 35 --min-delay 120 --max-delay 240
"""
from __future__ import annotations

import argparse
import datetime
import getpass
import json
import os
import random
import smtplib
import sqlite3
import sys
import time
from email.message import EmailMessage
from email.utils import make_msgid

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import acompanhamento
from gerador_mensagens import gerar_primeiro_toque

ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
CONFIG_PATH = os.path.join(ROOT_DIR, "configuracao", "email_config.json")


def load_email_config() -> dict:
    if os.path.exists(CONFIG_PATH):
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    return {}


def save_email_config(cfg: dict) -> dict:
    os.makedirs(os.path.dirname(CONFIG_PATH), exist_ok=True)
    cfg["updated_at"] = datetime.datetime.now().isoformat(timespec="seconds")
    with open(CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=2, ensure_ascii=False)
    return cfg


def test_smtp_auth(smtp_host: str, smtp_port: int, use_ssl: bool, user: str, password: str) -> None:
    clean_pwd = password.replace(" ", "").strip()
    if use_ssl:
        with smtplib.SMTP_SSL(smtp_host, smtp_port, timeout=15) as server:
            server.login(user, clean_pwd)
    else:
        with smtplib.SMTP(smtp_host, smtp_port, timeout=15) as server:
            server.ehlo()
            server.starttls()
            server.ehlo()
            server.login(user, clean_pwd)


def interactive_setup() -> None:
    print("=" * 72)
    print("  CONFIGURACAO DA CONTA DE E-MAIL (SMTP + IMAP)")
    print("=" * 72)
    print("Escolha o provedor:")
    print("  [1] Zoho Mail (recomendado para dominio proprio)")
    print("  [2] Gmail / Google Workspace")
    print("  [3] Outro servidor SMTP/IMAP personalizado")
    print("-" * 72)

    prov_opt = input("Opcao [1, 2 ou 3] (padrao 1): ").strip() or "1"
    current = load_email_config()
    default_email = current.get("email_user", "")
    default_sender = current.get("sender_name", "")

    if prov_opt == "1":
        provider = "zoho"
        imap_host, imap_port = "imap.zoho.com", 993
        candidate_servers = [
            ("smtp.zoho.com", 465, True, "Zoho Padrao SSL"),
            ("smtppro.zoho.com", 465, True, "Zoho Pro SSL"),
            ("smtp.zoho.com", 587, False, "Zoho TLS/STARTTLS"),
            ("smtppro.zoho.com", 587, False, "Zoho Pro TLS/STARTTLS"),
        ]
        print("\nDica Zoho: se usar 2FA, gere uma Senha de Aplicativo em https://accounts.zoho.com")
    elif prov_opt == "2":
        provider = "gmail"
        imap_host, imap_port = "imap.gmail.com", 993
        candidate_servers = [("smtp.gmail.com", 465, True, "Gmail SSL")]
        print("\nDica Gmail: gere uma Senha de App (16 letras) em https://myaccount.google.com/apppasswords")
    else:
        provider = "custom"
        smtp_host = input("Servidor SMTP (ex: smtp.office365.com): ").strip()
        smtp_port = int(input("Porta SMTP [465 SSL ou 587 STARTTLS] (padrao 465): ").strip() or "465")
        use_ssl = (input("Usar SSL direto? [S/n]: ").strip().lower() in ("", "s", "sim", "y", "yes"))
        imap_host = input("Servidor IMAP para ler respostas (opcional, ex: imap.seudominio.com): ").strip()
        imap_port = int(input("Porta IMAP (padrao 993): ").strip() or "993")
        candidate_servers = [(smtp_host, smtp_port, use_ssl, "SMTP Custom")]

    prompt_em = f"E-mail remetente [{default_email}]: " if default_email else "E-mail remetente: "
    email_user = input(prompt_em).strip() or default_email
    if not email_user or "@" not in email_user:
        print("[ERRO] Endereco de e-mail invalido.")
        return

    prompt_name = f"Nome de exibicao [{default_sender}]: " if default_sender else "Nome de exibicao (ex: Ana Silva): "
    sender_name = input(prompt_name).strip() or default_sender or "Equipe"

    app_pwd = getpass.getpass("Senha ou Senha de Aplicativo (oculto): ").strip()
    if not app_pwd:
        app_pwd = input("Ou cole a senha visivel aqui: ").strip()
    clean_pwd = app_pwd.replace(" ", "").strip()
    if len(clean_pwd) < 6:
        print("[ERRO] Senha curta demais.")
        return

    print("\nTestando autenticacao SMTP...")
    auth_ok = False
    chosen = None
    last_err = ""
    for c_host, c_port, c_ssl, c_label in candidate_servers:
        modo = "SSL" if c_ssl else "STARTTLS"
        print(f"  -> {c_label} ({c_host}:{c_port} {modo})... ", end="", flush=True)
        try:
            test_smtp_auth(c_host, c_port, c_ssl, email_user, clean_pwd)
            print("[OK]")
            chosen = (c_host, c_port, c_ssl)
            auth_ok = True
            break
        except Exception as e:
            print(f"[FALHA: {str(e)[:70]}]")
            last_err = str(e)

    if not auth_ok or not chosen:
        print(f"\n[ERRO] Nao foi possivel autenticar: {last_err}")
        return

    save_email_config(
        {
            "provider": provider,
            "smtp_host": chosen[0],
            "smtp_port": chosen[1],
            "use_ssl": chosen[2],
            "imap_host": imap_host,
            "imap_port": imap_port,
            "email_user": email_user,
            "app_password": clean_pwd,
            "sender_name": sender_name,
        }
    )
    print(f"\n[SUCESSO] Configuracao validada e salva localmente em: {CONFIG_PATH}")
    print("Obs.: esse arquivo esta no .gitignore e nunca deve ser publicado.")


def send_single_email(
    cfg: dict,
    to_email: str,
    subject: str,
    body: str,
    in_reply_to: str = "",
    references: str = "",
) -> str:
    """Envia um e-mail em texto puro e retorna o Message-ID gravado."""
    smtp_host = cfg["smtp_host"]
    smtp_port = int(cfg.get("smtp_port", 465))
    use_ssl = bool(cfg.get("use_ssl", True))
    smtp_user = cfg["email_user"]
    smtp_pass = cfg["app_password"]
    sender_name = cfg.get("sender_name", "Equipe")

    dominio = smtp_user.split("@")[-1] if "@" in smtp_user else None
    msg = EmailMessage()
    msg["From"] = f"{sender_name} <{smtp_user}>"
    msg["To"] = to_email
    msg["Subject"] = subject
    msg["Message-ID"] = make_msgid(domain=dominio)
    if in_reply_to:
        msg["In-Reply-To"] = in_reply_to
    if references:
        msg["References"] = references
    msg.set_content(body)

    if use_ssl:
        with smtplib.SMTP_SSL(smtp_host, smtp_port, timeout=20) as server:
            server.login(smtp_user, smtp_pass)
            server.send_message(msg)
    else:
        with smtplib.SMTP(smtp_host, smtp_port, timeout=20) as server:
            server.ehlo()
            server.starttls()
            server.ehlo()
            server.login(smtp_user, smtp_pass)
            server.send_message(msg)
    return msg["Message-ID"]


def selecionar_fila(conn: sqlite3.Connection, uf: str, segmento: str, limite: int) -> list[dict]:
    filtros = [
        "destino = 'fila_principal'",
        "etapa = 'NOVO'",
        "COALESCE(email, '') <> ''",
        "COALESCE(email_classe, 'proprio') IN ('proprio', '')",
    ]
    params: list = []
    if uf:
        filtros.append("UPPER(COALESCE(uf, '')) = ?")
        params.append(uf.upper().strip())
    if segmento:
        filtros.append("LOWER(COALESCE(segmento, '')) LIKE ?")
        params.append(f"%{segmento.lower().strip()}%")

    sql = f"""
        SELECT id, chave_externa, cnpj, razao_social, nome_fantasia, nome_contato,
               segmento, cnae_descricao, uf, municipio, email, telefone1, site,
               url_encontrada, rota, diagnostico, prioridade
        FROM leads
        WHERE {' AND '.join(filtros)}
        ORDER BY CASE prioridade WHEN 'A' THEN 1 WHEN 'B' THEN 2 ELSE 3 END ASC, id ASC
        LIMIT ?
    """
    params.append(limite * 2)  # margem para pular eventuais suprimidos
    cur = conn.cursor()
    cur.execute(sql, params)
    cols = [d[0] for d in cur.description]

    selecionados = []
    for row in cur.fetchall():
        lead = dict(zip(cols, row))
        if acompanhamento.esta_suprimido(conn, lead.get("email", ""), lead.get("cnpj", ""), lead.get("telefone1", "")):
            conn.execute("UPDATE leads SET destino = 'descartado' WHERE id = ?", (lead["id"],))
            continue
        selecionados.append(lead)
        if len(selecionados) >= limite:
            break
    conn.commit()
    return selecionados


def dentro_da_janela(janela: str) -> bool:
    """Valida se o horario atual esta dentro da janela (ex: 08:30-17:30)."""
    if not janela or "-" not in janela:
        return True
    try:
        ini_s, fim_s = [p.strip() for p in janela.split("-", 1)]
        agora = datetime.datetime.now().time()
        ini = datetime.datetime.strptime(ini_s, "%H:%M").time()
        fim = datetime.datetime.strptime(fim_s, "%H:%M").time()
        return ini <= agora <= fim
    except ValueError:
        return True


def run_preview(conn: sqlite3.Connection, uf: str, segmento: str, count: int) -> None:
    cfg = load_email_config()
    remetente = cfg.get("sender_name", "Seu Nome")
    itens = selecionar_fila(conn, uf, segmento, count)
    if not itens:
        print("Nenhum lead pendente na fila_principal com e-mail valido.")
        return
    for idx, lead in enumerate(itens, start=1):
        mail = gerar_primeiro_toque(lead, remetente=remetente)
        nome = lead.get("nome_fantasia") or lead.get("razao_social") or lead.get("chave_externa")
        print("=" * 72)
        print(f"[{idx}] {nome} ({lead.get('municipio', '')}-{lead.get('uf', '')}) | Rota: {mail['rota']}")
        print(f"Para:    {lead['email']}")
        print(f"Assunto: {mail['assunto']}")
        print("-" * 72)
        print(mail["corpo"])
        print()


def run_test_send(dest_email: str) -> None:
    cfg = load_email_config()
    if not cfg.get("email_user") or not cfg.get("app_password"):
        print("[ERRO] Conta de e-mail nao configurada. Rode: python envio/disparador_email.py --configurar")
        return
    exemplo = {
        "nome_fantasia": "Empresa Exemplo",
        "municipio": "Curitiba",
        "uf": "PR",
        "segmento": "servicos",
        "diagnostico": '["sem_ssl"]',
        "rota": "padrao",
    }
    mail = gerar_primeiro_toque(exemplo, remetente=cfg.get("sender_name", "Equipe"))
    send_single_email(cfg, dest_email, f"[TESTE] {mail['assunto']}", mail["corpo"])
    print(f"[OK] E-mail de teste enviado para {dest_email}. Confira sua caixa de entrada.")


def run_campaign(
    conn: sqlite3.Connection,
    uf: str,
    segmento: str,
    limite: int,
    min_delay: int,
    max_delay: int,
    teto_diario: int,
    janela: str,
    ignorar_janela: bool,
) -> None:
    cfg = load_email_config()
    if not cfg.get("email_user") or not cfg.get("app_password"):
        print("[ERRO] Conta de e-mail nao configurada. Rode: python envio/disparador_email.py --configurar")
        return

    if not ignorar_janela and not dentro_da_janela(janela):
        print(f"[PAUSADO] Horario atual fora da janela comercial ({janela}). Use --ignorar-janela se quiser forcar.")
        return

    if teto_diario > 0:
        ja_hoje = acompanhamento.novos_hoje(conn)
        restante = teto_diario - ja_hoje
        if restante <= 0:
            print(f"[TETO] Limite diario de {teto_diario} contatos novos ja atingido hoje ({ja_hoje}).")
            return
        limite = min(limite, restante)

    itens = selecionar_fila(conn, uf, segmento, limite)
    total = len(itens)
    if total == 0:
        print("Nenhum lead elegivel na fila para os filtros informados.")
        return

    print("=" * 72)
    print(f"  DISPARO CADENCIADO INICIADO — {cfg.get('sender_name')} <{cfg['email_user']}>")
    print(f"  Lote: {total} leads | Tempo aleatorio entre envios: {min_delay}s a {max_delay}s")
    print("=" * 72)

    remetente = cfg.get("sender_name", "Equipe")
    enviados = 0
    erros = 0

    for idx, lead in enumerate(itens, start=1):
        mail = gerar_primeiro_toque(lead, remetente=remetente)
        agora = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        nome = lead.get("nome_fantasia") or lead.get("razao_social") or lead.get("chave_externa")
        try:
            msg_id = send_single_email(cfg, lead["email"], mail["assunto"], mail["corpo"])
            acompanhamento.registrar_toque(
                conn,
                lead["id"],
                toques_novos=1,
                quando=datetime.date.today(),
                email_destino=lead["email"],
                assunto=mail["assunto"],
                message_id=msg_id,
            )
            conn.commit()
            enviados += 1
            print(f"[{idx}/{total}] {agora} | ENVIADO -> {nome} ({lead['email']})", flush=True)
        except Exception as e:
            erros += 1
            acompanhamento.registrar_bounce(conn, lead["id"], lead["email"], str(e))
            conn.commit()
            print(f"[{idx}/{total}] {agora} | FALHA -> {lead['email']}: {e}", flush=True)

            # Trava de seguranca: se muitos erros seguidos, interrompe o lote
            if erros >= 5 and enviados == 0:
                print("[TRAVA] 5 falhas consecutivas sem nenhum sucesso. Lote interrompido para proteger o dominio.")
                break

        if idx < total:
            espera = random.randint(min_delay, max_delay)
            print(f"      Aguardando {espera}s ({espera / 60:.1f} min) ate o proximo envio...", flush=True)
            time.sleep(espera)

    print("=" * 72)
    print(f"Concluido: {enviados}/{total} enviados com sucesso | {erros} falha(s).")


def main() -> None:
    parser = argparse.ArgumentParser(description="Disparador cadenciado de e-mails com tempo aleatorio.")
    parser.add_argument("--configurar", action="store_true", help="Configurar conta de e-mail (Zoho/Gmail/SMTP)")
    parser.add_argument("--preview", type=int, default=0, help="Mostrar previa de N e-mails sem enviar")
    parser.add_argument("--teste", default="", help="Enviar 1 e-mail de teste para o endereco informado")
    parser.add_argument("--disparar", action="store_true", help="Iniciar disparo real para a fila")
    parser.add_argument("--uf", default="", help="Filtrar por UF (ex: SC, SP, PR)")
    parser.add_argument("--segmento", default="", help="Filtrar por texto no segmento")
    parser.add_argument("--limite", type=int, default=35, help="Quantidade maxima nesta execucao (padrao: 35)")
    parser.add_argument("--limite-diario", type=int, default=35, help="Teto diario de novos contatos (padrao: 35)")
    parser.add_argument("--min-delay", type=int, default=120, help="Espera minima aleatoria em segundos (padrao: 120)")
    parser.add_argument("--max-delay", type=int, default=240, help="Espera maxima aleatoria em segundos (padrao: 240)")
    parser.add_argument("--janela", default="08:30-17:30", help="Janela comercial permitida (padrao: 08:30-17:30)")
    parser.add_argument("--ignorar-janela", action="store_true", help="Permite disparar fora da janela comercial")
    args = parser.parse_args()

    if args.configurar:
        interactive_setup()
        return

    if args.teste:
        run_test_send(args.teste)
        return

    db = acompanhamento.get_db_path()
    if not os.path.exists(db):
        print(f"[ERRO] Banco nao encontrado em {db}. Rode primeiro: python banco/init_db.py")
        return

    conn = sqlite3.connect(db)
    try:
        if args.preview > 0:
            run_preview(conn, args.uf, args.segmento, args.preview)
        elif args.disparar:
            run_campaign(
                conn,
                args.uf,
                args.segmento,
                args.limite,
                args.min_delay,
                args.max_delay,
                args.limite_diario,
                args.janela,
                args.ignorar_janela,
            )
        else:
            run_preview(conn, args.uf, args.segmento, 3)
    finally:
        conn.close()


if __name__ == "__main__":
    main()
