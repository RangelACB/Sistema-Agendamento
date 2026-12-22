from flask import Flask, render_template, request, redirect, url_for, session, send_file, jsonify, abort, g
import psycopg2
from functools import wraps
import os
from dotenv import load_dotenv
from flask_wtf.csrf import CSRFProtect
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
import logging
import calendar
from pathlib import Path
from datetime import datetime, date, timedelta
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas
import io
from textwrap import wrap

load_dotenv()

app = Flask(__name__)

csrf = CSRFProtect(app)
limiter = Limiter(
    key_func=get_remote_address,
    app=app,
    default_limits=[],
    storage_uri=os.getenv('RATE_LIMIT_STORAGE_URI', 'memory://'),
)

app.secret_key = os.getenv('SECRET_KEY')
if not app.secret_key:
    app.secret_key = os.urandom(32)
    app.logger.warning(
        'SECRET_KEY nao configurada; configure-a no ambiente antes de publicar.'
    )

app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE='Lax',
    SESSION_COOKIE_SECURE=os.getenv('SESSION_COOKIE_SECURE', 'false').lower() == 'true',
    PERMANENT_SESSION_LIFETIME=int(os.getenv('SESSION_LIFETIME_MINUTES', '480')) * 60,
)

app.config['WTF_CSRF_TIME_LIMIT'] = int(os.getenv('CSRF_TOKEN_LIFETIME_SECONDS', '3600'))

TABELAS_PERMITIDAS = {'cni', 'te'}
LIMITE_POR_DOCUMENTO = int(os.getenv('LIMITE_POR_DOCUMENTO', '10'))


def login_required(view):
    @wraps(view)
    def wrapper(*args, **kwargs):
        if 'usuario' not in session:
            return redirect(url_for('login'))
        return view(*args, **kwargs)
    return wrapper


def admin_required(view):
    @wraps(view)
    def wrapper(*args, **kwargs):
        if 'usuario' not in session:
            return redirect(url_for('login'))

        administradores = {
            usuario.strip().lower()
            for usuario in os.getenv('ADMIN_USERS', 'rangel').split(',')
            if usuario.strip()
        }
        if session['usuario'].lower() not in administradores:
            abort(403)
        return view(*args, **kwargs)
    return wrapper


def validar_tabela(tabela):
    if tabela not in TABELAS_PERMITIDAS:
        raise ValueError('Tabela invalida.')
    return tabela


FERIADOS_FIXOS_BRASIL = {
    (1, 1): "Confraternização Universal",
    (4, 21): "Tiradentes",
    (5, 1): "Dia do Trabalhador",
    (9, 7): "Independência do Brasil",
    (10, 12): "Nossa Senhora Aparecida",
    (11, 2): "Finados",
    (11, 15): "Proclamação da República",
    (12, 25): "Natal",
    (7, 2): "Independência da Bahia",
}


def periodo_bloqueado(data_agendamento):
    mes_dia = (data_agendamento.month, data_agendamento.day)
    if (6, 20) <= mes_dia <= (7, 7):
        return "recesso de fim de junho/início de julho"
    if mes_dia >= (12, 20) or mes_dia <= (1, 7):
        return "recesso de fim de dezembro/início de janeiro"
    return None


def feriado_da_data(data_agendamento):
    if data_agendamento.weekday() >= 5:
        return "fim de semana"

    nome_fixo = FERIADOS_FIXOS_BRASIL.get((data_agendamento.month, data_agendamento.day))
    if nome_fixo:
        return nome_fixo

    periodo = periodo_bloqueado(data_agendamento)
    if periodo:
        return periodo

    conn = conectar_postgres()
    cursor = conn.cursor()
    cursor.execute("""
        SELECT nome
        FROM feriados
        WHERE data_feriado = %s
        LIMIT 1
    """, (data_agendamento,))
    registro = cursor.fetchone()
    cursor.close()
    conn.close()
    return registro[0] if registro else None


def validar_data_agendamento(data_agendamento):
    if data_agendamento < date.today():
        return "Não é permitido agendar em data passada."

    feriado = feriado_da_data(data_agendamento)
    if feriado:
        return f"Não é permitido agendar em {feriado}. Escolha um dia útil."

    return None


@app.route('/datas-indisponiveis')
def datas_indisponiveis():
    inicio = date.today()
    fim = inicio + timedelta(days=365)
    datas = []
    data_atual = inicio

    conn = conectar_postgres()
    cursor = conn.cursor()
    cursor.execute("""
        SELECT data_feriado, nome
        FROM feriados
        WHERE data_feriado BETWEEN %s AND %s
    """, (inicio, fim))
    feriados_customizados = {
        data_feriado: nome
        for data_feriado, nome in cursor.fetchall()
    }
    cursor.close()
    conn.close()

    while data_atual <= fim:
        feriado = None
        periodo = periodo_bloqueado(data_atual)
        if periodo:
            feriado = periodo
        elif data_atual.weekday() >= 5:
            feriado = "fim de semana"
        else:
            feriado = FERIADOS_FIXOS_BRASIL.get(
                (data_atual.month, data_atual.day)
            ) or feriados_customizados.get(data_atual)

        if feriado:
            datas.append({
                "data": data_atual.isoformat(),
                "motivo": feriado,
            })
        data_atual += timedelta(days=1)

    return jsonify(datas=datas)


