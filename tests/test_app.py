import os
import sys
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'agenda')))

from app import app, validar_cpf, validar_tabela


class CpfTests(unittest.TestCase):
    def test_accepts_valid_cpf(self):
        self.assertTrue(validar_cpf('529.982.247-25'))

    def test_rejects_repeated_digits(self):
        self.assertFalse(validar_cpf('111.111.111-11'))

    def test_rejects_invalid_check_digits(self):
        self.assertFalse(validar_cpf('529.982.247-24'))

    def test_rejects_short_cpf(self):
        self.assertFalse(validar_cpf('123'))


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

    def test_public_home_redirects_to_agendamento(self):
        response = self.client.get('/', follow_redirects=False)
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.location.endswith('/agendar'))

    def test_public_agendamento_does_not_require_login(self):
        response = self.client.get('/agendar')
        self.assertEqual(response.status_code, 200)
        html = response.get_data(as_text=True)
        self.assertIn('ACESSO ADMINISTRATIVO', html)

    def test_my_agendamentos_requires_valid_cpf(self):
        response = self.client.post(
            '/meus-agendamentos',
            data={'cpf': '111.111.111-11'},
        )
        self.assertEqual(response.status_code, 200)
        html = response.get_data(as_text=True)
        self.assertIn('Informe um CPF válido.', html)

    def test_public_edit_requires_authorization(self):
        response = self.client.get('/meus-agendamentos/editar/cni/1')
        self.assertEqual(response.status_code, 403)


if __name__ == '__main__':
    unittest.main()
