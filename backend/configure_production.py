from pathlib import Path
from getpass import getpass
from secrets import token_hex
from urllib.parse import quote_plus
import re

env_file = Path(".env")
lines = env_file.read_text().splitlines()

def ask(label, default=None, secret=False):
    prompt = f"{label} [{default}]: " if default else f"{label}: "
    value = getpass(prompt) if secret else input(prompt)
    return value if value else (default or "")

print("\nMENMOZHI RETAIL - PRODUCTION CONFIGURATION\n")

db_password = ask("PostgreSQL password", secret=True)
admin_email = ask("Administrator email", "contact@menmozhi.com")
admin_password = ask("Administrator password", secret=True)
admin_name = ask("Administrator name", "System Administrator")
openai_key = ask("OpenAI API key", secret=True)
smtp_password = ask("GoDaddy email password", secret=True)

if not all([db_password, admin_email, admin_password, openai_key, smtp_password]):
    raise SystemExit("ERROR: All credentials are required.")

if len(admin_password) < 12:
    raise SystemExit("ERROR: Admin password must have at least 12 characters.")

updates = {
    "APP_ENV": "production",
    "SECRET_KEY": token_hex(32),
    "DATABASE_URL": f"postgresql+psycopg://menmozhi_user:{quote_plus(db_password)}@127.0.0.1:5432/menmozhi_retail",
    "VALKEY_URL": "redis://127.0.0.1:6379/0",
    "ADMIN_EMAIL": admin_email,
    "ADMIN_PASSWORD": admin_password,
    "ADMIN_FULL_NAME": admin_name,
    "DISPLAY_TZ": "Asia/Kolkata",
    "CORS_ORIGINS": "https://erush.in,https://www.erush.in",
    "SMTP_HOST": "smtpout.secureserver.net",
    "SMTP_PORT": "465",
    "SMTP_USER": "contact@menmozhi.com",
    "SMTP_PASSWORD": smtp_password,
    "SMTP_FROM": "contact@menmozhi.com",
    "SMTP_STARTTLS": "false",
    "SMTP_USE_SSL": "true",
    "OPENAI_API_KEY": openai_key,
    "PAYMENT_MODE": "simulation",
    "RAZORPAY_MODE": "test",
    "COD_ENABLED": "false",
}

found = set()
output = []

for line in lines:
    match = re.match(r"^([A-Z0-9_]+)=", line)
    if match and match.group(1) in updates:
        key = match.group(1)
        output.append(f"{key}={updates[key]}")
        found.add(key)
    else:
        output.append(line)

for key, value in updates.items():
    if key not in found:
        output.append(f"{key}={value}")

env_file.write_text("\n".join(output) + "\n")
env_file.chmod(0o600)

print("\nSUCCESS: Production environment configured.")
