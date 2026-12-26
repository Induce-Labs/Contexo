import pytest

from postgres_disposable import connection_config, disposable_connection


_TARGET = 'postgresql://tester@127.0.0.1:55436/contexo_test_readiness'
_CONFIRM = '127.0.0.1:55436/contexo_test_readiness'


@pytest.mark.parametrize(('dsn', 'confirmation', 'application'), [
    (_TARGET, None, ()),
    (_TARGET.replace('127.0.0.1', 'app.example.org'), _CONFIRM, ()),
    (_TARGET + '?hostaddr=192.0.2.10', _CONFIRM, ()),
    (_TARGET + '?service=other', _CONFIRM, ()),
    (_TARGET.replace('contexo_test_readiness', 'app_db'), '127.0.0.1:55436/app_db', ()),
    (_TARGET, _CONFIRM, ('postgresql://app@localhost:55436/app_db',)),
    (_TARGET, _CONFIRM, ('service=application',)),
])
def test_rejects_unverified_or_application_targets(dsn, confirmation, application):
    with pytest.raises(ValueError):
        connection_config(dsn, confirmation, application)


def test_pins_verified_target_to_ipv4_loopback():
    config = connection_config(_TARGET.replace('127.0.0.1', 'localhost'), _CONFIRM,
                               ('postgresql://app@127.0.0.1:5432/app_db',))
    assert (config['host'], config['hostaddr'], config['port'], config['dbname']) == (
        '127.0.0.1', '127.0.0.1', 55436, 'contexo_test_readiness')


def test_server_identity_fails_before_a_writable_transaction(monkeypatch):
    monkeypatch.setenv('CONTEXO_TEST_NORMALIZED_DATABASE', _TARGET)
    monkeypatch.setenv('CONTEXO_TEST_DISPOSABLE_TARGET', _CONFIRM)
    monkeypatch.delenv('PGSERVICE', raising=False)
    monkeypatch.delenv('PGHOSTADDR', raising=False)

    class UnmarkedDatabase:
        read_only = None

        def execute(self, sql):
            assert self.read_only is True and 'pg_catalog.pg_database' in sql
            return self

        def fetchone(self):
            return {'name': 'contexo_test_readiness', 'address': '127.0.0.1', 'port': 55436, 'marker': None}

        def rollback(self):
            pass

        def close(self):
            pass

    monkeypatch.setattr('postgres_disposable.psycopg.connect', lambda **kwargs: UnmarkedDatabase())
    with pytest.raises(pytest.fail.Exception, match='disposable identity'):
        with disposable_connection('CONTEXO_TEST_NORMALIZED_DATABASE'):
            raise AssertionError('Database that failed verification was yielded')
