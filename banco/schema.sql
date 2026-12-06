-- Esquema do banco SQLite de prospecção ativa (genérico para qualquer mercado)
-- Criado automaticamente por banco/init_db.py (banco começa 100% vazio).

PRAGMA journal_mode = DELETE;
PRAGMA foreign_keys = ON;

-- ---------------------------------------------------------------------------
-- Leads: um contato/empresa por linha.
-- `chave_externa` pode ser CNPJ (14 dígitos), domínio ou identificador único da sua fonte.
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS leads (
    id                    INTEGER PRIMARY KEY AUTOINCREMENT,
    chave_externa         TEXT NOT NULL UNIQUE, -- CNPJ, domínio ou ID da sua base
    cnpj                  TEXT,
    razao_social          TEXT,
    nome_fantasia         TEXT,
    nome_contato          TEXT,
    segmento              TEXT,                 -- CNAE, setor ou categoria do seu mercado
    cnae_principal        TEXT,
    cnae_descricao        TEXT,
    porte                 TEXT,
    data_inicio_atividade TEXT,                 -- YYYY-MM-DD

    -- localização
    uf                    TEXT,
    municipio             TEXT,
    bairro                TEXT,
    cep                   TEXT,

    -- contatos
    email                 TEXT,
    emails_extras         TEXT,                 -- separados por ponto e vírgula
    telefone1             TEXT,
    telefone2             TEXT,
    site                  TEXT,

    -- qualidade e procedência do contato (preenchido por coleta/observar_contatos.py)
    email_classe          TEXT,                 -- proprio | contador | central | placeholder | duvida
    telefone1_classe      TEXT,
    telefone2_classe      TEXT,
    canal_preferido       TEXT DEFAULT 'email', -- email | whatsapp | revisao | sem_contato
    contador_cnpj         TEXT,

    -- origem, priorização e diagnóstico técnico
    origem                TEXT NOT NULL DEFAULT 'manual', -- cnpj_receita | web_crawler | csv | manual
    campanha              TEXT,
    prioridade            TEXT DEFAULT 'B',     -- A | B | C
    destino               TEXT DEFAULT 'fila_principal', -- fila_principal | lista_espera | revisao | descartado
    rota                  TEXT DEFAULT 'padrao',-- rota/perfil de mensagem definida no seu mercado
    diagnostico           TEXT,                 -- JSON: lista de lacunas/defeitos encontrados
    evidencia             TEXT,                 -- JSON: evidências técnicas (URL, título, erro TLS, etc.)
    url_encontrada        TEXT,
    confianca             TEXT,                 -- alta | media | baixa

    -- revisão humana antes do disparo
    revisado_manualmente  INTEGER NOT NULL DEFAULT 0,
    revisao_nota          TEXT,

    -- funil e acompanhamento de disparos
    etapa                 TEXT NOT NULL DEFAULT 'NOVO',
    -- NOVO | CONTATO_FEITO | RESPONDIDO | REUNIAO | PROPOSTA | FECHADO | SEM_RETORNO | PERDIDO | BOUNCE
    status_envio_email    TEXT DEFAULT 'NAO_ENVIADO', -- NAO_ENVIADO | ENVIADO | ERRO: ...
    data_envio_email      TEXT,
    email_disparado       TEXT,
    assunto_disparado     TEXT,
    toques                INTEGER NOT NULL DEFAULT 0,
    data_ultimo_contato   TEXT,
    proximo_followup      TEXT,                 -- YYYY-MM-DD
    message_id            TEXT,                 -- Message-ID do 1o e-mail (para follow-up no mesmo fio)
    data_resposta         TEXT,
    resumo_resposta       TEXT,
    proximo_passo         TEXT,
    data_proximo_passo    TEXT,

    criado_em             TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    atualizado_em         TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);

CREATE INDEX IF NOT EXISTS idx_leads_destino   ON leads (destino);
CREATE INDEX IF NOT EXISTS idx_leads_etapa     ON leads (etapa);
CREATE INDEX IF NOT EXISTS idx_leads_origem    ON leads (origem);
CREATE INDEX IF NOT EXISTS idx_leads_uf        ON leads (uf);
CREATE INDEX IF NOT EXISTS idx_leads_segmento  ON leads (segmento);
CREATE INDEX IF NOT EXISTS idx_leads_email     ON leads (email);
CREATE INDEX IF NOT EXISTS idx_leads_followup  ON leads (proximo_followup);

