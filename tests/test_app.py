import os
import sys
import unittest
import json
import io
from datetime import datetime
from unittest.mock import MagicMock, patch

os.environ.setdefault('SECRET_KEY', 'test-only-secret-key')
os.environ.setdefault('ADMIN_USERS', 'rangel23')

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'agenda')))

from app import (
    app,
    validar_cpf,
    validar_tabela,
    gerar_relatorio_mensal_pdf,
    validar_data_agendamento,
    periodo_bloqueado,
    registrar_auditoria,
    fechar_mes,
    hash_codigo_verificacao,
    validar_email,
    enviar_codigo_verificacao_email,
)
import tempfile
from pathlib import Path
from datetime import date


class CpfTests(unittest.TestCase):
    def test_accepts_valid_cpf(self):
        self.assertTrue(validar_cpf('529.982.247-25'))

    def test_rejects_repeated_digits(self):
        self.assertFalse(validar_cpf('111.111.111-11'))

    def test_rejects_invalid_check_digits(self):
        self.assertFalse(validar_cpf('529.982.247-24'))

    def test_rejects_short_cpf(self):
        self.assertFalse(validar_cpf('123'))

    def test_validates_email_address(self):
        self.assertTrue(validar_email('pessoa@example.com'))
        self.assertFalse(validar_email('email-invalido'))
        self.assertFalse(validar_email('a@b'))


class TableValidationTests(unittest.TestCase):
    def test_accepts_valid_tables(self):
        self.assertEqual(validar_tabela('cni'), 'cni')
        self.assertEqual(validar_tabela('te'), 'te')

    def test_rejects_invalid_table(self):
        with self.assertRaises(ValueError):
            validar_tabela('usuarios')


class RouteProtectionTests(unittest.TestCase):
    def setUp(self):
        app.config['TESTING'] = True
        self.client = app.test_client()

    def test_index_redirects_without_login(self):
        response = self.client.get('/index')
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.location.endswith('/login'))

    def test_audit_requires_admin(self):
        with self.client.session_transaction() as flask_session:
            flask_session['usuario'] = 'usuario_normal'

        response = self.client.get('/auditoria')
        self.assertEqual(response.status_code, 403)

    @patch('app.conectar_postgres')
    def test_login_rotates_server_side_session(self, conectar):
        app.config['WTF_CSRF_ENABLED'] = False
        cursor = MagicMock()
        cursor.fetchone.return_value = ('user-id',)
        conectar.return_value.cursor.return_value = cursor
        with self.client.session_transaction() as flask_session:
            flask_session['dato_previo'] = 'no conservar'

        old_cookie = self.client.get_cookie(app.config['SESSION_COOKIE_NAME'])
        response = self.client.post('/login', data={
            'usuario': 'atendente',
            'senha': 'senha-de-teste',
        })

        self.assertEqual(response.status_code, 302)
        new_cookie = self.client.get_cookie(app.config['SESSION_COOKIE_NAME'])
        self.assertNotEqual(old_cookie.value, new_cookie.value)
        with self.client.session_transaction() as flask_session:
            self.assertEqual(flask_session['usuario'], 'atendente')
            self.assertNotIn('dato_previo', flask_session)