def gerar_relatorio_mensal_pdf(ano, mes, registros):
    pasta = Path(os.getenv('REPORT_OUTPUT_DIR', 'agenda/relatorios'))
    pasta.mkdir(parents=True, exist_ok=True)
    caminho = pasta / f"fechamento-{ano:04d}-{mes:02d}.pdf"

    pdf = canvas.Canvas(str(caminho), pagesize=A4)
    largura, altura = A4
    y = altura - 50

    pdf.setTitle(f"Fechamento mensal {mes:02d}/{ano:04d}")
    pdf.setFont("Helvetica-Bold", 16)
    pdf.drawCentredString(largura / 2, y, f"Relatório Mensal de Agendamentos")
    y -= 25
    pdf.setFont("Helvetica-Bold", 12)
    pdf.drawCentredString(largura / 2, y, f"Período: {mes:02d}/{ano:04d}")
    y -= 35

    pdf.setFont("Helvetica", 10)
    pdf.drawString(40, y, f"Total CNI: {sum(1 for r in registros if r['tabela'] == 'cni')}")
    pdf.drawRightString(largura - 40, y, f"Total TE: {sum(1 for r in registros if r['tabela'] == 'te')}")
    y -= 20
    pdf.drawString(40, y, f"Total geral: {len(registros)} agendamento(s)")
    y -= 30

    for tabela in ('cni', 'te'):
        itens = [r for r in registros if r['tabela'] == tabela]
        if not itens:
            continue

        if y < 100:
            pdf.showPage()
            y = altura - 50

        pdf.setFont("Helvetica-Bold", 12)
        pdf.drawString(40, y, f"Documento: {tabela.upper()} ({len(itens)} registros)")
        y -= 24

        datas = sorted(set(str(r['data']) for r in itens), key=lambda valor: (
            datetime.strptime(valor, '%d/%m/%Y') if '/' in valor
            else datetime.max
        ))

        for data_registro in datas:
            itens_do_dia = [r for r in itens if str(r['data']) == data_registro]
            if y < 100:
                pdf.showPage()
                y = altura - 50

            pdf.setFont("Helvetica-Bold", 11)
            pdf.setFillColorRGB(0.72, 0.42, 0.12)
            pdf.drawString(40, y, f"Dia {data_registro} - {len(itens_do_dia)} agendamento(s)")
            pdf.setFillColorRGB(0, 0, 0)
            y -= 16

            pdf.setFont("Helvetica-Bold", 9)
            pdf.drawString(40, y, "Nome")
            pdf.drawString(250, y, "CPF")
            pdf.drawString(360, y, "Data")
            pdf.drawString(455, y, "Localidade")
            y -= 12
            pdf.line(40, y, largura - 40, y)
            y -= 14

            pdf.setFont("Helvetica", 8)
            for registro in itens_do_dia:
                if y < 60:
                    pdf.showPage()
                    y = altura - 50

                nome = str(registro['nome'])[:38]
                cpf = str(registro['cpf'] or '')
                pdf.drawString(40, y, nome)
                pdf.drawString(250, y, cpf)
                pdf.drawString(360, y, registro['data'])
                pdf.drawString(455, y, str(registro['localidade'])[:18])
                y -= 14

            y -= 18

        y -= 10

    pdf.save()
    if not caminho.is_file() or caminho.stat().st_size == 0:
        raise RuntimeError("O relatório mensal não foi criado corretamente.")
    return str(caminho.resolve())


def fechar_mes(ano, mes):
    if mes < 1 or mes > 12:
        raise ValueError("Mês inválido.")

    ultimo_dia = calendar.monthrange(ano, mes)[1]
    inicio = date(ano, mes, 1)
    fim = date(ano, mes, ultimo_dia)

    conn = conectar_postgres()
    cursor = conn.cursor()
    cursor.execute("""
        SELECT id, caminho_pdf
        FROM fechamentos_mensais
        WHERE ano = %s AND mes = %s
    """, (ano, mes))
    existente = cursor.fetchone()

    if existente:
        caminho_existente = existente[1]
        if caminho_existente and Path(caminho_existente).is_file():
            cursor.close()
            conn.close()
            return {
                'ano': ano,
                'mes': mes,
                'total': 0,
                'caminho': caminho_existente,
                'fechamento_id': existente[0],
                'ja_existia': True,
            }

    registros = []
    for tabela in ('cni', 'te'):
        cursor.execute(f"""
            SELECT id, documento, nome, cpf, numero, dataagendamento, localidade
            FROM {tabela}
            WHERE dataagendamento >= %s AND dataagendamento <= %s
            ORDER BY dataagendamento, id
        """, (inicio, fim))
        for linha in cursor.fetchall():
            registros.append({
                'tabela': tabela,
                'id': linha[0],
                'documento': linha[1],
                'nome': linha[2],
                'cpf': linha[3],
                'numero': linha[4],
                'data': linha[5].strftime('%d/%m/%Y') if isinstance(linha[5], (date, datetime)) else str(linha[5]),
                'localidade': linha[6],
            })

    caminho_pdf = gerar_relatorio_mensal_pdf(ano, mes, registros)

    cursor.execute("""
        INSERT INTO fechamentos_mensais
            (ano, mes, total_agendamentos, total_cni, total_te, caminho_pdf, status)
        VALUES (%s, %s, %s, %s, %s, %s, 'gerado')
        ON CONFLICT (ano, mes) DO UPDATE
        SET total_agendamentos = EXCLUDED.total_agendamentos,
            total_cni = EXCLUDED.total_cni,
            total_te = EXCLUDED.total_te,
            caminho_pdf = EXCLUDED.caminho_pdf,
            status = 'gerado',
            atualizado_em = CURRENT_TIMESTAMP
        RETURNING id
    """, (
        ano,
        mes,
        len(registros),
        sum(1 for r in registros if r['tabela'] == 'cni'),
        sum(1 for r in registros if r['tabela'] == 'te'),
        caminho_pdf,
    ))
    fechamento_id = cursor.fetchone()[0]

    for tabela in ('cni', 'te'):
        cursor.execute(f"""
            DELETE FROM {tabela}
            WHERE dataagendamento >= %s AND dataagendamento <= %s
        """, (inicio, fim))

    conn.commit()
    cursor.close()
    conn.close()

    return {
        'ano': ano,
        'mes': mes,
        'total': len(registros),
        'caminho': caminho_pdf,
        'fechamento_id': fechamento_id,
        'ja_existia': False,
    }


