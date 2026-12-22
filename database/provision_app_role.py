import secrets
from pathlib import Path

import psycopg2
from dotenv import dotenv_values, set_key
from psycopg2 import sql


ROOT = Path(__file__).resolve().parents[1]
ENV_FILE = ROOT / '.env'
ADMIN_ENV_FILE = ROOT / '.env.admin'
APP_ROLE = 'agenda_app'


def main():
    settings = dotenv_values(ENV_FILE)
    admin_settings = dotenv_values(ADMIN_ENV_FILE)
    admin_user = (
        admin_settings.get('DB_USER')
        or settings.get('POSTGRES_ADMIN_USER')
        or settings.get('DB_USER', 'postgres')
    )
    admin_password = (
        admin_settings.get('DB_PASSWORD')
        or settings.get('POSTGRES_ADMIN_PASSWORD')
        or settings.get('DB_PASSWORD')
    )
    admin_settings = {**settings, **admin_settings}
    if not admin_password:
        raise RuntimeError(
            'Configure POSTGRES_ADMIN_PASSWORD ou as credenciais administrativas em .env.admin.'
        )

    connection = psycopg2.connect(
        host=admin_settings.get('DB_HOST', 'localhost'),
        port=admin_settings.get('DB_PORT', '5432'),
        database=admin_settings.get('DB_NAME', 'agenda'),
        user=admin_user,
        password=admin_password,
    )
    app_password = secrets.token_urlsafe(32)

    try:
        with connection:
            with connection.cursor() as cursor:
                cursor.execute("""
                    SELECT rolsuper, rolcreaterole
                    FROM pg_roles
                    WHERE rolname = current_user
                """)
                privileges = cursor.fetchone()
                if not privileges or not any(privileges):
                    raise RuntimeError(
                        'Execute este provisionamento com uma conta administrativa do PostgreSQL.'
                    )

                cursor.execute(
                    "SELECT 1 FROM pg_roles WHERE rolname = %s",
                    (APP_ROLE,),
                )
                if not cursor.fetchone():
                    cursor.execute(
                        sql.SQL("CREATE ROLE {}").format(sql.Identifier(APP_ROLE))
                    )

                cursor.execute(sql.SQL("""
                    ALTER ROLE {}
                    WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION
                    PASSWORD {}
                """).format(
                    sql.Identifier(APP_ROLE),
                    sql.Literal(app_password),
                ))
                cursor.execute(
                    sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(
                        sql.Identifier(admin_settings.get('DB_NAME', 'agenda')),
                        sql.Identifier(APP_ROLE),
                    )
                )
                cursor.execute(sql.SQL(
                    "GRANT USAGE ON SCHEMA public TO {}"
                ).format(sql.Identifier(APP_ROLE)))
                cursor.execute(sql.SQL(
                    "REVOKE CREATE ON SCHEMA public FROM PUBLIC"
                ))
                cursor.execute(sql.SQL(
                    "REVOKE CREATE ON SCHEMA public FROM {}"
                ).format(sql.Identifier(APP_ROLE)))
                cursor.execute(sql.SQL(
                    "REVOKE ALL PRIVILEGES ON ALL TABLES IN SCHEMA public FROM {}"
                ).format(sql.Identifier(APP_ROLE)))
                cursor.execute(sql.SQL(
                    "REVOKE ALL PRIVILEGES ON ALL SEQUENCES IN SCHEMA public FROM {}"
                ).format(sql.Identifier(APP_ROLE)))
                for statement in (
                    "GRANT SELECT, INSERT ON usuarios TO {}",
                    "GRANT SELECT, INSERT, UPDATE, DELETE ON cni, te TO {}",
                    "GRANT SELECT, INSERT ON auditoria TO {}",
                    "GRANT SELECT, INSERT, UPDATE ON fechamentos_mensais TO {}",
                    "GRANT SELECT, INSERT, UPDATE, DELETE ON feriados TO {}",
                    "GRANT USAGE, SELECT, UPDATE ON ALL SEQUENCES IN SCHEMA public TO {}",
                ):
                    cursor.execute(
                        sql.SQL(statement).format(sql.Identifier(APP_ROLE))
                    )

        for key in ('DB_HOST', 'DB_PORT', 'DB_NAME'):
            if settings.get(key):
                set_key(
                    str(ADMIN_ENV_FILE),
                    key,
                    settings[key],
                    quote_mode='always',
                )
        set_key(str(ADMIN_ENV_FILE), 'DB_USER', admin_user, quote_mode='always')
        set_key(
            str(ADMIN_ENV_FILE),
            'DB_PASSWORD',
            admin_password,
            quote_mode='always',
        )
        set_key(str(ENV_FILE), 'DB_USER', APP_ROLE, quote_mode='always')
        set_key(str(ENV_FILE), 'DB_PASSWORD', app_password, quote_mode='always')
        set_key(
            str(ENV_FILE),
            'REPORT_OUTPUT_DIR',
            'agenda/instance/reports',
            quote_mode='always',
        )
        set_key(
            str(ENV_FILE),
            'SESSION_FILE_DIR',
            'agenda/instance/sessions',
            quote_mode='always',
        )
        set_key(str(ENV_FILE), 'PILOT_MODE', 'true', quote_mode='always')
        set_key(str(ENV_FILE), 'MONTHLY_CLOSING_ENABLED', 'false', quote_mode='always')
        print('Conta agenda_app limitada criada e configuração local atualizada.')
        print('Credenciais administrativas preservadas apenas no arquivo .env.admin.')
    finally:
        connection.close()


if __name__ == '__main__':
    main()
