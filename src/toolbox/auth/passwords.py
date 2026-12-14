"""Password hashing and the rules for a new password.

Passwords are never stored or logged. What is stored is a salted scrypt hash, in one string that carries its
own settings, so the cost can be raised later without locking anyone out:

    scrypt$<N>$<r>$<p>$<salt, base64>$<hash, base64>

scrypt is in Python's standard library (hashlib), so this adds no dependency. The default cost is one of the
combinations the OWASP Password Storage Cheat Sheet lists as equal in strength: N=2**15 (32 MiB), r=8, p=3.
"""
import base64
import hashlib
import hmac
import secrets

SCHEME = 'scrypt'
SCRYPT_N = 2 ** 15
SCRYPT_R = 8
SCRYPT_P = 3
SALT_BYTES = 16
KEY_BYTES = 32
# scrypt needs about 128 * N * r bytes; hashlib refuses anything above maxmem, so leave headroom.
_MAXMEM = 128 * 1024 * 1024

MIN_LENGTH = 10
MAX_LENGTH = 128  # stops a huge "password" from being used to burn CPU on the server

# A short list of passwords that are always refused. It is not a substitute for length; it stops the obvious ones.
_COMMON = frozenset(
    {
        'password', 'password1', 'password12', 'password123', 'password1234', 'passw0rd123', 'qwertyuiop',
        'qwerty12345', 'qwerty123456', '1234567890', '12345678910', '0123456789', 'iloveyou123', 'welcome123',
        'welcome1234', 'letmein1234', 'admin12345', 'administrator', 'changeme123', 'changemenow', 'toolbox1234',
        'sdatoolbox', 'sdatoolbox1', 'sdatoolbox123', 'ehealthafrica', 'ehealth12345', 'ehealthnigeria',
    }
)


def _b64(raw: bytes) -> str:
    return base64.b64encode(raw).decode('ascii')


def _derive(password: str, salt: bytes, n: int, r: int, p: int) -> bytes:
    return hashlib.scrypt(password.encode('utf-8'), salt=salt, n=n, r=r, p=p, maxmem=_MAXMEM, dklen=KEY_BYTES)


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(SALT_BYTES)
    key = _derive(password, salt, SCRYPT_N, SCRYPT_R, SCRYPT_P)
    return f'{SCHEME}${SCRYPT_N}${SCRYPT_R}${SCRYPT_P}${_b64(salt)}${_b64(key)}'


def verify_password(password: str, stored: str) -> bool:
    """True when `password` matches the stored hash. A malformed hash is simply False, never an exception."""
    try:
        scheme, n, r, p, salt, key = stored.split('$')
        if scheme != SCHEME:
            return False
        expected = base64.b64decode(key)
        actual = _derive(password, base64.b64decode(salt), int(n), int(r), int(p))
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(actual, expected)


def needs_rehash(stored: str) -> bool:
    """True when the hash was made with weaker settings than today's, so it can be upgraded at the next sign-in."""
    try:
        scheme, n, r, p, _salt, _key = stored.split('$')
        return scheme != SCHEME or (int(n), int(r), int(p)) != (SCRYPT_N, SCRYPT_R, SCRYPT_P)
    except ValueError:
        return True


# Verified when the user is unknown, so a wrong user and a wrong password take the same time to answer.
_DUMMY_HASH = hash_password(secrets.token_urlsafe(16))


def waste_time() -> None:
    verify_password('not-the-password', _DUMMY_HASH)


def problems_with_new_password(password: str, username: str = '', name: str = '') -> list[str]:
    """Why `password` is not acceptable (empty list when it is)."""
    problems: list[str] = []
    if len(password) < MIN_LENGTH:
        problems.append(f'Use at least {MIN_LENGTH} characters.')
    if len(password) > MAX_LENGTH:
        problems.append(f'Use at most {MAX_LENGTH} characters.')
    if password.strip() != password or not password.strip():
        problems.append('Do not start or end the password with a space.')
    lowered = password.lower()
    local_part = username.split('@')[0].lower() if username else ''
    if lowered in _COMMON:
        problems.append('That password is too common.')
    if username and lowered in {username.lower(), local_part}:
        problems.append('The password must not be your user name or email address.')
    if name and lowered == name.strip().lower():
        problems.append('The password must not be your name.')
    if len(set(password)) < 5:
        problems.append('Use a mix of different characters.')
    return problems


def generate_temporary_password() -> str:
    """A random password for an administrator to hand over; the person must change it at first sign-in."""
    alphabet = 'abcdefghjkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789'
    while True:
        candidate = ''.join(secrets.choice(alphabet) for _ in range(14))
        if any(c.islower() for c in candidate) and any(c.isupper() for c in candidate) and any(c.isdigit() for c in candidate):
            return candidate
