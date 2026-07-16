import os
import re
import smtplib
from flask import Flask, render_template, request, redirect, url_for, session, flash, send_from_directory, abort, send_file
from flask_sqlalchemy import SQLAlchemy
from flask_migrate import Migrate
from pypdf import PdfReader
from werkzeug.utils import secure_filename
from datetime import datetime, time, timedelta
from email.mime.multipart import MIMEMultipart
from email.mime.base import MIMEBase
from email.mime.text import MIMEText
from email import encoders

app = Flask(__name__)
app.secret_key = 'chave_secreta_marcenaria_2024'
banco_url = os.environ.get('DATABASE_URL', 'sqlite:///estoque.db')
if banco_url.startswith("postgres://"):
    banco_url = banco_url.replace("postgres://", "postgresql://", 1)
app.config['SQLALCHEMY_DATABASE_URI'] = banco_url
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False

# --- CONFIGURAÇÃO DE UPLOAD SEGURA ---
BASE_DIR = os.path.abspath(os.path.dirname(__file__))
UPLOAD_FOLDER = os.path.join(BASE_DIR, 'arquivos_clientes')
app.config['UPLOAD_FOLDER'] = UPLOAD_FOLDER
os.makedirs(UPLOAD_FOLDER, exist_ok=True)

db = SQLAlchemy(app)
migrate = Migrate(app, db)