class PublicReservationAccessTests(unittest.TestCase):
    def setUp(self):
        app.config['TESTING'] = True
        app.config['WTF_CSRF_ENABLED'] = False
        self.client = app.test_client()
        smtp_environment = patch.dict(os.environ, {
            'SMTP_USERNAME': 'sender@example.com',
            'SMTP_PASSWORD': 'test-app-password',
            'SMTP_HOST': 'smtp.gmail.com',
            'SMTP_PORT': '587',
        })
        smtp_environment.start()
        self.addCleanup(smtp_environment.stop)

    @patch('app.criar_codigo_verificacao', return_value='123456')
    @patch('app.enviar_codigo_verificacao_email')
    @patch('app.buscar_agendamentos_por_cpf_email')
    def test_email_verification_authorizes_only_matching_record_ids(
        self,
        buscar,
        enviar,
        _criar_codigo,
    ):
        buscar.return_value = [{
            'tabela': 'cni',
            'id': 42,
            'nome': 'Pessoa Teste',
            'numero': '0000000000',
            'data': '08/11/2027',
            'data_iso': '2027-11-08',
            'cpf': '52998224725',
            'localidade': 'sede',
        }]

        response = self.client.post('/meus-agendamentos', data={
            'acao': 'solicitar_codigo',
            'cpf': '529.982.247-25',
            'email': 'Pessoa@Example.com',
        })

        self.assertEqual(response.status_code, 200)
        buscar.assert_called_once_with('52998224725', 'pessoa@example.com')
        enviar.assert_called_once_with('pessoa@example.com', '123456')
        html = response.get_data(as_text=True)
        self.assertIn('Código enviado ao seu e-mail', html)
        self.assertNotIn('123456', html)
        with self.client.session_transaction() as flask_session:
            desafio = flask_session['email_code_challenge']
            self.assertEqual(
                desafio['autorizados'],
                [{'tabela': 'cni', 'id': 42}],
            )
            self.assertNotEqual(desafio['codigo_hash'], '123456')
            self.assertNotIn('pessoa@example.com', str(desafio))

        response = self.client.post('/meus-agendamentos', data={
            'acao': 'confirmar_codigo',
            'codigo_verificacao': '123456',
        })

        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.location.endswith('/meus-agendamentos'))
        with self.client.session_transaction() as flask_session:
            self.assertEqual(
                flask_session['agendamentos_autorizados'],
                [{'tabela': 'cni', 'id': 42}],
            )
            self.assertNotIn('email_code_challenge', flask_session)

    @patch('app.enviar_codigo_verificacao_email')
    @patch('app.buscar_agendamentos_por_cpf_email', return_value=[])
    def test_unknown_cpf_email_pair_does_not_send_code(
        self,
        _buscar,
        enviar,
    ):
        response = self.client.post('/meus-agendamentos', data={
            'acao': 'solicitar_codigo',
            'cpf': '52998224725',
            'email': 'pessoa@example.com',
        })

        self.assertEqual(response.status_code, 200)
        self.assertIn(
            'Se os dados corresponderem a um agendamento',
            response.get_data(as_text=True),
        )
        enviar.assert_not_called()
        with self.client.session_transaction() as flask_session:
            self.assertNotIn('email_code_challenge', flask_session)

    @patch('app.smtplib.SMTP')
    def test_verification_email_uses_starttls_and_gmail_sender(self, smtp_client):
        enviar_codigo_verificacao_email('pessoa@example.com', '123456')

        smtp_client.assert_called_once_with(
            'smtp.gmail.com',
            587,
            timeout=15,
        )
        servidor = smtp_client.return_value.__enter__.return_value
        servidor.starttls.assert_called_once()
        servidor.login.assert_called_once_with(
            'sender@example.com',
            'test-app-password',
        )
        mensagem = servidor.send_message.call_args.args[0]
        self.assertEqual(mensagem['To'], 'pessoa@example.com')
        self.assertIn('123456', mensagem.get_content())

    def test_expired_email_code_cannot_authorize_reservations(self):
        with self.client.session_transaction() as flask_session:
            flask_session['email_code_challenge'] = {
                'codigo_hash': hash_codigo_verificacao('123456'),
                'autorizados': [{'tabela': 'cni', 'id': 42}],
                'expira_em': 0,
                'tentativas': 0,
            }

        response = self.client.post('/meus-agendamentos', data={
            'acao': 'confirmar_codigo',
            'codigo_verificacao': '123456',
        })

        self.assertEqual(response.status_code, 200)
        self.assertIn(
            'Código inválido, expirado ou bloqueado',
            response.get_data(as_text=True),
        )
        with self.client.session_transaction() as flask_session:
            self.assertNotIn('email_code_challenge', flask_session)
            self.assertNotIn('agendamentos_autorizados', flask_session)

    def test_public_lookup_session_can_be_closed_without_logging_out_admin(self):
        with self.client.session_transaction() as flask_session:
            flask_session['usuario'] = 'atendente'
            flask_session['agendamentos_autorizados'] = [
                {'tabela': 'cni', 'id': 42},
            ]
            flask_session['email_code_challenge'] = {'codigo_hash': 'hash'}

        response = self.client.post('/meus-agendamentos/encerrar')

        self.assertEqual(response.status_code, 302)
        with self.client.session_transaction() as flask_session:
            self.assertNotIn('agendamentos_autorizados', flask_session)
            self.assertNotIn('email_code_challenge', flask_session)
            self.assertEqual(flask_session['usuario'], 'atendente')

    def test_logout_requires_post_and_clears_session(self):
        with self.client.session_transaction() as flask_session:
            flask_session['usuario'] = 'atendente'

        self.assertEqual(self.client.get('/logout').status_code, 405)
        self.assertEqual(self.client.post('/logout').status_code, 302)
        with self.client.session_transaction() as flask_session:
            self.assertNotIn('usuario', flask_session)

    @patch('app.validar_data_agendamento', return_value=None)
    @patch('app.conectar_postgres')
    def test_successful_booking_opens_one_time_printable_protocol(
        self,
        conectar,
        _validar_data,
    ):
        cursor = MagicMock()
        cursor.fetchone.side_effect = [(0,), None, (42,)]
        conectar.return_value.cursor.return_value = cursor

        booking = self.client.post('/enviar', data={
            'documento': 'cni',
            'nome': 'Pessoa Teste',
            'cpf': '529.982.247-25',
            'email': 'pessoa@example.com',
            'numero': '(77) 99999-0000',
            'dataagendamento': '2027-11-08',
            'localidade': 'sede',
        })

        self.assertEqual(booking.status_code, 302)
        self.assertTrue(booking.location.endswith('/protocolo-agendamento'))
        insert = next(
            call for call in cursor.execute.call_args_list
            if 'INSERT INTO cni' in call.args[0]
        )
        self.assertEqual(insert.args[1][3], 'pessoa@example.com')
        protocol = self.client.get(booking.location)
        self.assertEqual(protocol.status_code, 200)
        html = protocol.get_data(as_text=True)
        self.assertIn('Comprovante de agendamento', html)
        self.assertIn('CNI-000042', html)
        self.assertIn('08/11/2027', html)
        self.assertIn('código de verificação será enviado', html)
        self.assertNotIn('Código de acesso', html)
        self.assertIn('Imprimir / Salvar em PDF', html)
        self.assertIn('data-print', html)

        expired_protocol = self.client.get('/protocolo-agendamento')
        self.assertEqual(expired_protocol.status_code, 302)
        self.assertTrue(expired_protocol.location.endswith('/agendar'))


