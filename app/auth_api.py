from fastapi import APIRouter, Depends
from fastapi.security import HTTPAuthorizationCredentials
from pydantic import BaseModel, Field
from .security import bearer, require_identity, require_role, LoginRequest, login, revoke, create_user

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
        uid = create_user(body.username, body.password, body.role)
    except ValueError as e:
        from fastapi import HTTPException
        raise HTTPException(422, str(e))
    except __import__('sqlite3').IntegrityError:
        from fastapi import HTTPException
        raise HTTPException(409, 'Username already exists')
    return {'id':uid, 'username':body.username, 'role':body.role}