@app.after_request
def adicionar_cabecalhos_seguranca(response):
    response.headers.setdefault('X-Content-Type-Options', 'nosniff')
    response.headers.setdefault('X-Frame-Options', 'DENY')
    response.headers.setdefault('Referrer-Policy', 'strict-origin-when-cross-origin')
    response.headers.setdefault(
        'Permissions-Policy',
        'camera=(), microphone=(), geolocation=()',
    )
    response.headers.setdefault(
        'Content-Security-Policy',
        "default-src 'self'; img-src 'self' data: https://www.morpara.ba.gov.br; "
        "style-src 'self' 'unsafe-inline'; script-src 'self'",
    )
    return response


@app.errorhandler(403)
def acesso_negado(error):
    return render_template('erro.html', codigo=403, mensagem='Acesso negado.'), 403


@app.errorhandler(404)
def nao_encontrado(error):
    return render_template('erro.html', codigo=404, mensagem='Página não encontrada.'), 404


@app.errorhandler(500)
def erro_interno(error):
    app.logger.exception('Erro interno não tratado')
    return render_template('erro.html', codigo=500, mensagem='Erro interno do servidor.'), 500


@app.route('/health')
def health():
    try:
        with conectar_postgres() as conn:
            with conn.cursor() as cursor:
                cursor.execute('SELECT 1')
                cursor.fetchone()
        return jsonify(status='ok'), 200
    except Exception:
        app.logger.exception('Falha de saúde do banco')
        return jsonify(status='error'), 503


@app.route('/fechamento-mensal', methods=['GET', 'POST'])
@admin_required
@limiter.limit(os.getenv('CLOSING_RATE_LIMIT', '5 per hour'))
def fechamento_mensal():
    resultado = None
    erro = None

    if request.method == 'POST':
        try:
            ano = int(request.form.get('ano', ''))
            mes = int(request.form.get('mes', ''))
            resultado = fechar_mes(ano, mes)
        except (TypeError, ValueError) as exc:
            erro = str(exc)
        except Exception as exc:
            app.logger.exception("Falha ao fechar o mês")
            erro = "Não foi possível gerar o fechamento mensal."

    conn = conectar_postgres()
    cursor = conn.cursor()
    cursor.execute("""
        SELECT id, ano, mes, total_agendamentos, total_cni, total_te,
               caminho_pdf, status, criado_em
        FROM fechamentos_mensais
        ORDER BY ano DESC, mes DESC
    """)
    fechamentos = cursor.fetchall()
    cursor.close()
    conn.close()

    hoje = date.today()
    return render_template(
        'fechamento_mensal.html',
        usuario=session['usuario'],
        resultado=resultado,
        erro=erro,
        fechamentos=fechamentos,
        ano_atual=hoje.year,
        mes_atual=hoje.month,
    )

#Função de conexão com banco
def conectar_postgres():
    return psycopg2.connect(
        host=os.getenv('DB_HOST', 'localhost'),
        port=os.getenv('DB_PORT', '5432'),
        database=os.getenv('DB_NAME', 'agenda'),
        user=os.getenv('DB_USER', 'postgres'),
        password=os.getenv('DB_PASSWORD', ''),
    )

# Função para registrar as ações de cada usuário
def registrar_auditoria(usuario, tabela, acao, registro_id):
    try:
        conn = conectar_postgres()
        cursor = conn.cursor()
        sql = """
            INSERT INTO auditoria (usuario, tabela, acao, registro_id)
            VALUES (%s, %s, %s, %s)
        """
        cursor.execute(sql, (usuario, tabela, acao, registro_id))
        conn.commit()
        cursor.close()
        conn.close()
    except Exception as e:
        print(f"⚠️ Erro ao registrar auditoria: {e}")


# LOGIN E AUTENTICAÇÃO
@app.route('/login', methods=['GET', 'POST'])
@limiter.limit(os.getenv('LOGIN_RATE_LIMIT', '5 per minute'))
def login():
    if request.method == 'POST':
        usuario = request.form.get('usuario', '').strip()
        senha = request.form.get('senha', '')

        if not usuario or not senha:
            return render_template('login.html', mensagem7='Informe usuario e senha.')


        conn = conectar_postgres()
        cur = conn.cursor()

        # Compara usuário e senha (criptografada ou texto)
        query = """
            SELECT * FROM usuarios
            WHERE usuario = %s
              AND ativo = TRUE
              AND senha = crypt(%s, senha);
        """
        cur.execute(query, (usuario, senha))
        user = cur.fetchone()

        cur.close() 
        conn.close()      

        if user:
            session['usuario'] = usuario
            session.permanent = True
            return redirect(url_for('index'))
        else:
            return render_template('login.html', mensagem7=f'Usuário ou senha incorretos')

    return render_template('login.html')


@app.route('/')
def inicio():
    return redirect(url_for('agendar'))


@app.route('/logout')
def logout():
    session.pop('usuario', None)
    session.clear()
    return redirect(url_for('login'))

# -----------------------------
# PÁGINA PRINCIPAL (só se logado)
# -----------------------------
@app.route('/index')
@login_required
def index():
    administradores = {
        usuario.strip().lower()
        for usuario in os.getenv('ADMIN_USERS', 'rangel').split(',')
        if usuario.strip()
    }
    return render_template(
        'index.html',
        usuario=session['usuario'],
        is_admin=session['usuario'].lower() in administradores,
    )



