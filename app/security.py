"""Local prototype authentication. TLS, backups and independent review required for production."""
import argparse
import hashlib
import hmac
import os
import secrets
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from .operations import migrate
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field

bearer = HTTPBearer(auto_error=False)
ROLES = {'admin', 'reviewer', 'viewer'}
DEFAULT_TENANT = 'legacy-default'  # Existing records remain in one isolated tenant

def utcnow():
    return datetime.now(timezone.utc)

def path():
    return Path(os.environ.get('IMMIGRATION_DB_PATH', 'data/workspace.sqlite3'))

def init(conn):
    conn.execute('''CREATE TABLE IF NOT EXISTS users (id TEXT PRIMARY KEY, username TEXT NOT NULL UNIQUE, salt TEXT NOT NULL, password_hash TEXT NOT NULL, role TEXT NOT NULL, active INTEGER NOT NULL DEFAULT 1)''')
    conn.execute('''CREATE TABLE IF NOT EXISTS security_events (id INTEGER PRIMARY KEY AUTOINCREMENT, occurred_at TEXT NOT NULL, actor_id TEXT, event_type TEXT NOT NULL, target_id TEXT, details TEXT NOT NULL DEFAULT '')''')
    conn.execute('''CREATE TABLE IF NOT EXISTS case_grants (case_id TEXT NOT NULL, user_id TEXT NOT NULL REFERENCES users(id), PRIMARY KEY(case_id,user_id))''')
    conn.execute('''CREATE TABLE IF NOT EXISTS sessions (token_hash TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id), expires_at TEXT NOT NULL, revoked INTEGER NOT NULL DEFAULT 0)''')
    migrate(conn)
    conn.execute("CREATE TABLE IF NOT EXISTS tenants (id TEXT PRIMARY KEY, name TEXT NOT NULL)")
    if not conn.execute("SELECT 1 FROM tenants WHERE id=?", (DEFAULT_TENANT,)).fetchone():
        conn.execute("INSERT INTO tenants(id,name) VALUES(?,?)", (DEFAULT_TENANT, 'Legacy development workspace'))
    cols = {r[1] for r in conn.execute('PRAGMA table_info(users)')}
    if 'tenant_id' not in cols:
        conn.execute('ALTER TABLE users ADD COLUMN tenant_id TEXT')
    if conn.execute('SELECT 1 FROM users WHERE tenant_id IS NULL LIMIT 1').fetchone():
        conn.execute('UPDATE users SET tenant_id=? WHERE tenant_id IS NULL', (DEFAULT_TENANT,))
    conn.execute('CREATE INDEX IF NOT EXISTS idx_users_tenant ON users(tenant_id)')

def connect():
    p = path()
    p.parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(p, timeout=10)
    c.row_factory = sqlite3.Row
    c.execute('PRAGMA foreign_keys=ON')
    init(c)
    return c

def password_hash(password, salt):
    return hashlib.pbkdf2_hmac('sha256', password.encode(), bytes.fromhex(salt), 600_000).hex()

def create_user(username, password, role='reviewer', *, bootstrap=False, tenant_id=DEFAULT_TENANT, actor_id=None):
    if role not in ROLES or len(password) < 14 or len(password) > 1024 or not username or len(username) > 80:
        raise ValueError('Valid username, role and password of at least 14 characters required')
    from uuid import uuid4
    with connect() as c:
        if bootstrap and c.execute('SELECT 1 FROM users LIMIT 1').fetchone():
            raise ValueError('Bootstrap allowed only when no users exist')
        if not c.execute('SELECT 1 FROM tenants WHERE id=?', (tenant_id,)).fetchone():
            raise ValueError('Tenant not found')
        salt = secrets.token_hex(16)
        uid = str(uuid4())
        c.execute('INSERT INTO users(id,username,salt,password_hash,role,tenant_id) VALUES(?,?,?,?,?,?)', (uid, username, salt, password_hash(password, salt), role, tenant_id))
        if actor_id is not None:
            security_event(c, 'user_created', actor_id, uid, role)
        c.commit()
        return uid

class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=80)
    password: str = Field(min_length=1)

def security_event(conn, kind, actor=None, target=None, details=''):
    conn.execute('INSERT INTO security_events(occurred_at,actor_id,event_type,target_id,details) VALUES(?,?,?,?,?)',
                 (utcnow().isoformat(), actor, kind, target, details))

def set_user_active(user_id, active, actor, tenant_id=DEFAULT_TENANT):
    with connect() as c:
        user = c.execute('SELECT id,role,active FROM users WHERE id=? AND tenant_id=?', (user_id,tenant_id)).fetchone()
        if not user:
            raise HTTPException(404, 'User not found')
        if not active and user_id == actor:
            raise HTTPException(409, 'Cannot disable own account')
        if not active and user['role'] == 'admin' and user['active']:
            count = c.execute("SELECT COUNT(*) FROM users WHERE role='admin' AND active=1 AND tenant_id=?", (tenant_id,)).fetchone()[0]
            if count <= 1:
                raise HTTPException(409, 'Cannot disable last active administrator')
        c.execute('UPDATE users SET active=? WHERE id=?', (int(active),user_id))
        if not active:
            c.execute('UPDATE sessions SET revoked=1 WHERE user_id=?', (user_id,))
        security_event(c, 'user_enabled' if active else 'user_disabled', actor, user_id)
        c.commit()
        return {'id':user_id,'active':active}

