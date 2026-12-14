from pathlib import Path

from django.core.exceptions import ImproperlyConfigured
from django.test import SimpleTestCase

from .config import database_config, env_list


class EnvironmentSettingsTests(SimpleTestCase):
    def test_lists_ignore_empty_values_and_whitespace(self):
        self.assertEqual(env_list({'ORIGINS': ' , http://localhost:8000, ,'}, 'ORIGINS'), ['http://localhost:8000'])
        self.assertEqual(env_list({}, 'ORIGINS'), [])

    def test_local_sqlite_keeps_existing_file_and_atomic_locking(self):
        config = database_config({}, Path('/pilot'))
        self.assertEqual(config['NAME'], Path('/pilot/db.sqlite3'))
        self.assertEqual(config['OPTIONS']['transaction_mode'], 'IMMEDIATE')
        config = database_config({'DJANGO_DB_ENGINE': 'sqlite3', 'POSTGRES_DB': 'production', 'DJANGO_DB_PATH': '/pilot/custom.sqlite3'}, Path('/pilot'))
        self.assertEqual(config['NAME'], '/pilot/custom.sqlite3')

    def test_container_postgres_credentials(self):
        config = database_config({'POSTGRES_DB': 'inventory', 'POSTGRES_HOST': 'db', 'POSTGRES_USER': 'staff', 'POSTGRES_PASSWORD': 'test-only'}, Path('/pilot'))
        self.assertEqual(config['ENGINE'], 'django.db.backends.postgresql')
        self.assertEqual((config['NAME'], config['HOST'], config['USER']), ('inventory', 'db', 'staff'))

    def test_database_url_decodes_credentials_and_ssl_options(self):
        config = database_config({'DATABASE_URL': 'postgresql://staff:p%40ss@db:5433/inventory?sslmode=require'}, Path('/pilot'))
        self.assertEqual(config['PASSWORD'], 'p@ss')
        self.assertEqual(config['PORT'], 5433)
        self.assertEqual(config['OPTIONS'], {'sslmode': 'require'})

    def test_invalid_database_configuration_fails_clearly(self):
        for env in ({'DATABASE_URL': 'mysql://db/inventory'}, {'DJANGO_DB_ENGINE': 'postgresql'}, {'DJANGO_DB_ENGINE': 'typo'}):
            with self.subTest(env=env), self.assertRaises(ImproperlyConfigured):
                database_config(env, Path('/pilot'))
