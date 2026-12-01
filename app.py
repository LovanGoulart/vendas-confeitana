from flask import Flask, render_template, request, redirect, url_for, session, jsonify, flash
from flask_sqlalchemy import SQLAlchemy
from datetime import datetime, date, timedelta
from functools import wraps
import os
from flask import Response, abort
from resumo_anual import calcular, tabela_excel
import sqlite3

app = Flask(__name__)
app.secret_key = 'sistema_doces_2024_seguro'

# Configuracao do SQLite
BASE_DIR = os.path.abspath(os.path.dirname(__file__))
DB_PATH = os.path.join(BASE_DIR, 'doces.db')
app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///' + DB_PATH
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False

db = SQLAlchemy(app)

# ==================== MIGRACAO AUTOMATICA ====================
def executar_migracao():
    """Adiciona coluna fiado_id se nao existir e vincula vendas fiadas existentes"""
    if not os.path.exists(DB_PATH):
        return

    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()

    cursor.execute("PRAGMA table_info(vendas)")
    colunas = [col[1] for col in cursor.fetchall()]

    if 'fiado_id' in colunas:
        conn.close()
        return

    print("[MIGRACAO] Adicionando coluna fiado_id...")
    cursor.execute("ALTER TABLE vendas ADD COLUMN fiado_id INTEGER")

    cursor.execute("SELECT id, cliente, produto_nome, total, data_iso FROM vendas WHERE is_fiado = 1")
    vendas_fiadas = cursor.fetchall()

    for venda_id, cliente, produto, total, data_iso in vendas_fiadas:
        cursor.execute("""
            SELECT id FROM fiados 
            WHERE cliente = ? AND produto = ? AND total = ? AND data_iso = ? AND pago = 0
            ORDER BY created_at DESC LIMIT 1
        """, (cliente, produto, total, data_iso))

        resultado = cursor.fetchone()
        if resultado:
            cursor.execute("UPDATE vendas SET fiado_id = ? WHERE id = ?", (resultado[0], venda_id))

    conn.commit()
    conn.close()
    print("[MIGRACAO] Concluida.")

# ==================== FUSO HORARIO BRASILIA (UTC-3) ====================
FUSO_BRASILIA = timedelta(hours=-3)

def agora_brasilia():
    return datetime.utcnow() + FUSO_BRASILIA

# ==================== MODELOS ====================

class Produto(db.Model):
    __tablename__ = 'produtos'
    id = db.Column(db.Integer, primary_key=True)
    nome = db.Column(db.String(100), nullable=False)
    preco = db.Column(db.Float, nullable=False)
    categoria = db.Column(db.String(50), default='')
    ativo = db.Column(db.Boolean, default=True)
    created_at = db.Column(db.DateTime, default=agora_brasilia)

class Venda(db.Model):
    __tablename__ = 'vendas'
    id = db.Column(db.Integer, primary_key=True)
    produto_id = db.Column(db.Integer, db.ForeignKey('produtos.id'), nullable=False)
    produto_nome = db.Column(db.String(100), nullable=False)
    cliente = db.Column(db.String(100), nullable=False)
    valor = db.Column(db.Float, nullable=False)
    quantidade = db.Column(db.Integer, default=1)
    total = db.Column(db.Float, nullable=False)
    data = db.Column(db.String(10), nullable=False)
    data_iso = db.Column(db.String(10), nullable=False)
    is_fiado = db.Column(db.Boolean, default=False)
    fiado_id = db.Column(db.Integer, db.ForeignKey('fiados.id'), nullable=True)
    created_at = db.Column(db.DateTime, default=agora_brasilia)

class Fiado(db.Model):
    __tablename__ = 'fiados'
    id = db.Column(db.Integer, primary_key=True)
    cliente = db.Column(db.String(100), nullable=False)
    produto = db.Column(db.String(100), nullable=False)
    valor = db.Column(db.Float, nullable=False)
    quantidade = db.Column(db.Integer, default=1)
    total = db.Column(db.Float, nullable=False)
    data = db.Column(db.String(10), nullable=False)
    data_iso = db.Column(db.String(10), nullable=False)
    pago = db.Column(db.Boolean, default=False)
    data_pagamento = db.Column(db.String(10), nullable=True)
    created_at = db.Column(db.DateTime, default=agora_brasilia)

