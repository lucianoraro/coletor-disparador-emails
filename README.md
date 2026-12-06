# Sistema de Prospecção Ativa por E-mail + Skills de IA

Base completa de scripts em Python e skills para agentes de IA voltada para **prospecção ativa organizada, humana e segura** — sem depender de ferramentas caras de disparo em massa e sem queimar a reputação do seu domínio.

> **Importante:** Este repositório contém **apenas o código-fonte, a estrutura vazia do banco de dados, modelos de configuração e skills**. Nenhum banco de dados populado, lista de contatos ou informação pessoal faz parte deste projeto.

---

## O que este sistema faz

1. **Coleta e qualificação de leads (3 caminhos):**
   - **Dados Abertos da Receita Federal (CNPJ):** filtra empresas ativas/recém-abertas por CNAE e UF, testa automaticamente se o site da empresa existe ou tem defeitos técnicos (sem SSL, fora do ar, em construção, não adaptado para celular) e separa e-mails/telefones próprios de contatos de contadores e placeholders.
   - **Coletor de e-mails em sites (Web Crawler):** lê uma lista de domínios (ou sites já no banco), percorre páginas de contato/sobre, decodifica e-mails protegidos pelo Cloudflare (`data-cfemail`), respeita limite de requisições por IP e prioriza departamentos do seu mercado.
   - **Importação de CSV:** permite subir qualquer lista que você já tenha para o mesmo funil.

2. **Conexão direta com sua conta de e-mail (SMTP + IMAP):**
   - Assistente interativo (`--configurar`) compatível com **Zoho Mail**, **Gmail / Google Workspace** e qualquer servidor **SMTP/IMAP** personalizado.
   - As credenciais ficam salvas apenas localmente em `configuracao/email_config.json` (bloqueado no `.gitignore`).

3. **Envio cadenciado em tempo aleatório (anti-spam):**
   - Intervalo aleatório (jitter) configurável entre cada envio (padrão: **120s a 240s**).
   - Variações combinatórias de assunto e corpo (`configuracao/mensagens.yaml`) para não enviar textos idênticos.
   - Teto diário separado para contatos novos e follow-ups, janela de horário comercial, lista de supressão (opt-out) obrigatória e trava automática de erro.
   - Modo prévia (`--preview`) e envio de teste (`--teste`) antes de qualquer disparo real.

4. **Follow-up automático no mesmo fio:**
   - Salva o `Message-ID` do primeiro e-mail no SQLite e dispara o **2º toque (D+3 dias úteis)** e o **3º toque (D+8 dias úteis)** respondendo no mesmo fio (`In-Reply-To` / `References`).
   - Encerra a cadência automaticamente após o 3º toque ou no instante em que o lead responder.

5. **Leitura de respostas e tabela de acompanhamento (CRM):**
   - `sincronizar_respostas.py` lê sua caixa de entrada via IMAP, marca automaticamente **respostas humanas** (`RESPONDIDO`), adia **respostas automáticas/férias** (+3 dias úteis) e coloca **bounces** (`BOUNCE`) na lista de supressão.
   - `exportar_crm.py` gera uma planilha Excel formatada (`banco/CRM_Prospeccao.xlsx`) com 3 abas: **CRM**, **Acompanhamento (fila do dia)** e **Resumo (indicadores)**.

6. **8 Skills de Prospecção para Agentes de IA (`skills/`):**
   - Regras prontas de prospecção fria, pesquisa de lead, condução consultiva, quebra de objeções, follow-up, governança/lista negra de jargões, psicologia por perfil e arquitetura de escala.

---

## Estrutura do projeto

```text
├── banco/
│   ├── schema.sql                  # Estrutura vazia do SQLite (leads, toques, supressão, verificações)
│   ├── init_db.py                  # Cria banco/prospeccao.db vazio e carrega lista de supressão
│   └── supressao.example.txt       # Modelo de lista de opt-out (e-mails, domínios, CNPJs)
├── coleta/
│   ├── importar_csv.py             # Importa qualquer CSV para o banco
│   ├── exemplo_leads.example.csv   # Exemplo de formato CSV
│   ├── coletor_emails_web.py       # Crawler de e-mails em sites (com decodificação Cloudflare)
│   ├── coletar_cnpjs.py            # Coleta empresas dos Dados Abertos do CNPJ (Receita Federal)
│   ├── verificar_site.py           # Diagnóstico técnico de site (DNS, TLS/SSL, HTTP, mobile)
│   ├── classificar.py              # Classifica leads com verificar_site.py e gera revisão manual
│   ├── extrair_contabilidades.py   # Extrai índice de contabilidades (CNAE 6920) do dump da Receita
│   └── observar_contatos.py        # Separa e-mail/telefone próprio vs. contador/placeholder
├── configuracao/
│   ├── CONFIG.example.yaml         # Modelo de configuração do negócio, ICP, oferta e cadência
│   ├── mensagens.example.yaml      # Modelos de 1º toque e follow-ups com variações
│   ├── email_config.example.json   # Exemplo de configuração SMTP/IMAP (sem senhas)
│   └── ESTRATEGIA_FOLLOWUP.md      # Regras da régua D0 / D+3 / D+8 úteis
├── envio/
│   ├── acompanhamento.py           # Núcleo do funil, dias úteis e painel no terminal
│   ├── gerador_mensagens.py        # Motor de variação combinatória de textos
│   ├── disparador_email.py         # Envio SMTP com tempo aleatório, teto diário e janela comercial
│   ├── disparar_followup.py        # 2º e 3º toque no mesmo fio (In-Reply-To / References)
│   ├── sincronizar_respostas.py    # Leitura IMAP de respostas, férias e bounces
│   ├── exportar_crm.py             # Gera a tabela de acompanhamento em Excel (.xlsx)
│   └── menu_windows.bat            # Menu interativo para rodar tudo no Windows
├── docs/
│   └── COMO-CONFIGURAR-SEU-MERCADO.md  # Passo a passo para adaptar ao seu nicho
└── skills/                         # 8 skills modulares (SKILL.md) para agentes de IA
```

