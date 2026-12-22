from flask import Flask, render_template, request, redirect, url_for, session, send_file, jsonify, abort, g
from werkzeug.exceptions import HTTPException
from werkzeug.middleware.proxy_fix import ProxyFix
import psycopg2
from flask_session import Session
from functools import wraps
import os
from dotenv import load_dotenv
from flask_wtf.csrf import CSRFProtect
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
import logging
import calendar
import json
import hashlib
import hmac
import re
import secrets
import smtplib
import ssl
import time
from email.message import EmailMessage
from pathlib import Path
from datetime import datetime, date, timedelta
from reportlab.lib.pagesizes import A4
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle
from xml.sax.saxutils import escape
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
    if os.getenv('FLASK_DEBUG', 'false').lower() == 'true':
        app.secret_key = os.urandom(32)
    else:
        raise RuntimeError('Configure uma SECRET_KEY estável antes de iniciar o sistema.')

app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE='Lax',
    SESSION_COOKIE_NAME='agenda_session',
    SESSION_COOKIE_SECURE=os.getenv('SESSION_COOKIE_SECURE', 'false').lower() == 'true',
    PERMANENT_SESSION_LIFETIME=int(os.getenv('SESSION_LIFETIME_MINUTES', '480')) * 60,
    SESSION_TYPE='filesystem',
    SESSION_FILE_DIR=os.getenv(
        'SESSION_FILE_DIR',
        str(Path(app.instance_path) / 'sessions'),
    ),
    SESSION_FILE_THRESHOLD=1000,
    SESSION_USE_SIGNER=True,
    SESSION_ID_LENGTH=32,
    MAX_CONTENT_LENGTH=2 * 1024 * 1024,
)

app.config['WTF_CSRF_TIME_LIMIT'] = int(os.getenv('CSRF_TOKEN_LIFETIME_SECONDS', '3600'))
PILOT_MODE = os.getenv('PILOT_MODE', 'true').lower() == 'true'
MONTHLY_CLOSING_ENABLED = os.getenv(
    'MONTHLY_CLOSING_ENABLED',
    'false',
).lower() == 'true'
if not PILOT_MODE and not app.config['SESSION_COOKIE_SECURE']:
    raise RuntimeError('Configure HTTPS e cookies seguros antes de desativar o modo piloto.')
Session(app)
if os.getenv('TRUST_PROXY', 'false').lower() == 'true':
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

TABELAS_PERMITIDAS = {'cni', 'te'}
LIMITE_POR_DOCUMENTO = int(os.getenv('LIMITE_POR_DOCUMENTO', '10'))
NOME_CRIADOR_SISTEMA = 'Rangel Andrade Cunha Bertoldo'


@app.context_processor
def dados_comuns_dos_templates():
    return {
        'ano_corrente': date.today().year,
        'nome_criador_sistema': NOME_CRIADOR_SISTEMA,
    }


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
            for usuario in os.getenv('ADMIN_USERS', '').split(',')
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


PDF_COR_PRIMARIA = colors.HexColor('#8A4300')
PDF_COR_DESTAQUE = colors.HexColor('#E9B03D')
PDF_COR_TEXTO = colors.HexColor('#263238')
PDF_COR_SUAVE = colors.HexColor('#F3F5F7')
PDF_COR_BORDA = colors.HexColor('#D6DCE2')


def estilos_pdf():
    base = getSampleStyleSheet()
    return {
        'subtitle': ParagraphStyle(
            'ReportSubtitle',
            parent=base['Normal'],
            fontName='Helvetica',
            fontSize=10,
            leading=14,
            textColor=colors.HexColor('#52606D'),
            spaceAfter=12,
        ),
        'section': ParagraphStyle(
            'ReportSection',
            parent=base['Heading2'],
            fontName='Helvetica-Bold',
            fontSize=11,
            leading=14,
            textColor=PDF_COR_PRIMARIA,
            spaceBefore=12,
            spaceAfter=6,
            keepWithNext=True,
        ),
        'cell': ParagraphStyle(
            'ReportCell',
            parent=base['BodyText'],
            fontName='Helvetica',
            fontSize=8,
            leading=10,
            textColor=PDF_COR_TEXTO,
        ),
        'cell_header': ParagraphStyle(
            'ReportCellHeader',
            parent=base['BodyText'],
            fontName='Helvetica-Bold',
            fontSize=8,
            leading=10,
            textColor=colors.white,
        ),
        'metric_label': ParagraphStyle(
            'ReportMetricLabel',
            parent=base['BodyText'],
            fontName='Helvetica',
            fontSize=8,
            leading=10,
            textColor=colors.white,
            alignment=TA_CENTER,
        ),
        'metric_value': ParagraphStyle(
            'ReportMetricValue',
            parent=base['BodyText'],
            fontName='Helvetica-Bold',
            fontSize=14,
            leading=17,
            textColor=PDF_COR_TEXTO,
            alignment=TA_CENTER,
        ),
    }