# Criar tabelas e executar migracao
with app.app_context():
    db.create_all()
    executar_migracao()

ADMIN_USER = 'admin'
ADMIN_PASS = 'admin123'

def login_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if 'logged_in' not in session:
            return redirect(url_for('login'))
        return f(*args, **kwargs)
    return decorated_function

def get_data_atual_br():
    return agora_brasilia().strftime('%d/%m/%Y')

def get_data_atual_iso():
    return agora_brasilia().strftime('%Y-%m-%d')

def formatar_br(valor):
    return f"{valor:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")

@app.template_filter('moeda_br')
def moeda_br_filter(valor):
    return formatar_br(valor)

# ==================== ROTAS ====================

@app.route('/')
def index():
    if 'logged_in' in session:
        return redirect(url_for('vendas'))
    return redirect(url_for('login'))

@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        username = request.form.get('username')
        password = request.form.get('password')
        if username == ADMIN_USER and password == ADMIN_PASS:
            session['logged_in'] = True
            session['username'] = username
            return redirect(url_for('vendas'))
        else:
            flash('Usuario ou senha incorretos!', 'error')
    return render_template('login.html')

@app.route('/logout')
def logout():
    session.clear()
    return redirect(url_for('login'))

@app.route('/vendas')
@login_required
def vendas():
    produtos = Produto.query.filter_by(ativo=True).order_by(Produto.nome).all()
    data_atual = get_data_atual_br()
    data_iso = get_data_atual_iso()
    return render_template('vendas.html', produtos=produtos, data_atual=data_atual, data_iso=data_iso)

@app.route('/api/vendas', methods=['POST'])
@login_required
def api_vendas():
    data = request.get_json()
    is_fiado = data.get('fiado', False)
    produtos = data.get('produtos', [])

    vendas_criadas = []

    for p in produtos:
        venda = Venda(
            produto_id=int(p.get('produto_id')),
            produto_nome=p.get('produto_nome'),
            cliente=data.get('cliente').strip().lower(),
            valor=float(p.get('valor', 0)),
            quantidade=int(p.get('quantidade', 1)),
            total=float(p.get('total', 0)),
            data=data.get('data'),
            data_iso=data.get('data_iso'),
            is_fiado=is_fiado,
            fiado_id=None
        )
        db.session.add(venda)
        db.session.flush()

        if is_fiado:
            fiado = Fiado(
                cliente=data.get('cliente').strip().lower(),
                produto=p.get('produto_nome'),
                valor=float(p.get('valor', 0)),
                quantidade=int(p.get('quantidade', 1)),
                total=float(p.get('total', 0)),
                data=data.get('data'),
                data_iso=data.get('data_iso'),
                pago=False
            )
            db.session.add(fiado)
            db.session.flush()
            venda.fiado_id = fiado.id

        vendas_criadas.append({
            'id': venda.id,
            'produto_nome': venda.produto_nome,
            'cliente': venda.cliente,
            'total': venda.total,
            'quantidade': venda.quantidade,
            'fiado': is_fiado
        })

    db.session.commit()
    return jsonify({'success': True, 'vendas': vendas_criadas})

