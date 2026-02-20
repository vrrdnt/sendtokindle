"""Send files to Kindle via email."""

from __future__ import annotations

import smtplib
from email.mime.application import MIMEApplication
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from pathlib import Path

from sendtokindle.config import SMTPConfig


class SendError(Exception):
    """User-friendly email sending error."""


def send_to_kindle(
    file_path: Path,
    kindle_email: str,
    smtp_config: SMTPConfig,
) -> None:
    """Send a file to a Kindle email address via SMTP."""
    msg = MIMEMultipart()
    msg["From"] = smtp_config.username
    msg["To"] = kindle_email
    msg["Subject"] = "SendToKindle"

    msg.attach(MIMEText("Sent via sendtokindle CLI", "plain"))

    with open(file_path, "rb") as f:
        file_data = f.read()

    attachment = MIMEApplication(file_data, Name=file_path.name)
    attachment["Content-Disposition"] = f'attachment; filename="{file_path.name}"'
    msg.attach(attachment)

    try:
        with smtplib.SMTP(smtp_config.host, smtp_config.port, timeout=30) as server:
            server.ehlo()
            if smtp_config.use_tls:
                server.starttls()
                server.ehlo()
            server.login(smtp_config.username, smtp_config.password)
            server.send_message(msg)
    except smtplib.SMTPAuthenticationError:
        raise SendError(
            "SMTP authentication failed. Check your username and password.\n"
            "If using Gmail, make sure you're using an App Password."
        )
    except smtplib.SMTPConnectError:
        raise SendError(
            f"Could not connect to SMTP server {smtp_config.host}:{smtp_config.port}"
        )
    except smtplib.SMTPRecipientsRefused:
        raise SendError(
            f"Recipient '{kindle_email}' was refused by the server."
        )
    except (TimeoutError, ConnectionRefusedError, OSError) as e:
        raise SendError(f"Network error: {e}")
    except smtplib.SMTPException as e:
        raise SendError(f"SMTP error: {e}")
