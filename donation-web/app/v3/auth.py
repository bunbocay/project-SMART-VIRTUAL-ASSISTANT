"""Shared auth foundation with G1 atomic server-side rate limiting (ADR10).
Scope: single-worker local demo in-memory limiter (bounded, window-expiring).
"""
import hashlib, secrets, hmac, sqlite3, getpass, os, time, threading
from collections import deque
from datetime import datetime, timezone, timedelta
from fastapi import Depends, HTTPException, APIRouter, Request
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from app.v3 import database as db
from app.v3.database import get_db
from app.v3.contracts import RegisterIn, LoginIn, UserOut, LoginOut

router = APIRouter(prefix='/api/v3/auth', tags=['G1 Authentication'])
bearer = HTTPBearer(auto_error=False)


def _positive_int_env(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None:
        return default
    try:
        val = int(raw)
        return val if val > 0 else default
    except ValueError:
        return default


RATE_LIMIT_WINDOW_SEC = _positive_int_env('F6U_AUTH_RATE_WINDOW_SEC', 60)
LOGIN_MAX_PER_USER = _positive_int_env('F6U_AUTH_LOGIN_MAX_USER', 8)
LOGIN_MAX_PER_IP = _positive_int_env('F6U_AUTH_LOGIN_MAX_IP', 60)
REGISTER_MAX_PER_IP = _positive_int_env('F6U_AUTH_REGISTER_MAX_IP', 60)
MAX_RATE_BUCKETS = 10000

_rate_lock = threading.Lock()
_rate_buckets: dict[str, deque[float]] = {}


def reset_rate_limits() -> None:
    """Clear in-memory rate limit buckets (used in tests and window resets)."""
    with _rate_lock:
        _rate_buckets.clear()


def _db_scope() -> str:
    return str(db.DB_PATH)


def _client_ip(request: Request | None) -> str:
    # Do not blindly trust X-Forwarded-For in local/untrusted setups; use direct peer host.
    if request is not None and request.client and request.client.host:
        return request.client.host
    return 'local'


def _prune_global_if_needed(now: float, window_sec: int) -> None:
    if len(_rate_buckets) < MAX_RATE_BUCKETS:
        return
    cutoff = now - window_sec
    empty_keys = []
    for k, q in _rate_buckets.items():
        while q and q[0] <= cutoff:
            q.popleft()
        if not q:
            empty_keys.append(k)
    for k in empty_keys:
        _rate_buckets.pop(k, None)
    # Hard cap fallback if still oversized
    while len(_rate_buckets) >= MAX_RATE_BUCKETS:
        _rate_buckets.pop(next(iter(_rate_buckets)))


def _reserve_attempt(bucket_key: str, limit: int, window_sec: int | None = None) -> None:
    """Atomically check and reserve an attempt slot under _rate_lock (before expensive scrypt)."""
    win = RATE_LIMIT_WINDOW_SEC if window_sec is None else window_sec
    if limit <= 0 or win <= 0:
        return
    now = time.monotonic()
    cutoff = now - win
    with _rate_lock:
        _prune_global_if_needed(now, win)
        q = _rate_buckets.get(bucket_key)
        if q is None:
            q = deque()
            _rate_buckets[bucket_key] = q
        while q and q[0] <= cutoff:
            q.popleft()
        if len(q) >= limit:
            retry_after = max(1, int(win - (now - q[0])) + 1)
            raise HTTPException(
                status_code=429,
                detail=f'Too many authentication attempts. Retry after {retry_after} seconds.',
                headers={'Retry-After': str(retry_after)},
            )
        q.append(now)


def _clear_bucket(bucket_key: str) -> None:
    with _rate_lock:
        _rate_buckets.pop(bucket_key, None)


def utc():
    return datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%S.%fZ')


def password_hash(password):
    salt = secrets.token_hex(16)
    return 'scrypt$' + salt + '$' + hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=16384, r=8, p=1, dklen=32).hex()


def verify_password(password, encoded):
    try:
        method, salt, digest = encoded.split('$')
        if method != 'scrypt':
            return False
        got = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=16384, r=8, p=1, dklen=32).hex()
        return hmac.compare_digest(got, digest)
    except (ValueError, TypeError):
        return False


def token_hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


def user_out(row):
    return UserOut(**{k: row[k] for k in ('id', 'username', 'display_name', 'role')})