@app.route('/api/vendas/<int:id>', methods=['PUT'])
@login_required
def api_editar_venda(id):
    data = request.get_json()
    venda_original = Venda.query.get_or_404(id)

    is_fiado = data.get('fiado', venda_original.is_fiado)
    produtos = data.get('produtos', [])
    cliente = data.get('cliente', venda_original.cliente).strip().lower()
    data_venda = data.get('data', venda_original.data)
    data_iso = data.get('data_iso', venda_original.data_iso)

    if not produtos:
        return jsonify({'success': False, 'message': 'Nenhum produto informado'}), 400

    # Remove o fiado antigo vinculado a esta venda, se existir
    if venda_original.fiado_id:
        fiado_antigo = Fiado.query.get(venda_original.fiado_id)
        if fiado_antigo:
            db.session.delete(fiado_antigo)

    # Remove a venda original (sera recriada a partir da lista atual de produtos)
    db.session.delete(venda_original)
    db.session.flush()

    vendas_criadas = []

    for p in produtos:
        venda = Venda(
            produto_id=int(p.get('produto_id')),
            produto_nome=p.get('produto_nome'),
            cliente=cliente,
            valor=float(p.get('valor', 0)),
            quantidade=int(p.get('quantidade', 1)),
            total=float(p.get('total', 0)),
            data=data_venda,
            data_iso=data_iso,
            is_fiado=is_fiado,
            fiado_id=None
        )
        db.session.add(venda)
        db.session.flush()

        if is_fiado:
            fiado = Fiado(
                cliente=cliente,
                produto=p.get('produto_nome'),
                valor=float(p.get('valor', 0)),
                quantidade=int(p.get('quantidade', 1)),
                total=float(p.get('total', 0)),
                data=data_venda,
                data_iso=data_iso,
                pago=False
            )
            db.session.add(fiado)
            db.session.flush()
            venda.fiado_id = fiado.id

        vendas_criadas.append(venda.id)

    db.session.commit()
    return jsonify({'success': True, 'vendas': vendas_criadas})

@app.route('/api/vendas/<int:id>', methods=['DELETE'])
@login_required
def api_excluir_venda(id):
    venda = Venda.query.get_or_404(id)

    if venda.fiado_id:
        fiado = Fiado.query.get(venda.fiado_id)
        if fiado:
            db.session.delete(fiado)

    db.session.delete(venda)
    db.session.commit()
    return jsonify({'success': True})

@app.route('/api/vendas/dia/<data>')
@login_required
def api_vendas_dia(data):
    vendas = Venda.query.filter_by(data_iso=data).order_by(Venda.created_at.desc()).all()
    return jsonify({
        'vendas': [{
            'id': v.id,
            'produto_id': v.produto_id,
            'produto_nome': v.produto_nome,
            'cliente': v.cliente,
            'valor': v.valor,
            'quantidade': v.quantidade,
            'total': v.total,
            'data_iso': v.data_iso,
            'is_fiado': v.is_fiado
        } for v in vendas]
    })

@app.route('/produtos')
@login_required
def produtos():
    produtos = Produto.query.filter_by(ativo=True).order_by(Produto.nome).all()

    # Buscar quantidade total vendida por produto
    from sqlalchemy import func
    vendas_por_produto = db.session.query(
        Venda.produto_id,
        func.sum(Venda.quantidade).label('qtd_total')
    ).group_by(Venda.produto_id).all()

    qtd_dict = {v[0]: int(v[1] or 0) for v in vendas_por_produto}

    for p in produtos:
        p.qtd_vendida = qtd_dict.get(p.id, 0)

    return render_template('produtos.html', produtos=produtos)

@app.route('/api/produtos', methods=['POST'])
@login_required
def api_produtos():
    data = request.get_json()
    produto = Produto(
        nome=data.get('nome').strip(),
        preco=float(data.get('preco', 0)),
        categoria=data.get('categoria', '').strip()
    )
    db.session.add(produto)
    db.session.commit()
    return jsonify({'success': True, 'produto': {
        'id': produto.id,
        'nome': produto.nome,
        'preco': produto.preco,
        'categoria': produto.categoria
    }})

@app.route('/api/produtos/<int:id>', methods=['DELETE'])
@login_required
def delete_produto(id):
    produto = Produto.query.get_or_404(id)
    produto.ativo = False
    db.session.commit()
    return jsonify({'success': True})

@app.route('/api/produtos/<int:id>/reativar', methods=['POST'])
@login_required
def reativar_produto(id):
    produto = Produto.query.get_or_404(id)
    produto.ativo = True
    db.session.commit()
    return jsonify({'success': True})