#validar cpf
def validar_cpf(cpf: str) -> bool:
    cpf = ''.join(filter(str.isdigit, cpf))  # remove pontos e traço
    if len(cpf) != 11:
        return False
    if cpf == cpf[0] * 11:  # rejeita CPFs com todos dígitos iguais
        return False

    # cálculo do primeiro dígito verificador
    soma = sum(int(cpf[i]) * (10 - i) for i in range(9))
    digito1 = (soma * 10 % 11) % 10
    if digito1 != int(cpf[9]):
        return False

    # cálculo do segundo dígito verificador
    soma = sum(int(cpf[i]) * (11 - i) for i in range(10))
    digito2 = (soma * 10 % 11) % 10
    if digito2 != int(cpf[10]):
        return False

    return True

@app.route('/formulario')
@login_required
def formulario():
    return render_template('formulario.html', usuario=session['usuario'])  


@app.route('/agendar')
def agendar():
    return render_template(
        'formulario.html',
        usuario=None,
        area_publica=True,
    )


def buscar_agendamentos_por_cpf(cpf):
    registros = []
    conn = conectar_postgres()
    cursor = conn.cursor()

    for tabela in TABELAS_PERMITIDAS:
        cursor.execute(f"""
            SELECT id, nome, numero, dataagendamento, cpf, localidade
            FROM {tabela}
            WHERE regexp_replace(COALESCE(cpf, ''), '[^0-9]', '', 'g') = %s
            ORDER BY dataagendamento ASC, id ASC
        """, (cpf,))

        for registro in cursor.fetchall():
            registro_id, nome, numero, dataagendamento, cpf_registro, localidade = registro
            data_formatada = (
                dataagendamento.strftime('%d/%m/%Y')
                if isinstance(dataagendamento, (date, datetime))
                else str(dataagendamento)
            )
            registros.append({
                'tabela': tabela,
                'id': registro_id,
                'nome': nome,
                'numero': numero,
                'data': data_formatada,
                'data_iso': (
                    dataagendamento.isoformat()
                    if isinstance(dataagendamento, (date, datetime))
                    else str(dataagendamento)
                ),
                'cpf': cpf_registro,
                'localidade': localidade,
            })

    cursor.close()
    conn.close()
    return registros


def cpf_esta_autorizado(tabela, registro_id):
    cpf_publico = session.get('cpf_publico')
    if not cpf_publico:
        return False

    try:
        tabela = validar_tabela(tabela)
    except ValueError:
        return False

    conn = conectar_postgres()
    cursor = conn.cursor()
    cursor.execute(f"""
        SELECT 1
        FROM {tabela}
        WHERE id = %s
          AND regexp_replace(COALESCE(cpf, ''), '[^0-9]', '', 'g') = %s
    """, (registro_id, cpf_publico))
    autorizado = cursor.fetchone() is not None
    cursor.close()
    conn.close()
    return autorizado


@app.route('/meus-agendamentos', methods=['GET', 'POST'])
@limiter.limit(os.getenv('PUBLIC_SEARCH_RATE_LIMIT', '10 per minute'))
def meus_agendamentos():
    cpf = session.get('cpf_publico')
    mensagem = request.args.get('mensagem')
    erro = None
    registros = []

    if request.method == 'POST':
        cpf_informado = ''.join(filter(str.isdigit, request.form.get('cpf', '')))
        if not validar_cpf(cpf_informado):
            erro = 'Informe um CPF válido.'
        else:
            cpf = cpf_informado
            session['cpf_publico'] = cpf
            session.permanent = True

    if cpf:
        registros = buscar_agendamentos_por_cpf(cpf)

    return render_template(
        'meus_agendamentos.html',
        usuario=None,
        registros=registros,
        cpf=cpf,
        mensagem=mensagem,
        erro=erro,
    )


@app.route('/meus-agendamentos/editar/<tabela>/<int:id>', methods=['GET', 'POST'])
@limiter.limit(os.getenv('PUBLIC_ACTION_RATE_LIMIT', '10 per minute'))
def alterar_meu_agendamento(tabela, id):
    if not cpf_esta_autorizado(tabela, id):
        abort(403)

    conn = conectar_postgres()
    cursor = conn.cursor()

    if request.method == 'POST':
        data_str = request.form.get('dataagendamento', '').strip()
        try:
            nova_data = datetime.strptime(data_str, '%Y-%m-%d').date()
        except ValueError:
            cursor.close()
            conn.close()
            return "Data inválida.", 400

        if nova_data < date.today():
            cursor.close()
            conn.close()
            return "Não é permitido agendar em data passada.", 400

        erro_data = validar_data_agendamento(nova_data)
        if erro_data:
            cursor.close()
            conn.close()
            return redirect(url_for('meus_agendamentos', mensagem=erro_data))

        cursor.execute(
            "SELECT pg_advisory_xact_lock(hashtext(%s))",
            (f"{tabela}:{nova_data.isoformat()}",),
        )
        cursor.execute(f"""
            SELECT COUNT(*)
            FROM {tabela}
            WHERE dataagendamento = %s
              AND id != %s
        """, (nova_data, id))

        if cursor.fetchone()[0] >= LIMITE_POR_DOCUMENTO:
            cursor.close()
            conn.close()
            return redirect(url_for(
                'meus_agendamentos',
                mensagem='Essa data já atingiu o limite de agendamentos.',
            ))

        cursor.execute(f"""
            UPDATE {tabela}
            SET dataagendamento = %s
            WHERE id = %s
        """, (nova_data, id))
        conn.commit()
        cursor.close()
        conn.close()
        registrar_auditoria('PUBLICO', tabela, 'alterou_data', id)
        return redirect(url_for(
            'meus_agendamentos',
            mensagem='Data do agendamento alterada com sucesso.',
        ))

    cursor.execute(f"""
        SELECT id, nome, numero, dataagendamento
        FROM {tabela}
        WHERE id = %s
    """, (id,))
    registro = cursor.fetchone()
    cursor.close()
    conn.close()

    if not registro:
        abort(404)

    return render_template(
        'alterar_agendamento_publico.html',
        usuario=None,
        tabela=tabela,
        registro=registro,
    )