class AuditReportTests(unittest.TestCase):
    def test_audit_saves_name_snapshot_for_deleted_record(self):
        cursor = MagicMock()
        registrar_auditoria(
            cursor,
            'PUBLICO',
            'cni',
            'excluiu_publicamente',
            17,
            dados_anteriores={
                'nome': 'Maria da Silva',
                'dataagendamento': '2026-12-22',
            },
        )
        query, parametros = cursor.execute.call_args.args
        self.assertIn('dados_anteriores', query)
        self.assertEqual(
            json.loads(parametros[4]),
            {'nome': 'Maria da Silva', 'dataagendamento': '2026-12-22'},
        )

    def test_audit_report_displays_name_after_record_deletion(self):
        app.config['TESTING'] = True
        client = app.test_client()
        with client.session_transaction() as flask_session:
            flask_session['usuario'] = 'rangel'

        cursor = MagicMock()
        cursor.fetchall.return_value = [
            (
                'PUBLICO',
                'cni',
                'excluiu_publicamente',
                17,
                'Maria da Silva',
                datetime(2026, 12, 21, 12, 30),
            )
        ]
        connection = MagicMock()
        connection.cursor.return_value = cursor
        with patch.dict(os.environ, {'ADMIN_USERS': 'rangel'}):
            with patch('app.conectar_postgres', return_value=connection):
                response = client.get('/auditoria')

        self.assertEqual(response.status_code, 200)
        html = response.get_data(as_text=True)
        self.assertIn('Maria da Silva', html)
        self.assertIn('PESSOA AFETADA', html)
        self.assertIn('Excluiu publicamente', html)


