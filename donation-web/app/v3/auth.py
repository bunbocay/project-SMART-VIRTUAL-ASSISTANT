"""Minimal shared auth foundation (G1 extends UI, rate limiting, deployment security)."""
import hashlib, secrets, hmac, sqlite3, getpass
from datetime import datetime, timezone, timedelta
from fastapi import Depends, HTTPException, APIRouter
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from app.v3.database import get_db
from app.v3.contracts import RegisterIn, LoginIn, UserOut, LoginOut
router=APIRouter(prefix='/api/v3/auth',tags=['G1 Authentication'])
bearer=HTTPBearer(auto_error=False)
def utc(): return datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%S.%fZ')
def password_hash(password):
    salt=secrets.token_hex(16)
    return 'scrypt$'+salt+'$'+hashlib.scrypt(password.encode(),salt=bytes.fromhex(salt),n=16384,r=8,p=1,dklen=32).hex()
def verify_password(password,encoded):
    try:
        method,salt,digest=encoded.split('$')
        if method!='scrypt': return False
        got=hashlib.scrypt(password.encode(),salt=bytes.fromhex(salt),n=16384,r=8,p=1,dklen=32).hex()
        return hmac.compare_digest(got,digest)
    except (ValueError,TypeError): return False
def token_hash(token): return hashlib.sha256(token.encode()).hexdigest()
def user_out(row): return UserOut(**{k:row[k] for k in ('id','username','display_name','role')})
def current_user(credentials:HTTPAuthorizationCredentials|None=Depends(bearer)):
    if credentials is None or len(credentials.credentials)>256: raise HTTPException(401,'Authentication required',headers={'WWW-Authenticate':'Bearer'})
    with get_db() as c:
        row=c.execute('SELECT u.* FROM users u JOIN sessions s ON s.user_id=u.id WHERE s.token_hash=? AND s.expires_at>? AND u.active=1',(token_hash(credentials.credentials),utc())).fetchone()
    if row is None: raise HTTPException(401,'Invalid or expired session',headers={'WWW-Authenticate':'Bearer'})
    return user_out(row)
def require_role(*roles):
    def check(user:UserOut=Depends(current_user)):
        if user.role not in roles: raise HTTPException(403,'Role not permitted')
        return user
    return check
@router.post('/register',response_model=UserOut,status_code=201)
def register(payload:RegisterIn):
    if not payload.display_name.strip(): raise HTTPException(422,'Display name required')
    encoded=password_hash(payload.password)
    try:
        with get_db(write=True) as c:
            key=c.execute('INSERT INTO users(username,display_name,password_hash,role) VALUES(?,?,?,?)',(payload.username,payload.display_name.strip(),encoded,payload.role)).lastrowid
            return user_out(c.execute('SELECT * FROM users WHERE id=?',(key,)).fetchone())
    except sqlite3.IntegrityError: raise HTTPException(409,'Username already exists')
@router.post('/login',response_model=LoginOut)
def login(payload:LoginIn):
    with get_db() as c: row=c.execute('SELECT * FROM users WHERE username=? AND active=1',(payload.username,)).fetchone()
    if row is None or not verify_password(payload.password,row['password_hash']): raise HTTPException(401,'Invalid credentials')
    token=secrets.token_urlsafe(32)
    expires=(datetime.now(timezone.utc)+timedelta(hours=8)).strftime('%Y-%m-%dT%H:%M:%S.%fZ')
    with get_db(write=True) as c:
        c.execute('DELETE FROM sessions WHERE expires_at<=?',(utc(),))
        c.execute('INSERT INTO sessions(token_hash,user_id,expires_at) VALUES(?,?,?)',(token_hash(token),row['id'],expires))
    return LoginOut(access_token=token,user=user_out(row))
@router.get('/me',response_model=UserOut)
def me(user:UserOut=Depends(current_user)): return user
@router.post('/logout',status_code=204)
def logout(credentials:HTTPAuthorizationCredentials=Depends(bearer), user:UserOut=Depends(current_user)):
    with get_db(write=True) as c: c.execute('DELETE FROM sessions WHERE token_hash=?',(token_hash(credentials.credentials),))

def create_admin(username,display_name,password):
    # Validate via the same registration rules; public role still cannot be ADMIN.
    RegisterIn(username=username,display_name=display_name,password=password,role='DONOR')
    if not display_name.strip(): raise ValueError('Display name required')
    with get_db(write=True) as c: c.execute("INSERT INTO users(username,display_name,password_hash,role) VALUES(?,?,?,'ADMIN')",(username,display_name.strip(),password_hash(password)))
if __name__=='__main__':
    username=input('Admin username: ').strip(); name=input('Display name: ').strip()
    p=getpass.getpass('Password (>=10 characters): ')
    if p!=getpass.getpass('Repeat password: '): raise SystemExit('Passwords differ')
    create_admin(username,name,p); print('Admin created locally.')