@app.route('/meus-agendamentos/excluir/<tabela>/<int:id>', methods=['POST'])
@limiter.limit(os.getenv('PUBLIC_ACTION_RATE_LIMIT', '10 per minute'))
def excluir_meu_agendamento(tabela, id):
    if not cpf_esta_autorizado(tabela, id):
        abort(403)

    conn = conectar_postgres()
    cursor = conn.cursor()
    cursor.execute(f"DELETE FROM {tabela} WHERE id = %s", (id,))
    conn.commit()
    cursor.close()
    conn.close()
    registrar_auditoria('PUBLICO', tabela, 'excluiu_publicamente', id)

    return redirect(url_for(
        'meus_agendamentos',
        mensagem='Agendamento excluído com sucesso.',
    ))


@app.route('/enviar', methods=['POST']) 
def receber_dados():
    documento = request.form.get('documento', '').strip().lower()
    nome = request.form.get('nome', '').strip()
    cpf = request.form.get('cpf', '').strip()
    numero = request.form.get('numero', '').strip()
    dataagendamento = request.form.get('dataagendamento', '').strip()
    localidade = request.form.get('localidade', '').strip().lower()

    if documento not in ('cni', 'te'):
        return "Documento invalido.", 400

    if not nome:
        return "Nome invalido.", 400

    if localidade not in ('sede', 'interior', 'outros'):
        return "Localidade invalida.", 400

    # valida CPF
    if len(cpf) > 14:
        return render_template('formulario.html', mensagem10="❌ Tamanho de CPF inválido!")

    if not validar_cpf(cpf):
        return render_template('formulario.html', mensagem3="❌ CPF inválido!")

    try:
        dataagendamento = datetime.strptime(dataagendamento, '%Y-%m-%d').date()
    except ValueError:
        return "Data inválida.", 400
    if dataagendamento < date.today():
        return "Não é permitido agendar em datas passadas.", 400

    erro_data = validar_data_agendamento(dataagendamento)
    if erro_data:
        return render_template('formulario.html', mensagem11=f"⛔ {erro_data}")

    cpf = ''.join(filter(str.isdigit, cpf))
   
    conn = conectar_postgres()
    cursor = conn.cursor()

    tabela = validar_tabela(documento)

    cursor.execute(
        "SELECT pg_advisory_xact_lock(hashtext(%s))",
        (f"{tabela}:{dataagendamento.isoformat()}",),
    )

    # Limite por documento e data
    cursor.execute(f"""
        SELECT COUNT(*) 
        FROM {tabela} 
        WHERE dataagendamento = %s
    """, (dataagendamento,))
    total = cursor.fetchone()[0]

    if total >= LIMITE_POR_DOCUMENTO:
        cursor.close()
        conn.close()
        return render_template('formulario.html', mensagem11="⛔ Essa data já atingiu o limite de agendamentos.")

    # 🔍 Verifica se CPF já existe
    cursor.execute(f"SELECT cpf FROM {tabela} WHERE cpf = %s", (cpf,))
    cpf_existente = cursor.fetchone()

    if cpf_existente:
        cursor.close()
        conn.close()
        return render_template(
            'formulario.html',
            mensagem4=f"⚠️ CPF já cadastrado em {tabela.upper()}"
        )

    # ✅ Se passou em tudo, insere
    sql = f"""
    INSERT INTO {tabela} (documento, nome, cpf, numero, dataagendamento, localidade) 
    VALUES (%s, %s, %s, %s, %s, %s)
    RETURNING id
    """
    cursor.execute(sql, (documento, nome, cpf, numero, dataagendamento, localidade))
    registro_id = cursor.fetchone()[0]
    conn.commit()

    usuario_operacao = session.get('usuario', 'PUBLICO')
    registrar_auditoria(usuario_operacao, tabela, 'inseriu', registro_id)

    cursor.close()
    conn.close()

    return render_template('formulario.html', mensagem="Agendamento realizado com sucesso! ✅")



@app.route('/consultar', methods=['GET', 'POST'])
@login_required
def consultar_dados():
    mensagem5 = request.args.get("mensagem5")
    mensagem6 = request.args.get("mensagem6")
    registros = []

    # Recuperar filtros anteriores da sessão
    tabela = session.get('tabela')
    data_filtro = session.get('data_filtro')
    nome_filtro = session.get('nome_filtro')
    if tabela:
        try:
            tabela = validar_tabela(tabela)
        except ValueError:
            tabela = None
            session.pop('tabela', None)

    # Se o usuário enviar novo formulário, atualiza os filtros
    if request.method == 'POST':
        tabela = request.form.get('tabela')
        data_filtro = request.form.get('dataagendamento')
        nome_filtro = request.form.get('nome')
        try:
            tabela = validar_tabela(tabela) if tabela else None
        except ValueError:
            return "Tabela invalida.", 400

        # Salvar filtros na sessão
        session['tabela'] = tabela
        session['data_filtro'] = data_filtro
        session['nome_filtro'] = nome_filtro

    # Só executa a consulta se uma tabela foi escolhida
    if tabela:
        conn = conectar_postgres()
        cursor = conn.cursor()

        if data_filtro:
            cursor.execute(f"""
                SELECT id, documento, nome, numero, dataagendamento, cpf,localidade 
                FROM {tabela}
                WHERE dataagendamento = %s
                ORDER BY id ASC
            """, (data_filtro,))
        elif nome_filtro:
            cursor.execute(f"""
                SELECT id, documento, nome, numero, dataagendamento, cpf,localidade 
                FROM {tabela}
                WHERE nome ILIKE %s
                ORDER BY id ASC
            """, (f"%{nome_filtro}%",))
        else:
            cursor.execute(f"""
                SELECT id, documento, nome, numero, dataagendamento, cpf,localidade
                FROM {tabela}
                ORDER BY id ASC
            """)

        registros = cursor.fetchall()
        cursor.close()
        conn.close()

        # Formatar data para dd/mm/aaaa
        registros_formatados = []
        for r in registros:
            id, documento, nome, numero, dataagendamento, cpf ,localidade= r
            if isinstance(dataagendamento, (date, datetime)):
                data_fmt = dataagendamento.strftime('%d/%m/%Y')
            else:
                data_fmt = dataagendamento
            registros_formatados.append((id, documento, nome, numero, data_fmt, cpf,localidade))

        registros = registros_formatados
        mensagem5 = request.args.get("mensagem5")
        mensagem6 = request.args.get("mensagem6")

    return render_template(
        'consultar.html', 
        usuario=session['usuario'],
        registros=registros,
        tabela=tabela,
        data_filtro=data_filtro,
        nome_filtro=nome_filtro,
        mensagem5=mensagem5,
        mensagem6=mensagem6
    )
