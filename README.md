# Sistema-Agendamento

Relatório Técnico – Sistema de Agendamento Web

O Sistema de Agendamento Web foi desenvolvido com o objetivo de otimizar e organizar o processo de marcação de atendimentos, como emissão de CNI e Título de Eleitor, de forma simples, rápida e totalmente online.

Ele permite que o usuário faça login com segurança, realize novos agendamentos, consulte, atualize e exclua registros, gere relatórios em PDF com os agendamentos filtrados por data, por nome e acesse informações diretamente pelo navegador, sem necessidade de instalação local.

Linguagens e Tecnologias Utilizadas
Backend: Python (Flask Framework) – responsável por processar requisições, lidar com formulários, validações e conexão com o banco de dados.

Banco de Dados: PostgreSQL – sistema de gerenciamento de banco de dados relacional usado para armazenar os agendamentos e informações dos usuários.

Frontend: HTML5, CSS3 e JavaScript – linguagens utilizadas para criar a interface visual do sistema, com design responsivo e scripts interativos.

Relatórios: ReportLab (Python) – biblioteca usada para gerar relatórios em formato PDF com personalização e exportação de dados.

Principais Funcionalidades
• Autenticação de usuários (login e sessão segura).
• Cadastro e edição de agendamentos com validação automática de CPF.
• Consulta dinâmica de registros com filtros de data e nome.
• Exportação para PDF de forma organizada, formatada e separadas por localidade.

Objetivo do Projeto
Fornecer uma ferramenta prática para controle e gerenciamento de agendamentos, visando reduzir filas e tempo de espera, facilitar a gestão de atendimentos e centralizar informações em um sistema digital seguro e intuitivo.

Autor
Rangel Andrade Cunha Bertoldo
Desenvolvedor responsável pela concepção, programação e implementação completa do sistema.
Atuou em todas as etapas do projeto — desde a criação da interface até a integração com o banco de dados e geração dos relatórios.

## Executando o projeto

1. Crie o ambiente virtual:
   ```bat
   python -m venv .venv
   .venv\Scripts\activate
   ```
2. Instale as dependências:
   ```bat
   python -m pip install -r requirements.txt
   ```
3. Copie `.env.example` para `.env`, configure `SECRET_KEY`, `ADMIN_USERS`, `POSTGRES_ADMIN_PASSWORD` e as credenciais do PostgreSQL.
4. Crie o banco e aplique o esquema inicial (para uma instalação nova):
   ```bat
   psql -U postgres -d agenda -f database\init.sql
   ```
   Para uma instalação existente, aplique `database\migrate.sql` com uma conta administrativa.
5. Provisione a conta limitada usada pelo site:
   ```bat
   python database\provision_app_role.py
   ```
   O script grava a conta administrativa em `.env.admin` e altera `.env` para usar `agenda_app`. Mantenha ambos fora do Git.
6. Execute:
   ```bat
   python agenda\app.py
   ```
7. Execute os testes:
   ```bat
   python -m unittest discover -s tests -v
   ```

## Publicação com Docker

1. Crie o arquivo `.env` a partir de `.env.example`.
2. Defina senhas fortes e diferentes em `DB_PASSWORD`, `POSTGRES_ADMIN_PASSWORD` e `SECRET_KEY`. O serviço de banco cria a conta `agenda_app` com permissões limitadas na primeira inicialização.
3. Execute:
   ```bat
   docker compose up -d --build
   ```
4. O sistema ficará disponível em `http://localhost:5000`.
5. O padrão é modo piloto: use apenas dados fictícios até publicar por HTTPS, ativar `SESSION_COOKIE_SECURE=true` e definir `PILOT_MODE=false`.
6. O fechamento mensal/exclusão automática fica desativado (`MONTHLY_CLOSING_ENABLED=false`) até a Prefeitura definir uma política de retenção.

## Acesso por outros computadores na mesma rede

1. Inicie o servidor neste computador.
2. Descubra o IPv4 local com `ipconfig` (por exemplo, `192.168.1.22`).
3. Nos outros computadores da mesma rede, abra `http://IP-DO-SERVIDOR:5000`.
4. O firewall precisa permitir a porta TCP 5000 apenas na rede privada/local.

Não exponha diretamente esta porta à internet. Para acesso externo, publique atrás de HTTPS e configure um proxy ou plataforma de hospedagem. A aplicação grava sessões e relatórios em `agenda/instance` localmente ou no volume Docker `app_data`; proteja esses diretórios e mantenha cópias de segurança controladas.

## Verificação de acesso por e-mail

Novos agendamentos exigem um e-mail. Em “Meus agendamentos”, a pessoa informa CPF e o mesmo e-mail cadastrado; o sistema envia um código temporário (10 minutos) antes de mostrar os registros. Para Gmail, configure `SMTP_USERNAME` com a conta remetente e `SMTP_PASSWORD` com uma senha de app do Google (a conta precisa ter a verificação em duas etapas ativada) — nunca coloque essa senha no código nem a envie pelo chat. O SMTP usa TLS na porta 587 por padrão.

Registros antigos não têm e-mail. Um administrador deve confirmar a identidade da pessoa e preencher o e-mail em **Editar agendamento** antes que ela possa usar a consulta por e-mail. Para Docker, as mesmas variáveis `SMTP_*` devem estar no `.env`.