def login(body: LoginRequest):
    with connect() as c:
        # Serialize rate-limit checks and attempt updates across SQLite
        # connections before reading the failed-attempt count.
        c.execute('BEGIN IMMEDIATE')

        # Per-username throttling; shared by all API workers through SQLite.
        # This is a local prototype safeguard, not IP-aware edge rate limiting.
        key = hashlib.sha256(body.username.strip().casefold().encode()).hexdigest()
        cutoff = (utcnow() - timedelta(minutes=15)).isoformat()
        c.execute('DELETE FROM login_attempts WHERE attempted_at < ?', (cutoff,))
        count = c.execute('SELECT COUNT(*) FROM login_attempts WHERE username_digest=? AND attempted_at>=?', (key, cutoff)).fetchone()[0]
        if count >= 5:
            security_event(c, 'login_rate_limited', None, None)
            c.commit()
            raise HTTPException(429, 'Too many login attempts; try again later', headers={'Retry-After':'900'})
        u = c.execute('SELECT * FROM users WHERE username=?', (body.username,)).fetchone()
        # Always perform expensive verification to reduce account enumeration timing.
        salt = u['salt'] if u else '00' * 16
        expected = u['password_hash'] if u else '00' * 32
        ok = hmac.compare_digest(password_hash(body.password, salt), expected)
        if not u or not u['active'] or not ok:
            c.execute('INSERT INTO login_attempts(username_digest,attempted_at) VALUES(?,?)', (key, utcnow().isoformat()))
            security_event(c, 'login_failed', u['id'] if u else None, None)
            c.commit()
            raise HTTPException(401, 'Invalid credentials', headers={'WWW-Authenticate':'Bearer'})
        c.execute('DELETE FROM login_attempts WHERE username_digest=?', (key,))
        token = secrets.token_urlsafe(48)
        expiry = utcnow() + timedelta(hours=8)
        c.execute('INSERT INTO sessions VALUES(?,?,?,0)', (hashlib.sha256(token.encode()).hexdigest(), u['id'], expiry.isoformat()))
        security_event(c, 'login_succeeded', u['id'], u['id'])
        c.commit()
        return {'access_token':token, 'token_type':'bearer', 'expires_at':expiry.isoformat()}

def require_identity(credentials: HTTPAuthorizationCredentials | None = Depends(bearer)):
    if not credentials or credentials.scheme.lower() != 'bearer':
        raise HTTPException(401, 'Authentication required', headers={'WWW-Authenticate':'Bearer'})
    digest = hashlib.sha256(credentials.credentials.encode()).hexdigest()
    with connect() as c:
        row = c.execute('''SELECT u.id,u.username,u.role,u.tenant_id,u.active,s.expires_at,s.revoked FROM sessions s JOIN users u ON u.id=s.user_id WHERE s.token_hash=?''', (digest,)).fetchone()
    if not row or not row['active'] or row['revoked'] or datetime.fromisoformat(row['expires_at']) <= utcnow():
        raise HTTPException(401, 'Invalid or expired token', headers={'WWW-Authenticate':'Bearer'})
    return {'id':row['id'], 'username':row['username'], 'role':row['role'], 'tenant_id':row['tenant_id']}

def require_role(identity, *roles):
    if identity['role'] not in roles:
        raise HTTPException(403, 'Insufficient permissions')

def revoke(credentials):
    digest = hashlib.sha256(credentials.credentials.encode()).hexdigest()
    with connect() as c:
        c.execute('UPDATE sessions SET revoked=1 WHERE token_hash=?', (digest,))
        security_event(c, 'logout', None, None)
        c.commit()

def provision_tenant(name, username, password):
    """Offline tenant provisioning; never called from a tenant's API."""
    from uuid import uuid4
    tenant_id = str(uuid4())
    with connect() as c:
        c.execute('INSERT INTO tenants(id,name) VALUES(?,?)', (tenant_id,name))
        c.commit()
    try:
        uid = create_user(username, password, 'admin', tenant_id=tenant_id)
    except Exception:
        with connect() as c:
            c.execute('DELETE FROM tenants WHERE id=?', (tenant_id,))
            c.commit()
        raise
    return tenant_id, uid

def cli():
    parser = argparse.ArgumentParser(description='Create initial local administrator; password read from prompt')
    parser.add_argument('command', choices=['bootstrap-admin', 'create-tenant'])
    parser.add_argument('--tenant-name', default=None)
    parser.add_argument('--username', default='admin')
    args = parser.parse_args()
    import getpass
    pw = getpass.getpass('New administrator password (14+ characters): ')
    if pw != getpass.getpass('Confirm password: '):
        raise SystemExit('Passwords do not match')
    if args.command == 'create-tenant':
        if not args.tenant_name:
            raise SystemExit('--tenant-name required')
        tid, _ = provision_tenant(args.tenant_name, args.username, pw)
        print('Tenant created:', tid)
    else:
        create_user(args.username, pw, 'admin', bootstrap=True)
        print('Administrator created')

if __name__ == '__main__':
    cli()