class AdminPdfRouteTests(unittest.TestCase):
    def setUp(self):
        app.config['TESTING'] = True
        app.config['WTF_CSRF_ENABLED'] = False
        self.client = app.test_client()
        with self.client.session_transaction() as flask_session:
            flask_session['usuario'] = 'rangel23'

    @patch('app.construir_pdf_agendamentos', return_value=io.BytesIO(b'%PDF-test'))
    def test_pdf_generation_returns_inline_pdf_for_new_tab(self, _construir_pdf):
        response = self.client.post(
            '/gerar_pdf',
            data={'tabela': 'cni', 'dataagendamento': '2026-12-26'},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content_type, 'application/pdf')
        self.assertTrue(response.headers['Content-Disposition'].startswith('inline;'))

    def test_pdf_generation_rejects_invalid_date(self):
        response = self.client.post(
            '/gerar_pdf',
            data={'tabela': 'cni', 'dataagendamento': 'not-a-date'},
        )
        self.assertEqual(response.status_code, 400)


class AccessibilityTests(unittest.TestCase):
    def setUp(self):
        app.config['TESTING'] = True
        app.config['WTF_CSRF_ENABLED'] = False
        self.client = app.test_client()

    def test_login_has_skip_link_and_field_labels(self):
        response = self.client.get('/login')
        html = response.get_data(as_text=True)
        self.assertIn('class="skip-link"', html)
        self.assertIn('for="usuario"', html)
        self.assertIn('for="senha"', html)
        self.assertIn('autocomplete="username"', html)

    def test_index_uses_navigation_and_main_landmark(self):
        with self.client.session_transaction() as flask_session:
            flask_session['usuario'] = 'rangel23'

        response = self.client.get('/index')
        html = response.get_data(as_text=True)
        self.assertIn('<main id="conteudo-principal">', html)
        self.assertIn('<nav class="principal"', html)

    def test_public_home_offers_tutorial_or_direct_booking(self):
        response = self.client.get('/', follow_redirects=False)
        self.assertEqual(response.status_code, 200)
        html = response.get_data(as_text=True)
        self.assertIn('Ver tutorial', html)
        self.assertIn('Pular e ir para o agendamento', html)
        self.assertNotIn('Ambiente de piloto', html)

    def test_public_booking_pages_hide_pilot_notice_only(self):
        for path in ('/tutorial', '/agendar', '/meus-agendamentos'):
            response = self.client.get(path)
            self.assertEqual(response.status_code, 200)
            self.assertNotIn('Ambiente de piloto', response.get_data(as_text=True))

    def test_tutorial_is_skipped_for_logged_in_users(self):
        with self.client.session_transaction() as flask_session:
            flask_session['usuario'] = 'rangel23'

        response = self.client.get('/tutorial', follow_redirects=False)
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.location.endswith('/index'))

    def test_public_pages_have_creator_footer(self):
        response = self.client.get('/agendar')
        html = response.get_data(as_text=True)
        self.assertIn('Rangel Andrade Cunha Bertoldo', html)
        self.assertIn('Sistema de Agendamentos', html)

    def test_public_cpf_is_not_exposed_in_session_cookie(self):
        with self.client.session_transaction() as flask_session:
            flask_session['cpf_publico'] = '52998224725'

        cookie = self.client.get_cookie(app.config['SESSION_COOKIE_NAME'])
        self.assertIsNotNone(cookie)
        self.assertNotIn('52998224725', cookie.value)

    def test_public_agendamento_does_not_require_login(self):
        response = self.client.get('/agendar')
        self.assertEqual(response.status_code, 200)
        html = response.get_data(as_text=True)
        self.assertIn('ACESSO ADMINISTRATIVO', html)

    def test_my_agendamentos_requires_valid_cpf(self):
        response = self.client.post(
            '/meus-agendamentos',
            data={'cpf': '111.111.111-11', 'email': 'pessoa@example.com'},
        )
        self.assertEqual(response.status_code, 200)
        html = response.get_data(as_text=True)
        self.assertIn('CPF e um e-mail válidos', html)

    def test_public_success_message_is_green_and_above_heading(self):
        response = self.client.get('/meus-agendamentos?mensagem=Excluído')
        html = response.get_data(as_text=True)
        self.assertIn('class="flash-message flash-success"', html)
        self.assertLess(html.index('flash-success'), html.index('MEUS AGENDAMENTOS'))

    def test_admin_success_messages_are_green_and_above_heading(self):
        with self.client.session_transaction() as flask_session:
            flask_session['usuario'] = 'rangel23'

        response = self.client.get('/consultar?mensagem5=Atualizado')
        html = response.get_data(as_text=True)
        self.assertIn('class="flash-message flash-success"', html)
        self.assertLess(html.index('flash-success'), html.index('CONSULTAR AGENDAMENTOS'))

    def test_public_edit_requires_authorization(self):
        response = self.client.get('/meus-agendamentos/editar/cni/1')
        self.assertEqual(response.status_code, 403)