@app.route('/gerar_pdf', methods=['POST'])
@login_required
def gerar_pdf():
    tabela = request.form.get('tabela')
    data_filtro = request.form.get('dataagendamento')

    if not tabela:
        return "Erro: tabela não informada!", 400
    try:
        tabela = validar_tabela(tabela)
    except ValueError:
        return "Tabela invalida.", 400

    conn = conectar_postgres()
    cursor = conn.cursor()

    # Consulta os registros
    if data_filtro:
        cursor.execute(f"""
            SELECT documento, nome, numero, dataagendamento, localidade
            FROM {tabela}
            WHERE dataagendamento = %s
            ORDER BY localidade, nome ASC
        """, (data_filtro,))
    else:
        cursor.execute(f"""
            SELECT documento, nome, numero, dataagendamento, localidade
            FROM {tabela}
            ORDER BY localidade, nome ASC
        """)

    registros = cursor.fetchall()
    cursor.close()
    conn.close()

    # Agrupa por localidade
    grupos = {"INTERIOR": [], "SEDE": [], "OUTRO MUNICÍPIO": []}
    for r in registros:
        documento, nome, numero, dataagendamento, localidade = r
        localidade = str(localidade).upper() if localidade else "OUTRO MUNICÍPIO"
        if "INTERIOR" in localidade:
            grupos["INTERIOR"].append(r)
        elif "SEDE" in localidade:
            grupos["SEDE"].append(r)
        else:
            grupos["OUTRO MUNICÍPIO"].append(r)

    # Cria PDF em memória
    buffer = io.BytesIO()
    p = canvas.Canvas(buffer, pagesize=A4)

    # Margens menores
    margem_esquerda = 30
    margem_direita = 540
    y = 810

    # Cabeçalho principal
    p.setFont("Helvetica-Bold", 14)
    p.drawCentredString(300, y, "Relatório de Agendamentos")

    y -= 18
    p.setFont("Helvetica", 8)
    p.drawString(margem_esquerda, y, f"Tabela: {tabela.upper()}")

    if data_filtro:
        try:
            # Se vier como string no formato padrão do HTML (aaaa-mm-dd)
            data_formatada = datetime.strptime(str(data_filtro), '%Y-%m-%d').strftime('%d/%m/%Y')
        except ValueError:
            # Caso já venha formatada ou em outro tipo
            data_formatada = str(data_filtro)
    
        p.drawString(230, y, f"Data: {data_formatada}")



    y -= 15

    # Gera cada grupo
    for nome_local, registros_local in grupos.items():
        if not registros_local:
            continue

        p.setFont("Helvetica-Bold", 9)
        p.drawString(margem_esquerda, y, f"Localidade: {nome_local} ({len(registros_local)} registros)")
        y -= 12

        # Cabeçalho da tabela
        p.setFont("Helvetica-Bold", 8)
        p.drawString(margem_esquerda, y, "Nº")
        p.drawString(margem_esquerda + 25, y, "Documento")
        p.drawString(margem_esquerda + 90, y, "Nome")
        p.drawString(margem_esquerda + 280, y, "Número")
        p.drawString(margem_esquerda + 360, y, "Data")
        p.line(margem_esquerda - 5, y - 2, margem_direita, y - 2)
        y -= 12

        # Linhas dos dados
        p.setFont("Helvetica", 8)
        for cont, (documento, nome, numero, dataagendamento, localidade) in enumerate(registros_local, 1):
            if isinstance(dataagendamento, (date, datetime)):
                data_fmt = dataagendamento.strftime('%d/%m/%Y')
            else:
                data_fmt = str(dataagendamento)

            nome = str(nome).upper()
            documento = str(documento).upper()
            linhas_nome = wrap(nome, 35)

            # Primeira linha
            p.drawString(margem_esquerda, y, str(cont))
            p.drawString(margem_esquerda + 25, y, documento)
            p.drawString(margem_esquerda + 90, y, linhas_nome[0])
            p.drawString(margem_esquerda + 280, y, str(numero))
            p.drawString(margem_esquerda + 360, y, data_fmt)

            # Linhas verticais (divisões)
            p.line(margem_esquerda + 20, y + 8, margem_esquerda + 20, y - 6)
            p.line(margem_esquerda + 85, y + 8, margem_esquerda + 85, y - 6)
            p.line(margem_esquerda + 270, y + 8, margem_esquerda + 270, y - 6)
            p.line(margem_esquerda + 350, y + 8, margem_esquerda + 350, y - 6)
            p.line(margem_direita, y + 8, margem_direita, y - 6)

            # Nome longo (múltiplas linhas)
            for extra in linhas_nome[1:]:
                y -= 10
                p.drawString(margem_esquerda + 90, y, extra)

            # Linha horizontal inferior
            y -= 14
            p.line(margem_esquerda - 5, y + 10, margem_direita, y + 10)

            # Quebra de página
            if y < 60:
                p.showPage()
                p.setFont("Helvetica", 8)
                y = 780

        y -= 20  # espaço entre grupos

    p.showPage()
    p.save()
    buffer.seek(0)

    return send_file(
        buffer,
        as_attachment=True,
        download_name=f"relatorio_{tabela}.pdf",
        mimetype='application/pdf'
    )