@app.route('/relatorios')
@login_required
def relatorios():
    data_atual = get_data_atual_br()
    data_iso = get_data_atual_iso()
    mes_atual = agora_brasilia().strftime('%m')
    ano_atual = agora_brasilia().strftime('%Y')

    # Buscar anos distintos que tem vendas
    anos_rows = db.session.query(db.func.distinct(db.func.substr(Venda.data_iso, 1, 4))).all()
    anos_com_vendas = sorted([r[0] for r in anos_rows if r[0]], reverse=True)

    # Se nao tiver nenhum ano, adicionar o ano atual
    if not anos_com_vendas:
        anos_com_vendas = [ano_atual]

    # Buscar meses com vendas no ano selecionado (ano atual por padrao)
    meses_rows = db.session.query(
        db.func.distinct(db.func.substr(Venda.data_iso, 6, 2))
    ).filter(Venda.data_iso.like(f'{ano_atual}-%')).all()

    meses_com_vendas = []
    for r in sorted([r[0] for r in meses_rows if r[0]]):
        meses_com_vendas.append((r, NOMES_MESES.get(r, r)))

    # Se nao tiver meses, adicionar o mes atual
    if not meses_com_vendas:
        meses_com_vendas = [(mes_atual, NOMES_MESES.get(mes_atual, mes_atual))]

    return render_template('relatorios.html', data_atual=data_atual, data_iso=data_iso, 
                           mes_atual=mes_atual, anos_com_vendas=anos_com_vendas, ano_atual=ano_atual,
                           meses_com_vendas=meses_com_vendas)

@app.route('/api/relatorios/<data>')
@login_required
def api_relatorios(data):
    vendas = Venda.query.filter_by(data_iso=data).all()
    clientes_dict = {}
    for v in vendas:
        if v.cliente not in clientes_dict:
            clientes_dict[v.cliente] = {'total': 0, 'quantidade': 0}
        clientes_dict[v.cliente]['total'] += v.total
        clientes_dict[v.cliente]['quantidade'] += v.quantidade
    clientes_ordenados = sorted(clientes_dict.items(), key=lambda x: x[1]['total'], reverse=True)
    total_dia = sum(v.total for v in vendas)
    return jsonify({
        'clientes': [{'nome': c[0], **c[1]} for c in clientes_ordenados],
        'total_dia': total_dia,
        'quantidade_vendas': len(vendas)
    })

@app.route('/api/relatorios/ano/<ano>')
@login_required
def api_relatorios_ano(ano):
    vendas = Venda.query.filter(Venda.data_iso.like(f'{ano}-%')).all()
    clientes_dict = {}
    for v in vendas:
        if v.cliente not in clientes_dict:
            clientes_dict[v.cliente] = {'total': 0, 'quantidade': 0}
        clientes_dict[v.cliente]['total'] += v.total
        clientes_dict[v.cliente]['quantidade'] += v.quantidade
    clientes_ordenados = sorted(clientes_dict.items(), key=lambda x: x[1]['total'], reverse=True)
    total_ano = sum(v.total for v in vendas)
    return jsonify({
        'clientes': [{'nome': c[0], **c[1]} for c in clientes_ordenados],
        'total_ano': total_ano,
        'quantidade_vendas': len(vendas)
    })

# ==================== ROTAS FIADO ====================

@app.route('/resumo-anual')
@login_required
def resumo_anual():
    atual = agora_brasilia().year
    ano_texto = request.args.get('ano', str(atual))
    if len(ano_texto) != 4 or not ano_texto.isascii() or not ano_texto.isdigit():
        abort(400)
    ano = int(ano_texto)
    if ano < 1:
        abort(400)
    ano_col = db.func.substr(Venda.data_iso, 1, 4)
    anos = {int(a) for a, in db.session.query(ano_col).distinct()
            if a and len(a) == 4 and a.isdigit()}
    anos.update((atual, ano))
    vendas = Venda.query.filter(Venda.data_iso.between(ano_texto + '-01-01', ano_texto + '-12-31'))
    indicadores, secoes = calcular(vendas)
    if request.args.get('download') in ('xlsx', 'csv'):
        return Response(tabela_excel(ano, indicadores, secoes), mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
                        headers={'Content-Disposition': f'attachment; filename="resumo-{ano}.xlsx"'})
    return render_template('resumo_anual.html', ano=ano, anos=sorted(anos, reverse=True),
                           indicadores=indicadores, secoes=secoes)


