CREATE EXTENSION IF NOT EXISTS pgcrypto;

CREATE TABLE IF NOT EXISTS usuarios (
    id SERIAL PRIMARY KEY,
    nome VARCHAR(200) NOT NULL,
    usuario VARCHAR(100) UNIQUE NOT NULL,
    senha TEXT NOT NULL,
    ativo BOOLEAN NOT NULL DEFAULT TRUE,
    perfil VARCHAR(20) NOT NULL DEFAULT 'atendente',
    criado_em TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS cni (
    id SERIAL PRIMARY KEY,
    documento VARCHAR(20) NOT NULL,
    nome VARCHAR(200) NOT NULL,
    cpf VARCHAR(20),
    email VARCHAR(254),
    numero VARCHAR(30),
    dataagendamento DATE NOT NULL,
    localidade VARCHAR(50)
);

CREATE TABLE IF NOT EXISTS te (
    id SERIAL PRIMARY KEY,
    documento VARCHAR(20) NOT NULL,
    nome VARCHAR(200) NOT NULL,
    cpf VARCHAR(20),
    email VARCHAR(254),
    numero VARCHAR(30),
    dataagendamento DATE NOT NULL,
    localidade VARCHAR(50)
);

CREATE TABLE IF NOT EXISTS auditoria (
    id SERIAL PRIMARY KEY,
    usuario VARCHAR(100) NOT NULL,
    tabela VARCHAR(50) NOT NULL,
    acao VARCHAR(50) NOT NULL,
    registro_id INTEGER,
    dados_anteriores JSONB,
    dados_novos JSONB,
    ip VARCHAR(45),
    data_hora TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_cni_data ON cni (dataagendamento);
CREATE INDEX IF NOT EXISTS idx_cni_cpf ON cni (cpf);
CREATE INDEX IF NOT EXISTS idx_cni_email_normalized ON cni (lower(btrim(email)));
CREATE UNIQUE INDEX IF NOT EXISTS idx_cni_cpf_normalized_unique
    ON cni ((regexp_replace(COALESCE(cpf, ''), '[^0-9]', '', 'g')))
    WHERE regexp_replace(COALESCE(cpf, ''), '[^0-9]', '', 'g') <> '';
CREATE INDEX IF NOT EXISTS idx_cni_nome ON cni (nome);
CREATE INDEX IF NOT EXISTS idx_te_data ON te (dataagendamento);
CREATE INDEX IF NOT EXISTS idx_te_cpf ON te (cpf);
CREATE INDEX IF NOT EXISTS idx_te_email_normalized ON te (lower(btrim(email)));
CREATE UNIQUE INDEX IF NOT EXISTS idx_te_cpf_normalized_unique
    ON te ((regexp_replace(COALESCE(cpf, ''), '[^0-9]', '', 'g')))
    WHERE regexp_replace(COALESCE(cpf, ''), '[^0-9]', '', 'g') <> '';
CREATE INDEX IF NOT EXISTS idx_te_nome ON te (nome);
CREATE INDEX IF NOT EXISTS idx_auditoria_data ON auditoria (data_hora DESC);

CREATE TABLE IF NOT EXISTS fechamentos_mensais (
    id SERIAL PRIMARY KEY,
    ano INTEGER NOT NULL,
    mes INTEGER NOT NULL,
    total_agendamentos INTEGER NOT NULL DEFAULT 0,
    total_cni INTEGER NOT NULL DEFAULT 0,
    total_te INTEGER NOT NULL DEFAULT 0,
    caminho_pdf TEXT,
    status VARCHAR(20) NOT NULL DEFAULT 'gerado',
    criado_em TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    atualizado_em TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (ano, mes),
    CONSTRAINT fechamentos_mes_valido CHECK (mes BETWEEN 1 AND 12)
);

CREATE TABLE IF NOT EXISTS feriados (
    id SERIAL PRIMARY KEY,
    data_feriado DATE UNIQUE NOT NULL,
    nome VARCHAR(200) NOT NULL,
    criado_em TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);
