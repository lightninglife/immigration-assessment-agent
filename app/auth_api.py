from fastapi import APIRouter, Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials
from pydantic import BaseModel, Field
from .security import bearer, require_identity, require_role, LoginRequest, login, revoke, create_user, connect, set_user_active, security_event

router = APIRouter(prefix='/v1/auth', tags=['Authentication'])

@router.post('/login')
def authenticate(body: LoginRequest):
    return login(body)

@router.get('/me')
def me(identity=Depends(require_identity)):
    return identity

@router.post('/logout')
def logout(credentials: HTTPAuthorizationCredentials = Depends(bearer), identity=Depends(require_identity)):
    revoke(credentials)
    return {'status':'logged_out'}

class NewUser(BaseModel):
    username: str = Field(min_length=1, max_length=80)
    password: str = Field(min_length=14)
    role: str = Field(default='reviewer')

@router.post('/users', status_code=201)
def add_user(body: NewUser, identity=Depends(require_identity)):
    require_role(identity, 'admin')
    try:
        uid = create_user(
            body.username,
            body.password,
            body.role,
            tenant_id=identity['tenant_id'],
            actor_id=identity['id'],
        )
    except ValueError as e:
        from fastapi import HTTPException
        raise HTTPException(422, str(e))
    except __import__('sqlite3').IntegrityError:
        from fastapi import HTTPException
        raise HTTPException(409, 'Username already exists')
    return {'id':uid, 'username':body.username, 'role':body.role}

class ActiveUpdate(BaseModel):
    active: bool

@router.get('/users')
def list_users(identity=Depends(require_identity)):
    require_role(identity, 'admin')
    with connect() as c:
        return {'items':[dict(r) for r in c.execute('SELECT id,username,role,active FROM users WHERE tenant_id=? ORDER BY username', (identity['tenant_id'],))]}

@router.patch('/users/{user_id}/active')
def change_active(user_id: str, body: ActiveUpdate, identity=Depends(require_identity)):
    require_role(identity, 'admin')
    return set_user_active(user_id, body.active, identity['id'], identity['tenant_id'])

@router.get('/security-events')
def security_events(limit: int = 100, identity=Depends(require_identity)):
    require_role(identity, 'admin')
    if not 1 <= limit <= 500:
        raise HTTPException(422, 'limit must be 1..500')
    with connect() as c:
        return {'items':[dict(r) for r in c.execute('SELECT * FROM security_events WHERE actor_id IN (SELECT id FROM users WHERE tenant_id=?) ORDER BY id DESC LIMIT ?', (identity['tenant_id'],limit))]}
