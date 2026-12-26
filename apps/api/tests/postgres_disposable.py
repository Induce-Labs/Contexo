"""Fail-closed connection checks for local write-capable PostgreSQL tests."""
from contextlib import contextmanager
import os
import re

import psycopg
from psycopg.conninfo import conninfo_to_dict
from psycopg.rows import dict_row
import pytest

from app.core.config import get_settings

_LOOPBACK = {'127.0.0.1', 'localhost'}
_DISPOSABLE_COMMENT = 'contexo-disposable-integration-v1'
_APP_DSN_FIELDS = ('database_url', 'database_api_url', 'database_worker_url', 'extraction_dispatcher_database_url',
                   'extraction_processor_database_url', 'extraction_events_database_url', 'derivation_database_url')


def connection_config(dsn, confirmation, application_dsns=()):
    try:
        config = conninfo_to_dict(dsn)
        port = int(config.get('port', ''))
        applications = [conninfo_to_dict(value) for value in application_dsns if value]
    except (ValueError, psycopg.Error):
        raise ValueError('Unverifiable disposable or application database connection settings') from None
    name = config.get('dbname', '')
    if (config.keys() - {'host', 'port', 'dbname', 'user', 'password'} or config.get('host') not in _LOOPBACK
            or not re.fullmatch(r'contexo_test_[a-z0-9_]+', name) or not config.get('user') or not 1 <= port <= 65535
            or confirmation != f'127.0.0.1:{port}/{name}'):
        raise ValueError('Expected an explicitly confirmed loopback disposable test database')
    for app in applications:
        host = app.get('hostaddr') or app.get('host', '')
        if app.get('service') or not host or ',' in host:
            raise ValueError('Cannot verify separation from an application database')
        if host in _LOOPBACK | {'::1'} and app.get('port', '5432') == str(port):
            raise ValueError('Disposable connection must use a separate PostgreSQL server from the application')
    return {**config, 'host': '127.0.0.1', 'hostaddr': '127.0.0.1', 'port': port,
            'sslmode': 'disable', 'connect_timeout': 5, 'options': ''}


@contextmanager
def disposable_connection(variable):
    dsn = os.environ.get(variable)
    if not dsn:
        pytest.skip(f'{variable} is unset. A seeded disposable PostgreSQL database is required.')
    if os.environ.get('PGSERVICE') or os.environ.get('PGHOSTADDR'):
        pytest.fail('Remove libpq service or host-address overrides from the test environment', pytrace=False)
    try:
        config = connection_config(dsn, os.environ.get('CONTEXO_TEST_DISPOSABLE_TARGET'),
                                   (getattr(get_settings(), field) for field in _APP_DSN_FIELDS))
    except ValueError as exc:
        pytest.fail(str(exc), pytrace=False)
    try:
        conn = psycopg.connect(**config, row_factory=dict_row)
    except psycopg.Error:
        pytest.fail('Could not connect to the explicitly configured disposable database', pytrace=False)
    try:
        conn.read_only = True
        target = conn.execute("""SELECT current_database() AS name, host(inet_server_addr()) AS address,
            inet_server_port() AS port, pg_catalog.shobj_description(oid, 'pg_database') AS marker
            FROM pg_catalog.pg_database WHERE datname = current_database()""").fetchone()
        conn.rollback()
        if target != {'name': config['dbname'], 'address': '127.0.0.1',
                      'port': config['port'], 'marker': _DISPOSABLE_COMMENT}:
            pytest.fail('The connected database lacks the verified disposable identity and database comment', pytrace=False)
        conn.read_only = False
        conn.execute('SELECT pg_advisory_xact_lock(776602110)')
        yield conn
    finally:
        conn.rollback()
        conn.close()