-- ---------------------------------------------------------------------------
-- Verificações de site (histórico de diagnósticos)
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS site_verificacoes (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    chave_externa      TEXT,
    dominio            TEXT,
    url                TEXT,
    http_status        INTEGER,
    redirecionou_para  TEXT,
    https              INTEGER,
    tls_ok             INTEGER,
    tls_dias_restantes INTEGER,
    tls_emissor        TEXT,
    titulo             TEXT,
    gerador            TEXT,
    hospedagem         TEXT,
    abre_no_celular    INTEGER,
    tem_viewport       INTEGER,
    defeitos           TEXT,                    -- JSON
    erro               TEXT,
    duracao_ms         INTEGER,
    verificado_em      TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);

CREATE INDEX IF NOT EXISTS idx_verif_chave   ON site_verificacoes (chave_externa);
CREATE INDEX IF NOT EXISTS idx_verif_dominio ON site_verificacoes (dominio);

-- ---------------------------------------------------------------------------
-- Lista de supressão (opt-out): nada dispara para quem está aqui.
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS supressao (
    valor      TEXT PRIMARY KEY,                -- normalizado em minúsculas
    tipo       TEXT NOT NULL,                   -- email | dominio | cnpj | telefone
    motivo     TEXT,                            -- opt_out | bounce | cliente | concorrente | interno
    origem     TEXT,
    criado_em  TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);

-- ---------------------------------------------------------------------------
-- Histórico de toques (envios, follow-ups, respostas e bounces)
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS toques (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    lead_id    INTEGER NOT NULL REFERENCES leads(id) ON DELETE CASCADE,
    canal      TEXT NOT NULL DEFAULT 'email',   -- email | whatsapp | linkedin
    direcao    TEXT NOT NULL DEFAULT 'saida',   -- saida | entrada
    data       TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    assunto    TEXT,
    corpo_hash TEXT,
    status     TEXT,                            -- enviado | bounce | respondido | auto_resposta
    message_id TEXT,
    erro       TEXT
);

CREATE INDEX IF NOT EXISTS idx_toques_lead ON toques (lead_id);
CREATE INDEX IF NOT EXISTS idx_toques_data ON toques (canal, data);

-- ---------------------------------------------------------------------------
-- Observatório de contatos (separa contato próprio vs. contador/terceiro)
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS contato_vinculos (
    valor      TEXT NOT NULL,                   -- e-mail normalizado ou DDD+número
    tipo       TEXT NOT NULL,                   -- email | telefone
    cnpj       TEXT NOT NULL,
    cnae       TEXT,
    municipio  TEXT,
    visto_em   TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    PRIMARY KEY (valor, tipo, cnpj)
);

CREATE INDEX IF NOT EXISTS idx_vinculos_valor ON contato_vinculos (valor, tipo);

CREATE TABLE IF NOT EXISTS contato_avaliacao (
    valor            TEXT NOT NULL,
    tipo             TEXT NOT NULL,
    classe           TEXT NOT NULL,             -- proprio | contador | central | placeholder | duvida
    motivo           TEXT,
    qtd_empresas     INTEGER DEFAULT 1,
    qtd_cnaes        INTEGER DEFAULT 1,
    qtd_municipios   INTEGER DEFAULT 1,
    contador_cnpj    TEXT,
    avaliado_em      TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    PRIMARY KEY (valor, tipo)
);

-- ---------------------------------------------------------------------------
-- Execuções de rotina (log de coletas e disparos)
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS execucoes (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    tipo         TEXT NOT NULL,                 -- coleta | verificacao | disparo | followup | sincronizacao
    inicio       TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    fim          TEXT,
    processados  INTEGER DEFAULT 0,
    sucesso      INTEGER DEFAULT 0,
    erros        INTEGER DEFAULT 0,
    detalhe      TEXT
);
