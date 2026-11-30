-- Architects available to Agent 2. Only marcor0311 is a real GitHub account;
-- the others are demo placeholders that must fail GitHub verification.
CREATE TABLE IF NOT EXISTS workflow_architects (
    id VARCHAR(64) PRIMARY KEY,
    name VARCHAR(160) NOT NULL,
    github_login VARCHAR(39) NOT NULL UNIQUE,
    active INTEGER NOT NULL DEFAULT 1
);

INSERT INTO workflow_architects (id, name, github_login, active) VALUES
    ('marco-rodriguez', 'Marco Rodríguez', 'marcor0311', 1),
    ('tomas-hidalgo', 'Tomás Hidalgo', 'usuario-no-valido-2', 1),
    ('tomas-azofeifa', 'Tomás Azofeifa', 'usuario-no-valido-3', 1),
    ('david-montero', 'David Montero', 'usuario-no-valido-4', 1)
ON CONFLICT (id) DO NOTHING;