---

## Como começar (5 minutos)

### 1. Requisitos e instalação

- Python 3.10 ou superior

```bash
git clone https://github.com/lucianoraro/coletor-disparador-emails.git
cd coletor-disparador-emails
pip install -r requirements.txt
```

### 2. Criar o banco vazio e os arquivos locais

```bash
# Cria banco/prospeccao.db vazio
python banco/init_db.py
```

Copie os modelos de configuração (os arquivos reais já estão no `.gitignore`):

```bash
cp configuracao/CONFIG.example.yaml configuracao/CONFIG.yaml
cp configuracao/mensagens.example.yaml configuracao/mensagens.yaml
cp banco/supressao.example.txt banco/supressao.txt
```

*(No Windows PowerShell, use `Copy-Item` no lugar de `cp`.)*

### 3. Conectar sua conta de e-mail

```bash
python envio/disparador_email.py --configurar
```

O assistente pede o provedor (**Zoho Mail**, **Gmail** ou **SMTP personalizado**), testa o login na hora e salva localmente em `configuracao/email_config.json`.

### 4. Colocar os primeiros leads no banco

Escolha o método que faz sentido para o seu mercado:

- **Opção A — Importar seu CSV:**
  ```bash
  python coleta/importar_csv.py --csv sua_lista.csv
  ```
- **Opção B — Coletar e-mails a partir de uma lista de sites:**
  ```bash
  python coleta/coletor_emails_web.py --lista sites.txt --saida emails.csv
  ```
  *(Ou `--do-banco` para preencher e-mails de leads que já têm site cadastrado.)*
- **Opção C — Coletar empresas dos Dados Abertos da Receita Federal:**
  ```bash
  python coleta/coletar_cnpjs.py --dir dados/2026-11 --dias 60 --cnaes 47,56,86 --saida candidatos.csv --limite 200
  python coleta/classificar.py --csv candidatos.csv --campanha 2026-11 --limite 100 --revisao 20
  ```

### 5. Revisar, testar e disparar em ritmo humano

```bash
# Ver prévia dos textos sem enviar nada
python envio/disparador_email.py --preview 3

# Enviar 1 e-mail de teste para você mesmo
python envio/disparador_email.py --teste seu-email@exemplo.com

# Disparar até 35 novos contatos com pausa aleatória de 2 a 4 minutos entre envios
python envio/disparador_email.py --disparar --limite 35 --min-delay 120 --max-delay 240
```

### 6. Rotina diária de acompanhamento

```bash
# 1. Ler respostas e bounces na caixa (IMAP)
python envio/sincronizar_respostas.py --dias 14

# 2. Disparar follow-ups vencidos (saem antes dos contatos novos)
python envio/disparar_followup.py --disparar --limite 15 --min-delay 120 --max-delay 240

# 3. Ver painel no terminal e atualizar planilha Excel de acompanhamento
python envio/acompanhamento.py
python envio/exportar_crm.py
```

No Windows, você também pode abrir `envio/menu_windows.bat` para executar todas essas etapas por menu numérico.

---

## Como adaptar para o seu mercado

Leia o guia completo em **[docs/COMO-CONFIGURAR-SEU-MERCADO.md](docs/COMO-CONFIGURAR-SEU-MERCADO.md)** para aprender a:
- escolher a melhor fonte de coleta para o seu nicho (CNAEs da Receita, crawler de sites ou lista própria);
- configurar o diagnóstico/lacuna que faz seu cliente responder;
- escrever variações de mensagem sem cara de robô;
- calibrar o volume diário e proteger seu domínio (SPF, DKIM, DMARC e aquecimento);
- combinar os scripts com as **8 skills de IA** da pasta `skills/`.

---

## Boas práticas e responsabilidade

- Respeite sempre pedidos de remoção (adicione na lista de supressão imediatamente) e a legislação aplicável (LGPD).
- Nunca dispare centenas de e-mails de uma vez em um domínio recém-criado: comece com 10–15 envios/dia e aumente gradualmente.
- **Nunca faça commit** de `*.db`, `*.xlsx`, `*.csv` reais ou `configuracao/email_config.json`. O `.gitignore` já protege esses arquivos por padrão.

---

## Licença e Autoria

Compartilhado por **[@lucianoraro](https://github.com/lucianoraro)** sob licença **MIT** — use, adapte e melhore livremente para a sua operação.