@app.route('/fiado')
@login_required
def fiado():
    todos = Fiado.query.all()
    
    # Separa abertos e pagos
    abertos = [f for f in todos if not f.pago]
    pagos = [f for f in todos if f.pago]
    
    # Abertos: mantém ordem original (created_at desc)
    abertos.sort(key=lambda x: x.created_at or datetime.min, reverse=True)
    
    # Pagos: ordena por data_pagamento (dd/mm/yyyy -> datetime) decrescente
    def _dt_pagamento(f):
        if f.data_pagamento:
            try:
                return datetime.strptime(f.data_pagamento, '%d/%m/%Y')
            except ValueError:
                return datetime.min
        return datetime.min
    
    pagos.sort(key=_dt_pagamento, reverse=True)
    
    # Junta: abertos primeiro, pagos depois
    fiados = abertos + pagos
    
    return render_template('fiado.html', fiados=fiados)

@app.route('/api/fiado', methods=['POST'])
@login_required
def api_fiado():
    data = request.get_json()
    fiado = Fiado(
        cliente=data.get('cliente').strip().lower(),
        produto=data.get('produto').strip(),
        valor=float(data.get('valor', 0)),
        quantidade=int(data.get('quantidade', 1)),
        total=float(data.get('valor', 0)) * int(data.get('quantidade', 1)),
        data=data.get('data'),
        data_iso=data.get('data_iso')
    )
    db.session.add(fiado)
    db.session.commit()
    return jsonify({'success': True, 'fiado': {
        'id': fiado.id,
        'cliente': fiado.cliente,
        'total': fiado.total
    }})

@app.route('/api/fiado/<int:id>/pagar', methods=['POST'])
@login_required
def api_fiado_pagar(id):
    fiado = Fiado.query.get_or_404(id)
    fiado.pago = True
    fiado.data_pagamento = get_data_atual_br()
    db.session.commit()
    return jsonify({'success': True})

@app.route('/api/fiado/<int:id>/desfazer-pagamento', methods=['POST'])
@login_required
def desfazer_pagamento(id):
    fiado = Fiado.query.get_or_404(id)
    fiado.pago = False
    fiado.data_pagamento = None
    db.session.commit()
    return redirect(url_for('fiado'), code=303)

@app.route('/api/fiado/<int:id>/pagar-parcial', methods=['POST'])
@login_required
def api_fiado_pagar_parcial(id):
    try:
        data = request.get_json()
        if data is None:
            return jsonify({'success': False, 'message': 'Dados nao recebidos'}), 400
        valor_pago = data.get('valor_pago')
        if valor_pago is None:
            return jsonify({'success': False, 'message': 'valor_pago nao informado'}), 400
        try:
            valor_pago = float(valor_pago)
        except (ValueError, TypeError):
            return jsonify({'success': False, 'message': f'valor_pago invalido: {valor_pago}'}), 400
        if valor_pago <= 0:
            return jsonify({'success': False, 'message': 'Valor deve ser maior que zero'}), 400
        fiado = Fiado.query.get_or_404(id)
        if valor_pago >= fiado.total:
            fiado.pago = True
            fiado.data_pagamento = get_data_atual_br()
        else:
            novo_total = fiado.total - valor_pago
            fiado.total = round(novo_total, 2)
            fiado.valor = round(fiado.total / fiado.quantidade, 2) if fiado.quantidade > 0 else fiado.total
        db.session.commit()
        return jsonify({'success': True, 'novo_total': fiado.total, 'pago': fiado.pago})
    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({'success': False, 'message': f'Erro interno: {str(e)}'}), 500

