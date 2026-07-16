# Marcenaria Gerenciador Pro
Sistema de gestão voltado para marcenarias, focado no controle de produção (Kanban), estoque de materiais e rastreabilidade de custos.

🚀 Funcionalidades Principais
	Gestão de Produção (Kanban): Fluxo de trabalho visual com controle de tempo (cronômetro) para cada etapa da produção.
	Controle de Estoque: Cadastro de materiais com alerta de saldo mínimo e registro histórico de movimentações (Entradas/Saídas).
	Conferência de PDF: Extração automática de itens a partir de arquivos PDF de projetos.
	Histórico e Logs: Registro de todas as atividades de produção para análise de produtividade e histórico de clientes.
	Segurança: Acesso restrito por níveis (Admin/Estoque) e sistema de backup simples do banco de dados.

🛠️ Tecnologias Utilizadas
	Backend: Python com Flask
	Banco de Dados: SQLite com SQLAlchemy
	Migrações: Flask-Migrate (Alembic)
	Frontend: Bootstrap 5, Jinja2 Templates e JavaScript puro (Custom Theme)
	PDF: pypdf para leitura de documentos

📦 Como Instalar e Rodar
	Clone o repositório:
	git clone https://github.com/MateusDamasceno05/Marcenaria-PCP.git
	cd Marcenaria-PCP

Crie e ative um ambiente virtual:
python -m venv venv
# Windows:
.\venv\Scripts\activate
# Linux/Mac:
source venv/bin/activate

Instale as dependências:
pip install -r requirements.txt
Prepare o Banco de Dados:
flask db upgrade

Inicie o sistema:
python app.py
Acesse em: http://localhost:5000