def paragrafo_pdf(valor, estilo):
    return Paragraph(escape(str(valor if valor is not None else '—')), estilo)


def desenhar_cabecalho_rodape(pdf_canvas, documento, titulo):
    largura, altura = A4
    logo = Path(__file__).parent / 'static' / 'midias' / 'logo2.png'
    pdf_canvas.saveState()

    if logo.is_file():
        pdf_canvas.drawImage(
            str(logo),
            36,
            altura - 68,
            width=48,
            height=48,
            preserveAspectRatio=True,
            anchor='c',
            mask='auto',
        )

    pdf_canvas.setFillColor(PDF_COR_TEXTO)
    pdf_canvas.setFont('Helvetica-Bold', 13)
    pdf_canvas.drawString(96, altura - 38, 'PREFEITURA DE MORPARÁ')
    pdf_canvas.setFillColor(PDF_COR_PRIMARIA)
    pdf_canvas.setFont('Helvetica-Bold', 10)
    pdf_canvas.drawString(96, altura - 54, titulo.upper())

    pdf_canvas.setStrokeColor(PDF_COR_DESTAQUE)
    pdf_canvas.setLineWidth(2)
    pdf_canvas.line(36, altura - 78, largura - 36, altura - 78)

    pdf_canvas.setStrokeColor(PDF_COR_BORDA)
    pdf_canvas.setLineWidth(0.5)
    pdf_canvas.line(36, 34, largura - 36, 34)
    pdf_canvas.setFillColor(colors.HexColor('#66717A'))
    pdf_canvas.setFont('Helvetica', 8)
    pdf_canvas.drawString(
        36,
        21,
        f"Gerado em {datetime.now().strftime('%d/%m/%Y às %H:%M')}",
    )
    pdf_canvas.drawRightString(largura - 36, 21, f"Página {documento.page}")
    pdf_canvas.restoreState()


def tabela_pdf(cabecalhos, linhas, larguras, estilos):
    dados = [[paragrafo_pdf(celula, estilos['cell_header']) for celula in cabecalhos]]
    dados.extend([
        [paragrafo_pdf(celula, estilos['cell']) for celula in linha]
        for linha in linhas
    ])
    tabela = Table(dados, colWidths=larguras, repeatRows=1, hAlign='LEFT')
    tabela.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), PDF_COR_PRIMARIA),
        ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ('GRID', (0, 0), (-1, -1), 0.35, PDF_COR_BORDA),
        ('LEFTPADDING', (0, 0), (-1, -1), 7),
        ('RIGHTPADDING', (0, 0), (-1, -1), 7),
        ('TOPPADDING', (0, 0), (-1, -1), 6),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 6),
        *[
            ('BACKGROUND', (0, row), (-1, row), PDF_COR_SUAVE)
            for row in range(2, len(dados), 2)
        ],
    ]))
    return tabela


def adicionar_indicadores_pdf(historia, indicadores, estilos):
    if not indicadores:
        return

    col_width = (A4[0] - 72) / len(indicadores)
    dados = [
        [paragrafo_pdf(etiqueta, estilos['metric_label']) for etiqueta, _ in indicadores],
        [paragrafo_pdf(valor, estilos['metric_value']) for _, valor in indicadores],
    ]
    tabela = Table(dados, colWidths=[col_width] * len(indicadores), hAlign='LEFT')
    tabela.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), PDF_COR_PRIMARIA),
        ('BACKGROUND', (0, 1), (-1, 1), PDF_COR_SUAVE),
        ('BOX', (0, 0), (-1, -1), 0.7, PDF_COR_BORDA),
        ('INNERGRID', (0, 0), (-1, -1), 0.7, colors.white),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('TOPPADDING', (0, 0), (-1, -1), 8),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 8),
    ]))
    historia.extend([tabela, Spacer(1, 10)])


def gerar_pdf_profissional(buffer, titulo, subtitulo, indicadores, secoes):
    largura_conteudo = A4[0] - 72
    estilos = estilos_pdf()
    historia = [
        Paragraph(escape(subtitulo), estilos['subtitle']),
    ]
    adicionar_indicadores_pdf(historia, indicadores, estilos)

    if not secoes:
        historia.append(Paragraph('Nenhum agendamento encontrado para este relatório.', estilos['subtitle']))

    for titulo_secao, cabecalhos, linhas, larguras in secoes:
        historia.append(Paragraph(escape(titulo_secao), estilos['section']))
        if linhas:
            historia.append(tabela_pdf(cabecalhos, linhas, larguras, estilos))
        else:
            historia.append(Paragraph('Nenhum registro neste grupo.', estilos['subtitle']))

    documento = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        rightMargin=36,
        leftMargin=36,
        topMargin=94,
        bottomMargin=48,
        title=titulo,
        author='Prefeitura de Morpará',
        subject=subtitulo,
    )
    documento.build(
        historia,
        onFirstPage=lambda pdf_canvas, doc: desenhar_cabecalho_rodape(pdf_canvas, doc, titulo),
        onLaterPages=lambda pdf_canvas, doc: desenhar_cabecalho_rodape(pdf_canvas, doc, titulo),
    )
    buffer.seek(0)
    return buffer


