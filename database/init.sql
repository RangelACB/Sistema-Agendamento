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
    numero VARCHAR(30),
    dataagendamento DATE NOT NULL,
    localidade VARCHAR(50)
);

CREATE TABLE IF NOT EXISTS te (
    id SERIAL PRIMARY KEY,
    documento VARCHAR(20) NOT NULL,
    nome VARCHAR(200) NOT NULL,
    cpf VARCHAR(20),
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
CREATE INDEX IF NOT EXISTS idx_cni_nome ON cni (nome);
CREATE INDEX IF NOT EXISTS idx_te_data ON te (dataagendamento);
CREATE INDEX IF NOT EXISTS idx_te_cpf ON te (cpf);
CREATE INDEX IF NOT EXISTS idx_te_nome ON te (nome);
CREATE INDEX IF NOT EXISTS idx_auditoria_data ON auditoria (data_hora DESC);
