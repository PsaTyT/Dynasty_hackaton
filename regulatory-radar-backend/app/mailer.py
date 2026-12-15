# mailer.py — otpravka pisem: SMTP ili fallback v outbox.log
import smtplib
from email.message import EmailMessage

from . import config


def mailer_nastroen() -> bool:
    return bool(config.SMTP_HOST and config.SMTP_FROM)


def otpravit_pismo(to: str, subject: str, body: str) -> bool:
    """Vernjot True, esli pismo realno otpravleno cherez SMTP."""
    if not mailer_nastroen():
        # dev-rezhim: pishem v outbox.log, chtoby bylo vidno, chto zhivo
        try:
            with open(config.BASE_DIR / "outbox.log", "a", encoding="utf-8") as f:
                f.write(f"--- {to} | {subject}\n{body}\n\n")
        except Exception:
            pass
        return False

    msg = EmailMessage()
    msg["From"] = config.SMTP_FROM
    msg["To"] = to
    msg["Subject"] = subject
    msg.set_content(body)

    try:
        with smtplib.SMTP(config.SMTP_HOST, config.SMTP_PORT, timeout=15) as server:
            if config.SMTP_TLS:
                server.starttls()
            if config.SMTP_USER:
                server.login(config.SMTP_USER, config.SMTP_PASSWORD)
            server.send_message(msg)
        return True
    except Exception:
        return False