@app.route('/excluir/<tabela>/<int:id>', methods=['POST'])
@login_required
def excluir(tabela, id):
    try:
        tabela = validar_tabela(tabela)
    except ValueError:
        return "Tabela inválida.", 400

    try:
        conn = conectar_postgres()
        cursor = conn.cursor()
        query = f"DELETE FROM {tabela} WHERE id = %s"
        cursor.execute(query, (id,))
        conn.commit()

         #AUDITORIA DA EXCLUSÃO
        usuario = session['usuario']
        registrar_auditoria(usuario, tabela, 'excluiu', id)

        cursor.close()
        conn.close()

        # 🔹 Marca que deve retornar com a última consulta
        session['retornar_consulta'] = True

        return redirect(url_for('consultar_dados', mensagem6=f"Agendamento excluido com Sucesso!✅"))

    except Exception as e:
        return f"Erro ao excluir: {e}"



# 1️⃣ — Abre o formulário de edição
@app.route('/editar/<tabela>/<int:id>')
@login_required
def editar(tabela, id):
    try:
        tabela = validar_tabela(tabela)
    except ValueError:
        return "Tabela invalida.", 400

    conn = conectar_postgres()
    cursor = conn.cursor()
    cursor.execute(f"""
        SELECT id, nome, numero, dataagendamento
         FROM {tabela} WHERE id = %s
         """, (id,))
    registro = cursor.fetchone()
    conn.close()
    return render_template('atualizar.html', registro=registro, tabela=tabela, usuario=session['usuario'])



@app.route('/atualizar', methods=['POST'])
@login_required
def atualizar():
    id = request.form['id']
    tabela = request.form.get('tabela', '').strip().lower()
    nome = request.form.get('nome', '').strip()
    numero = request.form.get('numero', '').strip()
    data_str = request.form.get('dataagendamento', '').strip()

    try:
        tabela = validar_tabela(tabela)
    except ValueError:
        return "Tabela invalida.", 400

    if not nome:
        return "Nome invalido.", 400

    try:
        dataagendamento = datetime.strptime(data_str, '%Y-%m-%d').date()
    except ValueError:
        return "Data inválida. Use o formato corretamente.", 400
    if dataagendamento < date.today():
        return "Não é permitido agendar em datas passadas.", 400

    erro_data = validar_data_agendamento(dataagendamento)
    if erro_data:
        return render_template(
            'atualizar.html',
            mensagem=f"⛔ {erro_data}",
            registro=(id, nome, numero, dataagendamento),
            tabela=tabela,
            usuario=session['usuario'],
        )

    # Conexão com o banco
    conn = conectar_postgres()
    cursor = conn.cursor()

    cursor.execute(
        "SELECT pg_advisory_xact_lock(hashtext(%s))",
        (f"{tabela}:{dataagendamento.isoformat()}",),
    )

    # Verifica limite por documento para a nova data
    # Ignorando o próprio registro
    cursor.execute(f"""
        SELECT COUNT(*)
        FROM {tabela}
        WHERE dataagendamento = %s
        AND id != %s
    """, (dataagendamento, id))

    total = cursor.fetchone()[0]

    if total >= LIMITE_POR_DOCUMENTO:
        cursor.close()
        conn.close()
        return render_template(
            'atualizar.html',
            mensagem="⛔ Essa data já atingiu o limite de agendamentos. Escolha outra.",
            registro=(id, nome, numero, dataagendamento),
            tabela=tabela,
            usuario=session['usuario']
        )

    # ✅ Se ainda houver vaga na data, atualiza normalmente
    cursor.execute(f"""
        UPDATE {tabela}
        SET nome = %s, numero = %s, dataagendamento = %s
        WHERE id = %s
    """, (nome, numero, dataagendamento, id))

    conn.commit()

    registrar_auditoria(session['usuario'], tabela, 'atualizou', id)

    # 🔹 Marca que deve retornar com a última consulta
    session['retornar_consulta'] = True

    cursor.close()
    conn.close()

    return redirect(
        url_for(
            'consultar_dados',
            usuario=session['usuario'],
            mensagem5=f"{nome} atualizado com sucesso!✅"
        )
    )



@app.route('/auditoria', methods=['GET'])
@admin_required
def auditoria():
    acao = request.args.get('acao')
    tabela = request.args.get('tabela')
    if tabela:
        try:
            tabela = validar_tabela(tabela)
        except ValueError:
            return "Tabela invalida.", 400

    conn = conectar_postgres()
    cursor = conn.cursor()

    sql = """
        SELECT 
            a.usuario,
            a.tabela,
            a.acao,
            a.registro_id,
            COALESCE(te.nome, cni.nome) AS nome_pessoa,
            a.data_hora
        FROM auditoria a
        LEFT JOIN te  ON (LOWER(a.tabela) = 'te'  AND te.id  = a.registro_id)
        LEFT JOIN cni ON (LOWER(a.tabela) = 'cni' AND cni.id = a.registro_id)
        WHERE 1=1
    """
    params = []

    if acao:
        sql += " AND a.acao = %s"
        params.append(acao)
    if tabela:
        sql += " AND LOWER(a.tabela) = LOWER(%s)"
        params.append(tabela)

    sql += " ORDER BY a.data_hora DESC"

    cursor.execute(sql, tuple(params))
    registros = cursor.fetchall()

    cursor.close()
    conn.close()

    return render_template('auditoria.html',
                           registros=registros,
                           acao=acao,
                           tabela=tabela,
                           usuario=session['usuario'])

