"""Offline SQLite backup, restore, and schema inspection for local development."""
import argparse
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

SCHEMA_VERSION = 10


def database_path():
    return Path(os.environ.get('IMMIGRATION_DB_PATH', 'data/workspace.sqlite3'))


def schema_status(db=None):
    db = Path(db) if db is not None else database_path()
    if not db.is_file():
        return {'exists': False, 'path': str(db)}
    with sqlite3.connect(f'file:{db.resolve()}?mode=ro', uri=True) as c:
        return {'exists': True, 'path': str(db), 'version': c.execute('PRAGMA user_version').fetchone()[0],
                'integrity': c.execute('PRAGMA integrity_check').fetchone()[0]}


def backup(destination, source=None):
    source = Path(source) if source is not None else database_path()
    destination = Path(destination)
    if not source.is_file():
        raise ValueError(f'Source database does not exist: {source}')
    if source.resolve() == destination.resolve():
        raise ValueError('Source and destination must differ')
    if destination.exists():
        raise ValueError('Destination already exists; backups must not be overwritten')
    destination.parent.mkdir(parents=True, exist_ok=True)
    try:
        with sqlite3.connect(f'file:{source.resolve()}?mode=ro', uri=True) as src:
            with sqlite3.connect(destination) as dst:
                src.backup(dst)
                if dst.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
                    raise ValueError('Backup integrity check failed')
        try:
            os.chmod(destination, 0o600)
        except OSError:
            pass
    except Exception:
        destination.unlink(missing_ok=True)
        raise
    return destination


def restore(source, destination=None, *, confirm=False):
    if not confirm:
        raise ValueError('Restore requires explicit --confirm and a stopped API server')
    source = Path(source)
    destination = Path(destination) if destination is not None else database_path()
    if not source.is_file():
        raise ValueError('Backup not found')
    if source.resolve() == destination.resolve():
        raise ValueError('Source and destination must differ')
    if destination.exists():
        raise ValueError('Refusing to overwrite an existing database. Move it aside first.')
    destination.parent.mkdir(parents=True, exist_ok=True)
    try:
        with sqlite3.connect(f'file:{source.resolve()}?mode=ro', uri=True) as src:
            if src.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
                raise ValueError('Backup integrity check failed')
            with sqlite3.connect(destination) as dst:
                src.backup(dst)
        try:
            os.chmod(destination, 0o600)
        except OSError:
            pass
    except Exception:
        destination.unlink(missing_ok=True)
        raise
    return destination


def migrate(conn):
    """Idempotent, additive migration; never delete existing applicant records."""
    version = conn.execute('PRAGMA user_version').fetchone()[0]
    if version > SCHEMA_VERSION:
        raise RuntimeError(f'Database schema {version} is newer than supported {SCHEMA_VERSION}')
    conn.execute('''CREATE TABLE IF NOT EXISTS login_attempts (
        username_digest TEXT NOT NULL, attempted_at TEXT NOT NULL
    )''')
    conn.execute('CREATE INDEX IF NOT EXISTS idx_login_attempts ON login_attempts(username_digest, attempted_at)')
    if version < SCHEMA_VERSION:
        conn.execute(f'PRAGMA user_version={SCHEMA_VERSION}')


def cli():
    p = argparse.ArgumentParser(description='Local SQLite operations; stop the API before restore')
    sub = p.add_subparsers(dest='command', required=True)
    sub.add_parser('status')
    b = sub.add_parser('backup'); b.add_argument('destination')
    r = sub.add_parser('restore'); r.add_argument('source'); r.add_argument('--confirm', action='store_true')
    args = p.parse_args()
    if args.command == 'status':
        print(schema_status())
    elif args.command == 'backup':
        print('Backup verified:', backup(args.destination))
    else:
        print('Restored:', restore(args.source, confirm=args.confirm))

if __name__ == '__main__':
    cli()