class MonthlyClosingTests(unittest.TestCase):
    def test_monthly_closing_stays_disabled_until_retention_is_configured(self):
        with self.assertRaisesRegex(RuntimeError, 'política de retenção'):
            fechar_mes(2026, 11)

    def test_generates_non_empty_monthly_pdf(self):
        with tempfile.TemporaryDirectory() as directory:
            os.environ['REPORT_OUTPUT_DIR'] = directory
            registros = [{
                'tabela': 'cni',
                'nome': 'Pessoa Teste',
                'cpf': '52998224725',
                'numero': '(77) 99999-0000',
                'data': '26/12/2026',
                'localidade': 'SEDE',
            }]
            caminho = gerar_relatorio_mensal_pdf(2026, 12, registros)
            arquivo = Path(caminho)
            self.assertTrue(arquivo.is_file())
            self.assertGreater(arquivo.stat().st_size, 0)
            self.assertEqual(arquivo.read_bytes()[:5], b'%PDF-')


class CalendarValidationTests(unittest.TestCase):
    def test_rejects_saturday(self):
        self.assertIn('fim de semana', validar_data_agendamento(date(2027, 11, 6)))

    def test_rejects_sunday(self):
        self.assertIn('fim de semana', validar_data_agendamento(date(2027, 11, 7)))

    def test_rejects_bahia_independence_holiday(self):
        self.assertIn('Independência da Bahia', validar_data_agendamento(date(2027, 7, 2)))

    def test_accepts_weekday_not_holiday(self):
        self.assertIsNone(validar_data_agendamento(date(2027, 11, 8)))

    def test_blocks_june_to_first_week_of_july(self):
        self.assertIsNotNone(periodo_bloqueado(date(2027, 6, 20)))
        self.assertIsNotNone(periodo_bloqueado(date(2027, 7, 7)))
        self.assertIsNone(periodo_bloqueado(date(2027, 7, 8)))

    def test_blocks_december_through_january_seventh(self):
        self.assertIsNotNone(periodo_bloqueado(date(2026, 12, 20)))
        self.assertIsNotNone(periodo_bloqueado(date(2027, 1, 7)))
        self.assertIsNone(periodo_bloqueado(date(2027, 1, 8)))


if __name__ == '__main__':
    unittest.main()