def gerar_relatorio_mensal_pdf(ano, mes, registros):
    pasta = Path(os.getenv(
        'REPORT_OUTPUT_DIR',
        str(Path(app.instance_path) / 'reports'),
    ))
    pasta.mkdir(parents=True, exist_ok=True)
    caminho = pasta / f"fechamento-{ano:04d}-{mes:02d}.pdf"

    totais = {
        tabela: sum(1 for registro in registros if registro['tabela'] == tabela)
        for tabela in ('cni', 'te')
    }
    secoes = []
    larguras = [300, 100]

    for tabela in ('cni', 'te'):
        itens = [registro for registro in registros if registro['tabela'] == tabela]
        datas = sorted(set(str(registro['data']) for registro in itens), key=lambda valor: (
            datetime.strptime(valor, '%d/%m/%Y') if '/' in valor else datetime.max
        ))

        for data_registro in datas:
            itens_do_dia = [registro for registro in itens if str(registro['data']) == data_registro]
            contagens_localidade = {}
            for registro in itens_do_dia:
                localidade = (registro.get('localidade') or 'Não informada').upper()
                contagens_localidade[localidade] = contagens_localidade.get(localidade, 0) + 1
            linhas = sorted(contagens_localidade.items())
            secoes.append((
                f"{tabela.upper()} · {data_registro} · {len(itens_do_dia)} agendamento(s)",
                ('Localidade', 'Agendamentos'),
                linhas,
                larguras,
            ))

    buffer = io.BytesIO()
    gerar_pdf_profissional(
        buffer,
        'Fechamento mensal de agendamentos',
        f"Resumo do período de {mes:02d}/{ano:04d}",
        (
            ('TOTAL GERAL', len(registros)),
            ('CNI', totais['cni']),
            ('TÍTULO DE ELEITOR', totais['te']),
        ),
        secoes,
    )

    caminho.write_bytes(buffer.getvalue())
    if not caminho.is_file() or caminho.stat().st_size == 0:
        raise RuntimeError("O relatório mensal não foi criado corretamente.")
    return str(caminho.resolve())


def fechar_mes(ano, mes):
    if not MONTHLY_CLOSING_ENABLED:
        raise RuntimeError(
            'Fechamento mensal desativado até a política de retenção ser aprovada.'
        )

    if mes < 1 or mes > 12:
        raise ValueError("Mês inválido.")
    if (ano, mes) >= (date.today().year, date.today().month):
        raise ValueError("Só é permitido fechar meses já encerrados.")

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
        "style-src 'self'; script-src 'self'; object-src 'none'; "
        "base-uri 'self'; form-action 'self'; frame-ancestors 'none'",
    )
    if request.endpoint != 'static':
        response.headers.setdefault('Cache-Control', 'no-store')
    if request.is_secure:
        response.headers.setdefault(
            'Strict-Transport-Security',
            'max-age=31536000; includeSubDomains',
        )
    return response


@app.before_request
def exigir_https_fora_do_piloto():
    if not PILOT_MODE and not request.is_secure:
        abort(400)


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

    if request.method == 'POST' and not MONTHLY_CLOSING_ENABLED:
        erro = 'Fechamento mensal desativado até a política de retenção ser aprovada.'
    elif request.method == 'POST':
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
        fechamento_habilitado=MONTHLY_CLOSING_ENABLED,
        ano_atual=hoje.year,
        mes_atual=hoje.month,
    )

#Função de conexão com banco
def conectar_postgres():
    return psycopg2.connect(
        host=os.getenv('DB_HOST', 'localhost'),
        port=os.getenv('DB_PORT', '5432'),
        database=os.getenv('DB_NAME', 'agenda'),
        user=os.getenv('DB_USER', 'agenda_app'),
        password=os.getenv('DB_PASSWORD', ''),
    )

# Função para registrar as ações de cada usuário
def registrar_auditoria(
    cursor,
    usuario,
    tabela,
    acao,
    registro_id,
    dados_anteriores=None,
    dados_novos=None,
):
    sql = """
        INSERT INTO auditoria (
            usuario, tabela, acao, registro_id, dados_anteriores, dados_novos
        )
        VALUES (%s, %s, %s, %s, %s::jsonb, %s::jsonb)
    """
    cursor.execute(sql, (
        usuario,
        tabela,
        acao,
        registro_id,
        json.dumps(dados_anteriores, ensure_ascii=False) if dados_anteriores is not None else None,
        json.dumps(dados_novos, ensure_ascii=False) if dados_novos is not None else None,
    ))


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
            app.session_interface.regenerate(session)
            session.clear()
            session['usuario'] = usuario
            session.permanent = True
            return redirect(url_for('index'))
        else:
            return render_template('login.html', mensagem7=f'Usuário ou senha incorretos')

    return render_template('login.html')


@app.route('/')
def inicio():
    if 'usuario' in session:
        return redirect(url_for('index'))
    return render_template('inicio_publico.html')