@app.route('/api/fiado/cliente/<cliente>/pagar', methods=['POST'])
@login_required
def api_fiado_pagar_cliente(cliente):
    fiados = Fiado.query.filter_by(cliente=cliente.lower(), pago=False).all()
    for fiado in fiados:
        fiado.pago = True
        fiado.data_pagamento = get_data_atual_br()
    db.session.commit()
    return jsonify({'success': True, 'quantidade': len(fiados)})

@app.route('/api/fiado/<int:id>', methods=['DELETE'])
@login_required
def delete_fiado(id):
    fiado = Fiado.query.get_or_404(id)
    db.session.delete(fiado)
    db.session.commit()
    return jsonify({'success': True})

@app.route('/api/busca')
@login_required
def api_busca():
    termo = request.args.get('q', '').lower()
    tipo = request.args.get('tipo', 'todos')
    resultados = {'produtos': [], 'clientes': []}
    if tipo in ['todos', 'produtos']:
        produtos = Produto.query.filter(
            Produto.nome.ilike(f'%{termo}%'),
            Produto.ativo == True
        ).all()
        resultados['produtos'] = [{'id': p.id, 'nome': p.nome, 'preco': p.preco} for p in produtos]
    if tipo in ['todos', 'clientes']:
        clientes = db.session.query(Venda.cliente).filter(
            Venda.cliente.ilike(f'%{termo}%')
        ).distinct().all()
        resultados['clientes'] = [c[0] for c in clientes]
    return jsonify(resultados)

NOMES_MESES = {
    '01': 'Janeiro', '02': 'Fevereiro', '03': 'Março', '04': 'Abril',
    '05': 'Maio', '06': 'Junho', '07': 'Julho', '08': 'Agosto',
    '09': 'Setembro', '10': 'Outubro', '11': 'Novembro', '12': 'Dezembro'
}

@app.route('/api/relatorios/meses-disponiveis/<ano>')
@login_required
def api_meses_disponiveis(ano):
    meses_rows = db.session.query(
        db.func.distinct(db.func.substr(Venda.data_iso, 6, 2))
    ).filter(Venda.data_iso.like(f'{ano}-%')).all()

    meses = []
    for r in sorted([r[0] for r in meses_rows if r[0]]):
        meses.append({'numero': r, 'nome': NOMES_MESES.get(r, r)})

    return jsonify({'meses': meses})

@app.route('/api/relatorios/mes/<ano>/<mes>')
@login_required
def api_relatorios_mes(ano, mes):
    vendas = Venda.query.filter(Venda.data_iso.like(f'{ano}-{mes}-%')).all()
    clientes_dict = {}
    for v in vendas:
        if v.cliente not in clientes_dict:
            clientes_dict[v.cliente] = {'total': 0, 'quantidade': 0}
        clientes_dict[v.cliente]['total'] += v.total
        clientes_dict[v.cliente]['quantidade'] += v.quantidade
    clientes_ordenados = sorted(clientes_dict.items(), key=lambda x: x[1]['total'], reverse=True)
    total_mes = sum(v.total for v in vendas)
    return jsonify({
        'clientes': [{'nome': c[0], **c[1]} for c in clientes_ordenados],
        'total_mes': total_mes,
        'quantidade_vendas': len(vendas)
    })

@app.route('/api/relatorios/periodo/<inicio>/<fim>')
@login_required
def api_relatorios_periodo(inicio, fim):
    vendas = Venda.query.filter(Venda.data_iso >= inicio, Venda.data_iso <= fim).all()
    clientes_dict = {}
    for v in vendas:
        if v.cliente not in clientes_dict:
            clientes_dict[v.cliente] = {'total': 0, 'quantidade': 0}
        clientes_dict[v.cliente]['total'] += v.total
        clientes_dict[v.cliente]['quantidade'] += v.quantidade
    clientes_ordenados = sorted(clientes_dict.items(), key=lambda x: x[1]['total'], reverse=True)
    total_periodo = sum(v.total for v in vendas)
    return jsonify({
        'clientes': [{'nome': c[0], **c[1]} for c in clientes_ordenados],
        'total_periodo': total_periodo,
        'quantidade_vendas': len(vendas)
    })

if __name__ == '__main__':
    app.run(debug=True, host='0.0.0.0', port=5000)