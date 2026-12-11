import hashlib
import hmac
import secrets


password = input("Operator password (12-1024 characters): ")
confirmation = input("Confirm password: ")

if not 12 <= len(password) <= 1024:
    raise SystemExit("Password must be between 12 and 1024 characters.")
if not hmac.compare_digest(password, confirmation):
    raise SystemExit("Passwords do not match.")

iterations = 600_000
salt = secrets.token_bytes(16)
digest = hashlib.pbkdf2_hmac(
    "sha256",
    password.encode("utf-8"),
    salt,
    iterations,
    dklen=32,
)

print(f"pbkdf2_sha256${iterations}${salt.hex()}${digest.hex()}")