@app.route('/tutorial')
def tutorial_publico():
    if 'usuario' in session:
        return redirect(url_for('index'))
    return render_template('tutorial_publico.html')


@app.route('/logout', methods=['POST'])
def logout():
    session.clear()
    return redirect(url_for('login'))


@app.route('/meus-agendamentos/encerrar', methods=['POST'])
def encerrar_consulta_publica():
    session.pop('agendamentos_autorizados', None)
    session.pop('email_code_challenge', None)
    session.pop('email_code_pending', None)
    return redirect(url_for('meus_agendamentos'))

# -----------------------------
# PÁGINA PRINCIPAL (só se logado)
# -----------------------------
@app.route('/index')
@login_required
def index():
    administradores = {
        usuario.strip().lower()
        for usuario in os.getenv('ADMIN_USERS', '').split(',')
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
    return render_template(
        'formulario.html',
        usuario=session['usuario'],
        piloto=False,
    )


@app.route('/agendar')
def agendar():
    return render_template(
        'formulario.html',
        usuario=None,
        area_publica=True,
    )


def validar_email(email):
    email = (email or '').strip()
    return (
        len(email) <= 254
        and re.fullmatch(r'[^@\s]+@[^@\s]+\.[^@\s]+', email) is not None
    )


def criar_codigo_verificacao():
    return f'{secrets.randbelow(1_000_000):06d}'


def hash_codigo_verificacao(codigo):
    return hmac.new(
        str(app.secret_key).encode('utf-8'),
        codigo.encode('utf-8'),
        hashlib.sha256,
    ).hexdigest()


def smtp_configurado():
    usuario = os.getenv('SMTP_USERNAME', '').strip()
    senha = os.getenv('SMTP_PASSWORD', '')
    host = os.getenv('SMTP_HOST', 'smtp.gmail.com').strip()
    try:
        porta = int(os.getenv('SMTP_PORT', '587'))
    except ValueError:
        return False
    return bool(host) and validar_email(usuario) and bool(senha) and 1 <= porta <= 65535


def enviar_codigo_verificacao_email(destinatario, codigo):
    usuario = os.getenv('SMTP_USERNAME', '').strip()
    senha = os.getenv('SMTP_PASSWORD', '')
    host = os.getenv('SMTP_HOST', 'smtp.gmail.com').strip()

    if not validar_email(usuario) or not senha:
        raise RuntimeError(
            'Configure SMTP_USERNAME e SMTP_PASSWORD para habilitar o envio de e-mails.'
        )
    try:
        porta = int(os.getenv('SMTP_PORT', '587'))
    except ValueError as exc:
        raise RuntimeError('SMTP_PORT deve ser uma porta numérica válida.') from exc

    mensagem = EmailMessage()
    mensagem['Subject'] = 'Código para acessar seus agendamentos'
    mensagem['From'] = usuario
    mensagem['To'] = destinatario
    mensagem.set_content(
        'Olá,\n\n'
        'Use o código abaixo para acessar seus agendamentos:\n\n'
        f'{codigo}\n\n'
        'O código expira em 10 minutos. Se você não solicitou este código, '
        'ignore esta mensagem.\n'
    )

    with smtplib.SMTP(host, porta, timeout=15) as servidor:
        servidor.ehlo()
        servidor.starttls(context=ssl.create_default_context())
        servidor.ehlo()
        servidor.login(usuario, senha)
        servidor.send_message(mensagem)


def _formatar_agendamento(tabela, registro):
    registro_id, nome, numero, dataagendamento, cpf_registro, localidade = registro
    data_formatada = (
        dataagendamento.strftime('%d/%m/%Y')
        if isinstance(dataagendamento, (date, datetime))
        else str(dataagendamento)
    )
    return {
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
    }


def buscar_agendamentos_por_cpf_email(cpf, email):
    registros = []
    conn = conectar_postgres()
    cursor = conn.cursor()

    for tabela in sorted(TABELAS_PERMITIDAS):
        cursor.execute(f"""
            SELECT id, nome, numero, dataagendamento, cpf, localidade
            FROM {tabela}
            WHERE regexp_replace(COALESCE(cpf, ''), '[^0-9]', '', 'g') = %s
              AND lower(btrim(email)) = %s
            ORDER BY dataagendamento ASC, id ASC
        """, (cpf, email))

        for registro in cursor.fetchall():
            registros.append(_formatar_agendamento(tabela, registro))

    cursor.close()
    conn.close()
    return registros


def buscar_agendamentos_autorizados(autorizados):
    registros = []
    conn = conectar_postgres()
    cursor = conn.cursor()

    for tabela in sorted(TABELAS_PERMITIDAS):
        ids = [
            item['id']
            for item in autorizados
            if item.get('tabela') == tabela and isinstance(item.get('id'), int)
        ]
        if not ids:
            continue

        cursor.execute(f"""
            SELECT id, nome, numero, dataagendamento, cpf, localidade
            FROM {tabela}
            WHERE id = ANY(%s)
            ORDER BY dataagendamento ASC, id ASC
        """, (ids,))
        registros.extend(
            _formatar_agendamento(tabela, registro)
            for registro in cursor.fetchall()
        )

    cursor.close()
    conn.close()
    return registros


def cpf_esta_autorizado(tabela, registro_id):
    try:
        tabela = validar_tabela(tabela)
    except ValueError:
        return False

    return any(
        item.get('tabela') == tabela and item.get('id') == registro_id
        for item in session.get('agendamentos_autorizados', [])
    )


@app.route('/meus-agendamentos', methods=['GET', 'POST'])
@limiter.limit(os.getenv('PUBLIC_SEARCH_RATE_LIMIT', '10 per minute'))
@limiter.limit(os.getenv('EMAIL_CODE_RATE_LIMIT', '5 per hour'), methods=['POST'])
def meus_agendamentos():
    mensagem = request.args.get('mensagem')
    erro = request.args.get('erro')
    cpf = ''
    email = ''
    registros = []
    code_pending = False

    if request.method == 'POST':
        acao = request.form.get('acao', 'solicitar_codigo')
        if acao == 'solicitar_codigo':
            cpf = ''.join(filter(str.isdigit, request.form.get('cpf', '')))
            email = request.form.get('email', '').strip().lower()
            session.pop('agendamentos_autorizados', None)
            session.pop('email_code_challenge', None)
            session.pop('email_code_pending', None)
            if not validar_cpf(cpf) or not validar_email(email):
                erro = 'Informe um CPF e um e-mail válidos.'
            elif not smtp_configurado():
                erro = 'Não foi possível enviar o código agora. Tente novamente mais tarde.'
            else:
                session['email_code_pending'] = True
                registros = buscar_agendamentos_por_cpf_email(cpf, email)
                code_pending = True
                mensagem = (
                    'Se os dados corresponderem a um agendamento, '
                    'enviaremos um código ao e-mail cadastrado.'
                )
                if registros:
                    codigo = criar_codigo_verificacao()
                    session['email_code_challenge'] = {
                        'codigo_hash': hash_codigo_verificacao(codigo),
                        'autorizados': [
                            {'tabela': registro['tabela'], 'id': registro['id']}
                            for registro in registros
                        ],
                        'expira_em': int(time.time()) + 600,
                        'tentativas': 0,
                    }
                    try:
                        enviar_codigo_verificacao_email(email, codigo)
                    except (OSError, RuntimeError, smtplib.SMTPException):
                        session.pop('email_code_challenge', None)
                        session.pop('email_code_pending', None)
                        app.logger.exception('Falha ao enviar código de verificação por e-mail.')
                        erro = 'Não foi possível enviar o código agora. Tente novamente mais tarde.'
                        mensagem = None
                        code_pending = False
                registros = []
        elif acao == 'confirmar_codigo':
            desafio = session.get('email_code_challenge')
            codigo = request.form.get('codigo_verificacao', '').strip()
            if not desafio:
                erro = 'Código inválido, expirado ou bloqueado. Solicite um novo código.'
                session['email_code_pending'] = True
                code_pending = True
            elif int(desafio.get('expira_em', 0)) <= int(time.time()):
                session.pop('email_code_challenge', None)
                erro = 'Código inválido, expirado ou bloqueado. Solicite um novo código.'
                code_pending = True
            elif int(desafio.get('tentativas', 0)) >= 5:
                session.pop('email_code_challenge', None)
                erro = 'Código inválido, expirado ou bloqueado. Solicite um novo código.'
                code_pending = True
            elif not hmac.compare_digest(
                hash_codigo_verificacao(codigo),
                desafio.get('codigo_hash', ''),
            ):
                desafio['tentativas'] = int(desafio.get('tentativas', 0)) + 1
                if desafio['tentativas'] >= 5:
                    session.pop('email_code_challenge', None)
                    erro = 'Código inválido, expirado ou bloqueado. Solicite um novo código.'
                else:
                    session['email_code_challenge'] = desafio
                    erro = 'Código inválido ou expirado. Solicite um novo código.'
                code_pending = True
            else:
                session['agendamentos_autorizados'] = desafio.get('autorizados', [])
                session.pop('email_code_challenge', None)
                session.pop('email_code_pending', None)
                session.permanent = True
                return redirect(url_for('meus_agendamentos'))
        elif acao == 'cancelar_codigo':
            session.pop('email_code_challenge', None)
            session.pop('email_code_pending', None)
            return redirect(url_for('meus_agendamentos'))
        else:
            abort(400)
    else:
        desafio = session.get('email_code_challenge')
        if desafio and int(desafio.get('expira_em', 0)) <= int(time.time()):
            session.pop('email_code_challenge', None)
            erro = 'Código inválido, expirado ou bloqueado. Solicite um novo código.'
        code_pending = bool(session.get('email_code_pending'))
        autorizados = session.get('agendamentos_autorizados', [])
        if autorizados:
            registros = buscar_agendamentos_autorizados(autorizados)

    return render_template(
        'meus_agendamentos.html',
        usuario=None,
        registros=registros,
        cpf=cpf,
        email=email,
        mensagem=mensagem,
        erro=erro,
        code_pending=code_pending,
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
            return redirect(url_for(
                'meus_agendamentos',
                erro="Não é permitido agendar em data passada.",
            ))

        erro_data = validar_data_agendamento(nova_data)
        if erro_data:
            cursor.close()
            conn.close()
            return redirect(url_for('meus_agendamentos', erro=erro_data))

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
                erro='Essa data já atingiu o limite de agendamentos.',
            ))

        cursor.execute(f"""
            SELECT nome, dataagendamento
            FROM {tabela}
            WHERE id = %s
            FOR UPDATE
        """, (id,))
        registro_anterior = cursor.fetchone()
        if not registro_anterior:
            cursor.close()
            conn.close()
            abort(404)

        try:
            cursor.execute(f"""
                UPDATE {tabela}
                SET dataagendamento = %s
                WHERE id = %s
            """, (nova_data, id))
            registrar_auditoria(
                cursor,
                'PUBLICO',
                tabela,
                'alterou_data',
                id,
                dados_anteriores={
                    'nome': registro_anterior[0],
                    'dataagendamento': registro_anterior[1].isoformat(),
                },
                dados_novos={
                    'nome': registro_anterior[0],
                    'dataagendamento': nova_data.isoformat(),
                },
            )
            conn.commit()
        except Exception:
            conn.rollback()
            app.logger.exception('Falha ao alterar data do agendamento.')
            return "Não foi possível alterar a data. Tente novamente.", 500
        finally:
            cursor.close()
            conn.close()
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
    cursor.execute(f"""
        SELECT nome, dataagendamento
        FROM {tabela}
        WHERE id = %s
        FOR UPDATE
    """, (id,))
    registro_anterior = cursor.fetchone()
    if not registro_anterior:
        cursor.close()
        conn.close()
        abort(404)

    try:
        cursor.execute(f"DELETE FROM {tabela} WHERE id = %s", (id,))
        registrar_auditoria(
            cursor,
            'PUBLICO',
            tabela,
            'excluiu_publicamente',
            id,
            dados_anteriores={
                'nome': registro_anterior[0],
                'dataagendamento': registro_anterior[1].isoformat(),
            },
        )
        conn.commit()
    except Exception:
        conn.rollback()
        app.logger.exception('Falha ao excluir agendamento público.')
        return "Não foi possível excluir o agendamento. Tente novamente.", 500
    finally:
        cursor.close()
        conn.close()

    return redirect(url_for(
        'meus_agendamentos',
        mensagem='Agendamento excluído com sucesso.',
    ))