def current_user(credentials: HTTPAuthorizationCredentials | None = Depends(bearer)):
    if credentials is None or len(credentials.credentials) > 256:
        raise HTTPException(401, 'Authentication required', headers={'WWW-Authenticate': 'Bearer'})
    with get_db() as c:
        row = c.execute(
            'SELECT u.* FROM users u JOIN sessions s ON s.user_id=u.id WHERE s.token_hash=? AND s.expires_at>? AND u.active=1',
            (token_hash(credentials.credentials), utc()),
        ).fetchone()
    if row is None:
        raise HTTPException(401, 'Invalid or expired session', headers={'WWW-Authenticate': 'Bearer'})
    return user_out(row)


def require_role(*roles):
    def check(user: UserOut = Depends(current_user)):
        if user.role not in roles:
            raise HTTPException(403, 'Role not permitted')
        return user
    return check


@router.post('/register', response_model=UserOut, status_code=201)
def register(payload: RegisterIn, request: Request):
    ip = _client_ip(request)
    _reserve_attempt(f'{_db_scope()}:reg:ip:{ip}', REGISTER_MAX_PER_IP)
    if not payload.display_name.strip():
        raise HTTPException(422, 'Display name required')
    encoded = password_hash(payload.password)
    try:
        with get_db(write=True) as c:
            key = c.execute(
                'INSERT INTO users(username,display_name,password_hash,role) VALUES(?,?,?,?)',
                (payload.username, payload.display_name.strip(), encoded, payload.role),
            ).lastrowid
            return user_out(c.execute('SELECT * FROM users WHERE id=?', (key,)).fetchone())
    except sqlite3.IntegrityError:
        raise HTTPException(409, 'Username already exists')


@router.post('/login', response_model=LoginOut)
def login(payload: LoginIn, request: Request):
    scope = _db_scope()
    ip = _client_ip(request)
    norm_user = payload.username.strip().lower()
    user_bucket = f'{scope}:login:user:{norm_user}'
    # Atomic admission BEFORE expensive scrypt verification (fixes R08 concurrency race)
    _reserve_attempt(f'{scope}:login:ip:{ip}', LOGIN_MAX_PER_IP)
    _reserve_attempt(user_bucket, LOGIN_MAX_PER_USER)
    with get_db() as c:
        row = c.execute('SELECT * FROM users WHERE username=? AND active=1', (payload.username,)).fetchone()
    if row is None or not verify_password(payload.password, row['password_hash']):
        raise HTTPException(401, 'Invalid credentials')
    # Successful login clears user failure bucket
    _clear_bucket(user_bucket)
    token = secrets.token_urlsafe(32)
    expires = (datetime.now(timezone.utc) + timedelta(hours=8)).strftime('%Y-%m-%dT%H:%M:%S.%fZ')
    with get_db(write=True) as c:
        c.execute('DELETE FROM sessions WHERE expires_at<=?', (utc(),))
        c.execute('INSERT INTO sessions(token_hash,user_id,expires_at) VALUES(?,?,?)', (token_hash(token), row['id'], expires))
    return LoginOut(access_token=token, user=user_out(row))


@router.get('/me', response_model=UserOut)
def me(user: UserOut = Depends(current_user)):
    return user


@router.post('/logout', status_code=204)
def logout(credentials: HTTPAuthorizationCredentials = Depends(bearer), user: UserOut = Depends(current_user)):
    with get_db(write=True) as c:
        c.execute('DELETE FROM sessions WHERE token_hash=?', (token_hash(credentials.credentials),))


def create_admin(username, display_name, password):
    # Validate via the same registration rules; public role still cannot be ADMIN.
    RegisterIn(username=username, display_name=display_name, password=password, role='DONOR')
    if not display_name.strip():
        raise ValueError('Display name required')
    with get_db(write=True) as c:
        c.execute(
            "INSERT INTO users(username,display_name,password_hash,role) VALUES(?,?,?,'ADMIN')",
            (username, display_name.strip(), password_hash(password)),
        )


if __name__ == '__main__':
    username = input('Admin username: ').strip()
    name = input('Display name: ').strip()
    p = getpass.getpass('Password (>=10 characters): ')
    if p != getpass.getpass('Repeat password: '):
        raise SystemExit('Passwords differ')
    create_admin(username, name, p)
    print('Admin created locally.')