@app.route('/sobre', methods=['GET'])
@login_required
def sobre():
    return render_template('sobre.html', usuario=session['usuario'])


@app.route('/feriados', methods=['GET', 'POST'])
@admin_required
def feriados():
    mensagem = None
    erro = None

    if request.method == 'POST':
        data_str = request.form.get('data_feriado', '').strip()
        nome = request.form.get('nome', '').strip()
        try:
            data_feriado = datetime.strptime(data_str, '%Y-%m-%d').date()
        except ValueError:
            erro = 'Informe uma data de feriado válida.'
        else:
            if not nome:
                erro = 'Informe o nome do feriado.'
            else:
                conn = conectar_postgres()
                cursor = conn.cursor()
                cursor.execute("""
                    INSERT INTO feriados (data_feriado, nome)
                    VALUES (%s, %s)
                    ON CONFLICT (data_feriado) DO UPDATE
                    SET nome = EXCLUDED.nome
                """, (data_feriado, nome))
                conn.commit()
                cursor.close()
                conn.close()
                mensagem = 'Feriado cadastrado com sucesso.'

    conn = conectar_postgres()
    cursor = conn.cursor()
    cursor.execute("""
        SELECT id, data_feriado, nome
        FROM feriados
        ORDER BY data_feriado
    """)
    registros = cursor.fetchall()
    cursor.close()
    conn.close()

    return render_template(
        'feriados.html',
        usuario=session['usuario'],
        registros=registros,
        mensagem=mensagem,
        erro=erro,
    )


@app.route('/feriados/excluir/<int:id>', methods=['POST'])
@admin_required
def excluir_feriado(id):
    conn = conectar_postgres()
    cursor = conn.cursor()
    cursor.execute("DELETE FROM feriados WHERE id = %s", (id,))
    conn.commit()
    cursor.close()
    conn.close()
    return redirect(url_for('feriados'))


@app.route('/novo_user', methods=['GET', 'POST'])
@admin_required
def novo():
    if request.method == 'POST':
        nome = request.form.get('nome')
        usuario = request.form.get('user')
        senha = request.form.get('senha')

        if not nome or not usuario or not senha:
            return render_template(
                'novo_user.html',
                usuario=session['usuario'],
                mensagem8='Preencha todos os campos.'
            )

        conn = conectar_postgres()
        cursor = conn.cursor()

        sql = """
        INSERT INTO usuarios (nome, usuario, senha) 
        VALUES (%s, %s, crypt(%s, gen_salt('bf')))
        """
        cursor.execute(sql, (nome, usuario, senha))
        conn.commit()
        cursor.close()
        conn.close()

    return render_template('novo_user.html', usuario=session['usuario'], mensagem8='Usuário cadastrado com sucesso')

@app.route('/datas_disponiveis')
@login_required
def datas_disponiveis():
    conn = conectar_postgres()
    cursor = conn.cursor()

    cursor.execute("""
        SELECT DATE(dataagendamento) as dia, COUNT(*) as total
        FROM (
            SELECT dataagendamento FROM cni
            UNION ALL
            SELECT dataagendamento FROM te
        ) AS todas
        GROUP BY DATE(dataagendamento)
    """)

    dados = cursor.fetchall()
    conn.close()

    LIMITE = LIMITE_POR_DOCUMENTO * 2
    eventos = []

    for dia, total in dados:
        if total < LIMITE:
            eventos.append({
                "start": dia.strftime("%Y-%m-%d"),
                "display": "background",
                "backgroundColor": "#2ecc71",
                "classNames": ["disponivel"]
            })
        else:
            eventos.append({
                "start": dia.strftime("%Y-%m-%d"),
                "display": "background",
                "backgroundColor": "#e74c3c",
                "classNames": ["indisponivel"]
            })

    return jsonify(eventos)

if __name__ == '__main__':
    def fechamento_programado():
        hoje = date.today()
        try:
            fechar_mes(hoje.year, hoje.month)
            app.logger.info("Fechamento mensal concluído.")
        except Exception:
            app.logger.exception("Falha no fechamento mensal automático.")

    try:
        from apscheduler.schedulers.background import BackgroundScheduler
        from apscheduler.triggers.cron import CronTrigger

        scheduler = BackgroundScheduler(timezone=os.getenv('TIMEZONE', 'America/Bahia'))
        scheduler.add_job(
            fechamento_programado,
            trigger=CronTrigger(day='last', hour=23, minute=55),
            id='fechamento-mensal',
            replace_existing=True,
            max_instances=1,
        )
        scheduler.start()
    except Exception:
        app.logger.exception("Não foi possível iniciar o agendador mensal.")

    if os.getenv('FLASK_DEBUG', 'false').lower() == 'true':
        app.run(
            host=os.getenv('FLASK_HOST', '127.0.0.1'),
            port=int(os.getenv('FLASK_PORT', '5000')),
            debug=True,
        )
    else:
        from waitress import serve
        serve(
            app,
            host=os.getenv('FLASK_HOST', '127.0.0.1'),
            port=int(os.getenv('FLASK_PORT', '5000')),
            threads=int(os.getenv('WAITRESS_THREADS', '8')),
        )



