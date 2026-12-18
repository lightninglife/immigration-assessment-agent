import sqlite3
from pathlib import Path
import pytest
from fastapi import HTTPException
from app import operations, security

@pytest.fixture
def isolated_db(tmp_path, monkeypatch):
    db = tmp_path / 'workspace.sqlite3'
    monkeypatch.setenv('IMMIGRATION_DB_PATH', str(db))
    return db

def test_schema_migrates_and_preserves_existing_data(isolated_db):
    with sqlite3.connect(isolated_db) as c:
        c.execute('CREATE TABLE cases_old (id TEXT PRIMARY KEY)')
        c.execute("INSERT INTO cases_old VALUES('keep-me')")
    with security.connect() as c:
        assert c.execute('PRAGMA user_version').fetchone()[0] == 10
        assert c.execute("SELECT id FROM cases_old").fetchone()[0] == 'keep-me'
        assert c.execute("SELECT name FROM sqlite_master WHERE name='login_attempts'").fetchone()
    assert operations.schema_status()['integrity'] == 'ok'

def test_migration_idempotent(isolated_db):
    with security.connect() as c:
        security.init(c)
        security.init(c)
        assert c.execute('PRAGMA user_version').fetchone()[0] == 10

def test_future_schema_refused(isolated_db):
    with sqlite3.connect(isolated_db) as c:
        c.execute('PRAGMA user_version=99')
    with pytest.raises(RuntimeError, match='newer'):
        security.connect()

def test_backup_restore_round_trip(isolated_db, tmp_path):
    with security.connect() as c:
        c.execute("INSERT INTO security_events(occurred_at,event_type) VALUES('now','test')")
        c.commit()
    dest = tmp_path / 'backups' / 'copy.sqlite3'
    operations.backup(dest)
    assert operations.schema_status(dest)['integrity'] == 'ok'
    with pytest.raises(ValueError, match='already exists'):
        operations.backup(dest)
    restored = tmp_path / 'restored.sqlite3'
    with pytest.raises(ValueError, match='confirm'):
        operations.restore(dest, restored)
    operations.restore(dest, restored, confirm=True)
    with sqlite3.connect(restored) as c:
        assert c.execute("SELECT event_type FROM security_events").fetchone()[0] == 'test'
    with pytest.raises(ValueError, match='overwrite'):
        operations.restore(dest, restored, confirm=True)

def test_backup_missing_source(isolated_db, tmp_path):
    with pytest.raises(ValueError, match='does not exist'):
        operations.backup(tmp_path / 'missing.sqlite3')

def test_backup_self_refused(isolated_db):
    with security.connect():
        pass
    with pytest.raises(ValueError, match='differ'):
        operations.backup(isolated_db)

def test_failed_logins_throttled_and_logged(isolated_db):
    security.create_user('testviewer', 'long-secure-password-123', 'viewer')
    bad = security.LoginRequest(username='testviewer', password='wrong-password')
    for _ in range(5):
        with pytest.raises(HTTPException) as err:
            security.login(bad)
        assert err.value.status_code == 401
    with pytest.raises(HTTPException) as err:
        security.login(security.LoginRequest(username='testviewer', password='long-secure-password-123'))
    assert err.value.status_code == 429
    with security.connect() as c:
        assert c.execute("SELECT COUNT(*) FROM security_events WHERE event_type='login_rate_limited'").fetchone()[0] == 1

def test_successful_login_resets_failures(isolated_db):
    security.create_user('testviewer', 'long-secure-password-123', 'viewer')
    with pytest.raises(HTTPException):
        security.login(security.LoginRequest(username='testviewer', password='wrong'))
    assert security.login(security.LoginRequest(username='testviewer', password='long-secure-password-123'))['access_token']
    with security.connect() as c:
        assert c.execute('SELECT COUNT(*) FROM login_attempts').fetchone()[0] == 0

def test_status_missing_database(isolated_db):
    assert operations.schema_status()['exists'] is False