# --- MODELOS ---
class Etapa(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    nome = db.Column(db.String(50), nullable=False)
    ordem = db.Column(db.Integer, nullable=False)

class Usuario(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    nome = db.Column(db.String(50), nullable=False, unique=True)
    senha = db.Column(db.String(20), nullable=False)
    setor = db.Column(db.String(20), default="Admin") 

class Material(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    nome = db.Column(db.String(100), nullable=False)
    saldo = db.Column(db.Float, default=0)
    minimo = db.Column(db.Float, default=0)
    unidade = db.Column(db.String(10))

class Projeto(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    cliente = db.Column(db.String(100), nullable=False)
    status_global = db.Column(db.String(20), default='Ativo')
    arquivo_pdf = db.Column(db.String(200), nullable=True)
    tarefas = db.relationship('Tarefa', backref='projeto', lazy=True, cascade="all, delete-orphan")

class Tarefa(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    projeto_id = db.Column(db.Integer, db.ForeignKey('projeto.id'), nullable=False)
    etapa = db.Column(db.String(50))
    status = db.Column(db.String(20), default='Aguardando')
    inicio_tarefa = db.Column(db.DateTime)
    tipo = db.Column(db.String(20), default='padrao')

class LogProducao(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    projeto_id = db.Column(db.Integer, db.ForeignKey('projeto.id'))
    etapa = db.Column(db.String(50))
    usuario_nome = db.Column(db.String(50))
    data_inicio = db.Column(db.DateTime)
    data_fim = db.Column(db.DateTime)
    duracao_minutos = db.Column(db.Integer)
    status_final = db.Column(db.String(20))

class Movimentacao(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    tipo = db.Column(db.String(10))
    quantidade = db.Column(db.Float)
    data = db.Column(db.DateTime, default=datetime.now)
    material_id = db.Column(db.Integer, db.ForeignKey('material.id'))
    projeto_id = db.Column(db.Integer, db.ForeignKey('projeto.id'), nullable=True)
    usuario_nome = db.Column(db.String(50))
    material = db.relationship('Material', backref='movimentacoes')
    projeto = db.relationship('Projeto', backref='movimentacoes')

# --- LÓGICA DE HORÁRIO ÚTIL ---
def calcular_minutos_uteis(inicio, fim):
    if not inicio or not fim: return 0
    H_IN, M_IN = 7, 15
    H_OUT, M_OUT = 17, 30
    A_IN_H, A_IN_M = 11, 15
    A_OUT_H, A_OUT_M = 12, 45
    total = 0; atual = inicio
    while atual.date() <= fim.date():
        if atual.weekday() < 5:
            lim_in = datetime.combine(atual.date(), time(H_IN, M_IN))
            lim_out = datetime.combine(atual.date(), time(H_OUT, M_OUT))
            p_a = max(atual, lim_in); p_b = min(fim, lim_out)
            if p_a < p_b:
                delta = (p_b - p_a).total_seconds() / 60
                alm_in = datetime.combine(atual.date(), time(A_IN_H, A_IN_M))
                alm_out = datetime.combine(atual.date(), time(A_OUT_H, A_OUT_M))
                i_a = max(p_a, alm_in); i_b = min(p_b, alm_out)
                if i_a < i_b: delta -= (i_b - i_a).total_seconds() / 60
                total += delta
        atual = datetime.combine(atual.date() + timedelta(days=1), time(H_IN, M_IN))
    return int(total)

# --- AUXILIARES E PERMISSÕES ---
def login_required(): return 'usuario' in session
def is_admin(): return session.get('setor') == "Admin"
def tem_acesso_estoque(): return session.get('setor') in ["Admin", "Estoque"]

with app.app_context():
    db.create_all()

# --- HISTÓRICO GERAL ---
@app.route('/historico_clientes')
def historico_clientes():
    if not tem_acesso_estoque(): return redirect(url_for('index'))
    return render_template('historico_clientes.html', projetos=Projeto.query.filter_by(status_global='Arquivado').all())

@app.route('/historico_producao/<int:id>')
def historico_producao(id):
    p = Projeto.query.get_or_404(id)
    logs = LogProducao.query.filter_by(projeto_id=id).all()
    return render_template('historico_producao.html', projeto=p, logs=logs)

@app.context_processor
def inject_user_data():
    return dict(is_admin=is_admin(), tem_acesso_estoque=tem_acesso_estoque(),
                usuario=session.get('usuario'), setor_usuario=session.get('setor'))

# --- ROTAS DE SEGURANÇA E BACKUP ---
@app.route('/uploads/<filename>')
def uploaded_file(filename):
    if not login_required(): return redirect(url_for('login'))
    return send_from_directory(app.config['UPLOAD_FOLDER'], filename)

@app.route('/admin/baixar_db')
def baixar_db():
    if not is_admin(): return redirect(url_for('index'))
    db_path = os.path.join(app.instance_path, 'estoque.db')
    try:
        return send_file(db_path, as_attachment=True, download_name=f"backup_estoque_{datetime.now().strftime('%Y%m%d')}.db")
    except FileNotFoundError:
        flash("Arquivo de banco de dados não encontrado na pasta instance.", "danger")
        return redirect(url_for('admin_usuarios'))

@app.route('/admin/email_backup')
def email_backup():
    if not is_admin(): return redirect(url_for('index'))
    REMETENTE = "seu_email@gmail.com"
    SENHA_APP = "xxxx xxxx xxxx xxxx"
    try:
        msg = MIMEMultipart()
        msg['From'] = REMETENTE; msg['To'] = REMETENTE
        msg['Subject'] = f"Backup Marcenaria - {datetime.now().strftime('%d/%m/%Y')}"
        msg.attach(MIMEText("Backup automático do banco de dados estoque.db", 'plain'))
        filepath = os.path.join(app.instance_path, "estoque.db")
        with open(filepath, "rb") as f:
            part = MIMEBase('application', 'octet-stream')
            part.set_payload(f.read())
            encoders.encode_base64(part)
            part.add_header('Content-Disposition', f"attachment; filename=estoque.db")
            msg.attach(part)
        server = smtplib.SMTP('smtp.gmail.com', 587)
        server.starttls(); server.login(REMETENTE, SENHA_APP)
        server.sendmail(REMETENTE, REMETENTE, msg.as_string()); server.quit()
        flash("Backup enviado com sucesso!", "success")
    except Exception as e: flash(f"Erro no backup: {e}", "danger")
    return redirect(url_for('admin_usuarios'))

# --- ROTAS DE LOGIN ---
@app.route('/')
def index():
    if not login_required(): return redirect(url_for('login'))
    return render_template('index.html')

@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        user = Usuario.query.filter_by(nome=request.form.get('usuario')).first()
        if user and user.senha == request.form.get('senha'):
            session['usuario'] = user.nome; session['setor'] = user.setor
            return redirect(url_for('index'))
        flash("Dados incorretos", "danger")
    return render_template('login.html', usuarios=Usuario.query.all())

@app.route('/logout')
def logout(): session.clear(); return redirect(url_for('login'))

# --- PRODUÇÃO E KANBAN ---
@app.route('/producao')
def producao():
    if not login_required(): return redirect(url_for('login'))
    etapas = Etapa.query.order_by(Etapa.ordem).all()
    ultima = etapas[-1].nome if etapas else ""
    tarefas = Tarefa.query.join(Projeto).filter(Projeto.status_global == 'Ativo', Tarefa.status != 'Finalizado').all()
    projetos_ativos = Projeto.query.filter_by(status_global='Ativo').all()
    return render_template('producao.html', etapas=etapas, tarefas=tarefas, projetos=projetos_ativos, ultima_etapa_nome=ultima)

# --- EDIÇÃO DE CLIENTE (KANBAN) ---
@app.route('/editar_projeto/<int:id>', methods=['GET', 'POST'])
def editar_projeto(id):
    if not is_admin(): return redirect(url_for('producao'))
    p = Projeto.query.get_or_404(id)
    etapas = Etapa.query.order_by(Etapa.ordem).all()
    if request.method == 'POST':
        p.cliente = request.form.get('nome')
        p.status_global = request.form.get('status')
        for t in p.tarefas:
            nova = request.form.get(f'etapa_tarefa_{t.id}')
            if nova and nova != t.etapa: 
                t.etapa = nova
                t.status = 'Aguardando'
                t.inicio_tarefa = None
        db.session.commit()
        flash("Projeto atualizado!", "success")
        return redirect(url_for('producao'))
    return render_template('editar_cliente.html', projeto=p, etapas=etapas)

@app.route('/admin/excluir_projeto/<int:id>')
def excluir_projeto(id):
    if not is_admin(): return "Negado"
    p = Projeto.query.get_or_404(id)
    LogProducao.query.filter_by(projeto_id=id).delete()
    Tarefa.query.filter_by(projeto_id=id).delete()
    db.session.delete(p)
    db.session.commit()
    flash("Cliente excluído!", "success")
    return redirect(url_for('producao'))

@app.route('/novo_cliente', methods=['POST'])
def novo_cliente():
    if not is_admin(): return redirect(url_for('producao'))
    p = Projeto(cliente=request.form.get('nome_cliente'))
    db.session.add(p); db.session.commit()
    e = Etapa.query.order_by(Etapa.ordem).first()
    if e: db.session.add(Tarefa(projeto_id=p.id, etapa=e.nome)); db.session.commit()
    return redirect(url_for('producao'))

@app.route('/adicionar_tarefa_extra', methods=['POST'])
def adicionar_tarefa_extra():
    if not is_admin(): return redirect(url_for('producao'))
    db.session.add(Tarefa(projeto_id=request.form.get('projeto_id'), etapa=request.form.get('etapa_nome'), tipo='extra'))
    db.session.commit(); flash("Etapa extra adicionada!", "success")
    return redirect(url_for('producao'))

@app.route('/controle_tarefa/<int:id>/<acao>')
def controle_tarefa(id, acao):
    t = Tarefa.query.get(id); agora = datetime.now()
    if not is_admin() and session.get('setor', '').lower() != t.etapa.lower():
        flash("Acesso Negado à etapa", "danger"); return redirect(url_for('producao'))
    
    if acao == 'iniciar': 
        t.status = 'Andamento'; t.inicio_tarefa = agora
    
    elif acao == 'pausar':
        duracao = calcular_minutos_uteis(t.inicio_tarefa, agora)
        db.session.add(LogProducao(projeto_id=t.projeto_id, etapa=t.etapa, usuario_nome=session['usuario'], 
                        data_inicio=t.inicio_tarefa, data_fim=agora, duracao_minutos=duracao, status_final='Pausado'))
        t.status = 'Pausado'; t.inicio_tarefa = None
        
    elif acao == 'concluir':
        # 1. Registra o Log (apenas se não existir para esta etapa)
        ja_concluida = LogProducao.query.filter_by(projeto_id=t.projeto_id, etapa=t.etapa, status_final='Concluido').first()
        if not ja_concluida:
            duracao = calcular_minutos_uteis(t.inicio_tarefa, agora)
            db.session.add(LogProducao(projeto_id=t.projeto_id, etapa=t.etapa, usuario_nome=session['usuario'], 
                            data_inicio=t.inicio_tarefa, data_fim=agora, duracao_minutos=duracao, status_final='Concluido'))
        
        # 2. Lógica de Evolução (Pula as já feitas)
        if t.tipo == 'extra':
            t.status = 'Finalizado'
        else:
            etapas_objs = Etapa.query.order_by(Etapa.ordem).all()
            etapas_nomes = [e.nome for e in etapas_objs]
            
            # Encontra o índice da etapa atual
            idx_atual = etapas_nomes.index(t.etapa)
            
            # Procura a próxima etapa que AINDA NÃO tem log de conclusão
            proxima_etapa = None
            for i in range(idx_atual + 1, len(etapas_nomes)):
                etapa_check = etapas_nomes[i]
                log_check = LogProducao.query.filter_by(projeto_id=t.projeto_id, etapa=etapa_check, status_final='Concluido').first()
                if not log_check:
                    proxima_etapa = etapa_check
                    break
            
            if proxima_etapa:
                t.etapa = proxima_etapa
                t.status = 'Aguardando'
                t.inicio_tarefa = None
            else:
                # Se não tem mais etapas para frente, finaliza
                t.status = 'Finalizado'

        # 3. Finaliza projeto se tudo foi concluído
        p = Projeto.query.get(t.projeto_id)
        pendentes = Tarefa.query.filter_by(projeto_id=t.projeto_id).filter(Tarefa.status != 'Finalizado').count()
        if pendentes == 0: 
            p.status_global = 'Arquivado'

    db.session.commit(); return redirect(url_for('producao'))

# --- DETALHES DO CLIENTE E MATERIAIS ---
@app.route('/projeto/<int:id>', methods=['GET', 'POST'])
def detalhe_projeto(id):
    if not login_required(): return redirect(url_for('login'))
    projeto = Projeto.query.get(id); origem = request.args.get('origem')
    if request.method == 'POST':
        if 'file' in request.files:
            f = request.files['file']
            if f.filename:
                name = secure_filename(f.filename)
                f.save(os.path.join(app.config['UPLOAD_FOLDER'], name))
                projeto.arquivo_pdf = name; db.session.commit()
        elif 'material_id' in request.form:
            m = Material.query.get(int(request.form.get('material_id')))
            q = float(request.form.get('quantidade'))
            if m.saldo >= q:
                m.saldo -= q
                db.session.add(Movimentacao(tipo='saida', quantidade=q, material_id=m.id, projeto_id=id, usuario_nome=session['usuario']))
                db.session.commit(); flash("Material lançado!", "success")
            else: flash("Saldo insuficiente!", "danger")
        return redirect(url_for('detalhe_projeto', id=id, origem=origem))
    
    itens_pdf = None
    if projeto.arquivo_pdf:
        try:
            reader = PdfReader(os.path.join(app.config['UPLOAD_FOLDER'], projeto.arquivo_pdf))
            txt = "".join([p.extract_text() for p in reader.pages])
            matches = re.findall(r'(\d+)\s+(.+?)\s+(\d+,\d+)\s+(un|mm|chapa)', txt)
            itens_pdf = [{"qtd": m[0], "nome": m[1], "unidade": m[3]} for m in matches]
        except: pass
    materiais = Material.query.order_by(Material.nome).all()
    historico = Movimentacao.query.filter_by(projeto_id=id).order_by(Movimentacao.data.desc()).all()
    return render_template('projeto.html', projeto=projeto, materiais=materiais, historico=historico, itens_pdf=itens_pdf)

# --- ROTAS DE CONFERÊNCIA E BAIXA ---
@app.route('/projeto/<int:id>/conferir_lista')
def conferir_lista(id):
    projeto = Projeto.query.get_or_404(id)
    if not projeto.arquivo_pdf:
        flash("Nenhum arquivo PDF encontrado neste projeto.", "danger")
        return redirect(url_for('detalhe_projeto', id=id))

    filepath = os.path.join(app.config['UPLOAD_FOLDER'], projeto.arquivo_pdf)
    reader = PdfReader(filepath)
    txt = "".join([p.extract_text() for p in reader.pages])

    regex = r'([A-Za-z0-9_ ]+)\s+(?:[0-9.]+\s+){2,3}(UN|M)\s+([0-9.]+)'
    matches = re.findall(regex, txt)

    itens_extraidos = []
    for m in matches:
        nome = m[0].strip().replace('_', ' ')
        unidade = m[1]
        qtd = float(m[2])
        db_material = Material.query.filter_by(nome=nome).first()
        itens_extraidos.append({
            "nome": nome,
            "unidade": unidade,
            "qtd": qtd,
            "existe": db_material is not None,
            "saldo_atual": db_material.saldo if db_material else 0
        })

    return render_template('conferencia.html', itens=itens_extraidos, projeto_id=id)

@app.route('/processar_baixa', methods=['POST'])
def processar_baixa():
    projeto_id = request.form.get('projeto_id')
    selecionados = request.form.getlist('itens_selecionados')
    
    for item in selecionados:
        nome, qtd = item.split('|')
        mat = Material.query.filter_by(nome=nome).first()
        if not mat:
            mat = Material(nome=nome, saldo=0, minimo=5, unidade='un')
            db.session.add(mat)
            db.session.commit()
        
        mat.saldo -= float(qtd)
        db.session.add(Movimentacao(tipo='saida', quantidade=qtd, material_id=mat.id, projeto_id=projeto_id, usuario_nome=session['usuario']))
    
    db.session.commit()
    flash("Baixa realizada com sucesso!", "success")
    return redirect(url_for('detalhe_projeto', id=projeto_id))

# --- GESTÃO DE USUÁRIOS, ETAPAS E ESTOQUE ---
@app.route('/admin/usuarios', methods=['GET', 'POST'])
def admin_usuarios():
    if not is_admin(): return redirect(url_for('index'))
    if request.method == 'POST':
        tipo = request.form.get('tipo')
        if tipo == 'novo':
            if not Usuario.query.filter_by(nome=request.form.get('nome')).first():
                db.session.add(Usuario(nome=request.form.get('nome'), senha=request.form.get('senha'), setor=request.form.get('setor')))
        elif tipo == 'deletar':
            u = Usuario.query.get(request.form.get('id_user'))
            if u.nome != 'admin': db.session.delete(u)
        db.session.commit()
    return render_template('admin.html', usuarios=Usuario.query.all(), etapas=Etapa.query.order_by(Etapa.ordem).all())

@app.route('/admin/editar_usuario/<int:id>', methods=['GET', 'POST'])
def editar_usuario(id):
    if not is_admin(): return redirect(url_for('index'))
    u = Usuario.query.get_or_404(id)
    # Apenas pegamos as etapas para o select, sem complicações
    lista_etapas = Etapa.query.order_by(Etapa.ordem).all()
    
    if request.method == 'POST':
        u.nome = request.form.get('nome')
        u.setor = request.form.get('setor')
        senha = request.form.get('senha')
        if senha and senha.strip() != "":
            u.senha = senha
        db.session.commit()
        flash("Usuário atualizado!", "success")
        return redirect(url_for('admin_usuarios'))
    
    return render_template('editar_usuario.html', u=u, etapas=lista_etapas)

@app.route('/admin/etapas', methods=['GET', 'POST'])
def admin_etapas():
    if not is_admin(): return redirect(url_for('index'))
    if request.method == 'POST':
        if request.form.get('tipo') == 'nova':
            db.session.add(Etapa(nome=request.form.get('nome'), ordem=int(request.form.get('ordem'))))
        elif request.form.get('tipo') == 'deletar':
            db.session.delete(Etapa.query.get(request.form.get('id_etapa')))
        db.session.commit()
    return render_template('admin_etapas.html', etapas=Etapa.query.order_by(Etapa.ordem).all())

@app.route('/admin/editar_etapa/<int:id>', methods=['GET', 'POST'])
def editar_etapa(id):
    if not is_admin(): return redirect(url_for('index'))
    e = Etapa.query.get_or_404(id)
    if request.method == 'POST':
        e.nome = request.form.get('nome')
        e.ordem = int(request.form.get('ordem'))
        db.session.commit()
        return redirect(url_for('admin_etapas'))
    return render_template('editar_etapa.html', e=e)

@app.route('/estoque', methods=['GET', 'POST'])
def estoque():
    if not tem_acesso_estoque(): return redirect(url_for('index'))
    if request.method == 'POST':
        db.session.add(Material(nome=request.form.get('nome'), saldo=float(request.form.get('saldo')), minimo=float(request.form.get('minimo')), unidade=request.form.get('unidade')))
        db.session.commit()
    return render_template('estoque.html', materiais=Material.query.all())

@app.route('/entrada_estoque', methods=['POST'])
def entrada_estoque():
    material_id = request.form.get('material_id')
    quantidade = float(request.form.get('quantidade'))
    m = Material.query.get(material_id)
    if m:
        m.saldo += quantidade
        db.session.add(Movimentacao(tipo='entrada', quantidade=quantidade, material_id=m.id, usuario_nome=session.get('usuario', 'Admin')))
        db.session.commit()
        flash(f"Entrada de {quantidade} {m.unidade} registrada!", "success")
    return redirect(url_for('estoque'))

@app.route('/material/<int:id>')
def historico_material(id):
    mat = Material.query.get_or_404(id)
    hist = Movimentacao.query.filter_by(material_id=id).order_by(Movimentacao.data.desc()).all()
    return render_template('historico_material.html', material=mat, historico=hist)

# --- INICIALIZAÇÃO ---
def init_db():
    with app.app_context():
        db.create_all()

        # 1. Cria Usuários Padrão
        usuarios = [
            ('admin', '123', 'Admin'),
            ('estoque', '123', 'Estoque'),
            ('corte', '123', 'Corte'),
            ('borda', '123', 'Borda'),
            ('montagem', '123', 'Montagem'),
            ('finalizacao', '123', 'Finalização')
        ]
        for nome, senha, setor in usuarios:
            if not Usuario.query.filter_by(nome=nome).first():
                db.session.add(Usuario(nome=nome, senha=senha, setor=setor))

        # 2. Cria Etapas
        if not Etapa.query.first():
            etapas = [("Corte", 1), ("Borda", 2), ("Montagem", 3), ("Finalização", 4)]
            for nome, ordem in etapas:
                db.session.add(Etapa(nome=nome, ordem=ordem))
        
        db.session.commit()

        # 3. Cria Materiais (20 itens de marcenaria)
        if not Material.query.first():
            materiais = [
                ('Parafuso 3.5x16mm', 1000, 200, 'un'), ('Parafuso 3.5x40mm', 150, 200, 'un'), # Abaixo do mínimo
                ('Parafuso 4.0x50mm', 500, 100, 'un'), ('Corrediça Telescópica 350mm', 20, 50, 'un'), # Abaixo
                ('Corrediça Telescópica 450mm', 80, 40, 'un'), ('Dobradiça Caneco 35mm', 300, 100, 'un'),
                ('Dobradiça Caneco c/ Amortecedor', 40, 100, 'un'), # Abaixo
                ('Cola de Contato (Lata)', 5, 2, 'un'), ('Fita de Borda 22mm (Branca)', 100, 50, 'm'),
                ('Fita de Borda 22mm (Preta)', 20, 50, 'm'), # Abaixo
                ('Cavilha 6mm', 2000, 500, 'un'), ('Cavilha 8mm', 1000, 500, 'un'),
                ('Puxador Perfil Alumínio', 30, 20, 'un'), ('Cantoneira Zamac', 200, 100, 'un'),
                ('Suporte Prateleira', 500, 200, 'un'), ('Perfil Puxador Gola', 10, 5, 'm'),
                ('Pistão a Gás 80N', 10, 20, 'un'), # Abaixo
                ('MDF Branco 15mm', 10, 5, 'chapa'), ('MDF Amadeirado 15mm', 2, 5, 'chapa'), # Abaixo
                ('Tapafuro Adesivo', 500, 100, 'un')
            ]
            for nome, saldo, minimo, unidade in materiais:
                db.session.add(Material(nome=nome, saldo=saldo, minimo=minimo, unidade=unidade))
            db.session.commit()

        # 4. Cria Cliente Teste
        if not Projeto.query.filter_by(cliente='Cliente Exemplo').first():
            p = Projeto(cliente='Cliente Exemplo')
            db.session.add(p)
            db.session.commit()
            primeira_etapa = Etapa.query.order_by(Etapa.ordem).first()
            if primeira_etapa:
                db.session.add(Tarefa(projeto_id=p.id, etapa=primeira_etapa.nome, tipo='padrao'))
                db.session.commit()

init_db()

if __name__ == '__main__':
    init_db()
    app.run(debug=True, host='0.0.0.0', port=5000)