@app.route('/enviar', methods=['POST']) 
def receber_dados():
    documento = request.form.get('documento', '').strip().lower()
    nome = request.form.get('nome', '').strip()
    cpf = request.form.get('cpf', '').strip()
    email = request.form.get('email', '').strip().lower()
    numero = request.form.get('numero', '').strip()
    dataagendamento = request.form.get('dataagendamento', '').strip()
    localidade = request.form.get('localidade', '').strip().lower()

    if documento not in ('cni', 'te'):
        return "Documento invalido.", 400

    if not nome:
        return "Nome invalido.", 400
    if not validar_email(email):
        return render_template(
            'formulario.html',
            mensagem_email='Informe um e-mail válido para confirmar o acesso ao agendamento.',
        ), 400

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
    cursor.execute(f"""
        SELECT 1
        FROM {tabela}
        WHERE regexp_replace(COALESCE(cpf, ''), '[^0-9]', '', 'g') = %s
    """, (cpf,))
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
    INSERT INTO {tabela} (
        documento, nome, cpf, email, numero, dataagendamento, localidade
    )
    VALUES (%s, %s, %s, %s, %s, %s, %s)
    RETURNING id
    """
    try:
        cursor.execute(sql, (
            documento,
            nome,
            cpf,
            email,
            numero,
            dataagendamento,
            localidade,
        ))
        registro_id = cursor.fetchone()[0]

        usuario_operacao = session.get('usuario', 'PUBLICO')
        registrar_auditoria(cursor, usuario_operacao, tabela, 'inseriu', registro_id)
        conn.commit()
    except Exception:
        conn.rollback()
        app.logger.exception('Falha ao criar agendamento.')
        cursor.close()
        conn.close()
        return "Não foi possível concluir o agendamento. Tente novamente.", 500

    cursor.close()
    conn.close()

    session.pop('agendamentos_autorizados', None)
    session.pop('email_code_challenge', None)
    session.pop('email_code_pending', None)
    session['protocolo_agendamento'] = {
        'numero': f'{documento.upper()}-{registro_id:06d}',
        'nome': nome,
        'documento': 'Carteira de Identidade' if documento == 'cni' else 'Título de Eleitor',
        'data': dataagendamento.strftime('%d/%m/%Y'),
        'localidade': {
            'sede': 'Sede',
            'interior': 'Interior',
            'outros': 'Outro município',
        }[localidade],
    }
    session.permanent = True
    return redirect(url_for('protocolo_agendamento'))


@app.route('/protocolo-agendamento')
def protocolo_agendamento():
    protocolo = session.pop('protocolo_agendamento', None)
    if not protocolo:
        return redirect(url_for('agendar'))
    return render_template('protocolo_agendamento.html', protocolo=protocolo)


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
        is_admin=session['usuario'].lower() in {
            nome.strip().lower()
            for nome in os.getenv('ADMIN_USERS', '').split(',')
            if nome.strip()
        },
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

    if data_filtro:
        try:
            datetime.strptime(data_filtro, '%Y-%m-%d')
        except ValueError:
            return "Data inválida.", 400

    return send_file(
        construir_pdf_agendamentos(tabela, data_filtro),
        as_attachment=False,
        download_name=f"relatorio_{tabela}.pdf",
        mimetype='application/pdf',
    )


def construir_pdf_agendamentos(tabela, data_filtro):
    conn = conectar_postgres()
    cursor = conn.cursor()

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

    if data_filtro:
        try:
            data_formatada = datetime.strptime(
                str(data_filtro),
                '%Y-%m-%d',
            ).strftime('%d/%m/%Y')
        except ValueError:
            data_formatada = str(data_filtro)
        periodo = f"Data do agendamento: {data_formatada}"
    else:
        periodo = "Período: todos os agendamentos cadastrados"

    larguras = [34, 68, 173, 86, 74, 88]
    secoes = []
    for nome_local, registros_local in grupos.items():
        if not registros_local:
            continue

        linhas = []
        for indice, (documento, nome, numero, dataagendamento, localidade) in enumerate(
            registros_local,
            1,
        ):
            data_formatada = (
                dataagendamento.strftime('%d/%m/%Y')
                if isinstance(dataagendamento, (date, datetime))
                else str(dataagendamento)
            )
            linhas.append((
                indice,
                str(documento).upper(),
                str(nome).upper(),
                numero or '—',
                data_formatada,
                localidade or '—',
            ))

        secoes.append((
            f"{nome_local} · {len(registros_local)} agendamento(s)",
            ('Nº', 'Documento', 'Nome', 'Telefone', 'Data', 'Localidade'),
            linhas,
            larguras,
        ))

    buffer = io.BytesIO()
    gerar_pdf_profissional(
        buffer,
        'Relatório de agendamentos',
        f"Documento: {tabela.upper()} · {periodo}",
        (
            ('TOTAL DE REGISTROS', len(registros)),
            ('DOCUMENTO', tabela.upper()),
            ('LOCALIDADES', sum(bool(grupo) for grupo in grupos.values())),
        ),
        secoes,
    )

    buffer.seek(0)
    return buffer


@app.route('/excluir/<tabela>/<int:id>', methods=['POST'])
@login_required
def excluir(tabela, id):
    try:
        tabela = validar_tabela(tabela)
    except ValueError:
        return "Tabela inválida.", 400

    conn = conectar_postgres()
    cursor = conn.cursor()
    try:
        cursor.execute(f"""
            SELECT nome, dataagendamento
            FROM {tabela}
            WHERE id = %s
            FOR UPDATE
        """, (id,))
        registro_anterior = cursor.fetchone()
        if not registro_anterior:
            abort(404)

        query = f"DELETE FROM {tabela} WHERE id = %s"
        cursor.execute(query, (id,))

         #AUDITORIA DA EXCLUSÃO
        usuario = session['usuario']
        registrar_auditoria(
            cursor,
            usuario,
            tabela,
            'excluiu',
            id,
            dados_anteriores={
                'nome': registro_anterior[0],
                'dataagendamento': registro_anterior[1].isoformat(),
            },
        )
        conn.commit()

        # 🔹 Marca que deve retornar com a última consulta
        session['retornar_consulta'] = True

        return redirect(url_for('consultar_dados', mensagem6=f"Agendamento excluido com Sucesso!✅"))

    except HTTPException:
        conn.rollback()
        raise
    except Exception:
        conn.rollback()
        app.logger.exception('Falha ao excluir agendamento.')
        return "Não foi possível excluir o agendamento. Tente novamente.", 500
    finally:
        cursor.close()
        conn.close()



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
        SELECT id, nome, numero, dataagendamento, email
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
    email = request.form.get('email', '').strip().lower()
    data_str = request.form.get('dataagendamento', '').strip()

    try:
        tabela = validar_tabela(tabela)
    except ValueError:
        return "Tabela invalida.", 400

    if not nome:
        return "Nome invalido.", 400
    if email and not validar_email(email):
        return "E-mail inválido.", 400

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
            registro=(id, nome, numero, dataagendamento, email),
            tabela=tabela,
            usuario=session['usuario'],
        )

    # Conexão com o banco
    conn = conectar_postgres()
    cursor = conn.cursor()

    try:
        cursor.execute(
            "SELECT pg_advisory_xact_lock(hashtext(%s))",
            (f"{tabela}:{dataagendamento.isoformat()}",),
        )
        cursor.execute(f"""
            SELECT COUNT(*)
            FROM {tabela}
            WHERE dataagendamento = %s
              AND id != %s
        """, (dataagendamento, id))

        if cursor.fetchone()[0] >= LIMITE_POR_DOCUMENTO:
            return render_template(
                'atualizar.html',
                mensagem="⛔ Essa data já atingiu o limite de agendamentos. Escolha outra.",
                registro=(id, nome, numero, dataagendamento, email),
                tabela=tabela,
                usuario=session['usuario'],
            )

        cursor.execute(f"""
            SELECT nome, numero, dataagendamento, email
            FROM {tabela}
            WHERE id = %s
            FOR UPDATE
        """, (id,))
        registro_anterior = cursor.fetchone()
        if not registro_anterior:
            abort(404)

        cursor.execute(f"""
            UPDATE {tabela}
            SET nome = %s, numero = %s, dataagendamento = %s, email = %s
            WHERE id = %s
        """, (nome, numero, dataagendamento, email or None, id))
        registrar_auditoria(
            cursor,
            session['usuario'],
            tabela,
            'atualizou',
            id,
            dados_anteriores={
                'nome': registro_anterior[0],
                'numero': registro_anterior[1],
                'dataagendamento': registro_anterior[2].isoformat(),
                'email_cadastrado': bool(registro_anterior[3]),
            },
            dados_novos={
                'nome': nome,
                'numero': numero,
                'dataagendamento': dataagendamento.isoformat(),
                'email_cadastrado': bool(email),
            },
        )
        conn.commit()
    except HTTPException:
        conn.rollback()
        raise
    except Exception:
        conn.rollback()
        app.logger.exception('Falha ao atualizar agendamento administrativo.')
        return "Não foi possível atualizar o agendamento. Tente novamente.", 500
    finally:
        cursor.close()
        conn.close()

    # 🔹 Marca que deve retornar com a última consulta
    session['retornar_consulta'] = True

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
            COALESCE(
                a.dados_anteriores->>'nome',
                a.dados_novos->>'nome',
                te.nome,
                cni.nome
            ) AS nome_pessoa,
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
    mensagem8 = None
    if request.method == 'POST':
        nome = request.form.get('nome', '').strip()
        usuario = request.form.get('user', '').strip()
        senha = request.form.get('senha')

        if not nome or not usuario or not senha:
            mensagem8 = 'Preencha todos os campos.'
        elif len(nome) > 200 or len(usuario) > 100:
            mensagem8 = 'O nome ou usuário excede o tamanho permitido.'
        elif len(senha) < 12 or len(senha.encode('utf-8')) > 72:
            mensagem8 = 'Use uma senha com pelo menos 12 caracteres e no máximo 72 bytes.'
        else:
            conn = conectar_postgres()
            cursor = conn.cursor()
            try:
                cursor.execute("""
                    INSERT INTO usuarios (nome, usuario, senha)
                    VALUES (%s, %s, crypt(%s, gen_salt('bf')))
                    RETURNING id
                """, (nome, usuario, senha))
                usuario_id = cursor.fetchone()[0]
                registrar_auditoria(
                    cursor,
                    session['usuario'],
                    'usuarios',
                    'criou_usuario',
                    usuario_id,
                    dados_novos={'nome': nome, 'usuario': usuario},
                )
                conn.commit()
                mensagem8 = 'Usuário cadastrado com sucesso.'
            except psycopg2.errors.UniqueViolation:
                conn.rollback()
                mensagem8 = 'Esse nome de usuário já está cadastrado.'
            except Exception:
                conn.rollback()
                app.logger.exception('Falha ao cadastrar usuário administrativo.')
                abort(500)
            finally:
                cursor.close()
                conn.close()

    return render_template(
        'novo_user.html',
        usuario=session['usuario'],
        mensagem8=mensagem8,
    )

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
    if MONTHLY_CLOSING_ENABLED:
        def fechamento_programado():
            hoje = date.today()
            mes_anterior = hoje.replace(day=1) - timedelta(days=1)
            try:
                fechar_mes(mes_anterior.year, mes_anterior.month)
                app.logger.info("Fechamento mensal concluído.")
            except Exception:
                app.logger.exception("Falha no fechamento mensal automático.")

        try:
            from apscheduler.schedulers.background import BackgroundScheduler
            from apscheduler.triggers.cron import CronTrigger

            scheduler = BackgroundScheduler(timezone=os.getenv('TIMEZONE', 'America/Bahia'))
            scheduler.add_job(
                fechamento_programado,
                trigger=CronTrigger(day=1, hour=0, minute=10),
                id='fechamento-mensal',
                replace_existing=True,
                max_instances=1,
            )
            scheduler.start()
        except Exception:
            app.logger.exception("Não foi possível iniciar o agendador mensal.")
    else:
        app.logger.warning("Fechamento mensal desativado até aprovação da política de retenção.")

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



