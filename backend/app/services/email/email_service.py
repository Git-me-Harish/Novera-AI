"""
Email service for sending emails using SMTP.
"""
import smtplib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from typing import List, Optional
from loguru import logger

from app.core.config import settings
from app.services.email import templates
from app.services.email.templates import Email

# How long an email verification link works (auth_service sets the same).
VERIFICATION_LINK_HOURS = 24


class EmailService:
    """Service for sending emails via SMTP."""

    def __init__(self):
        self.smtp_host = settings.smtp_host
        self.smtp_port = settings.smtp_port
        self.smtp_user = settings.smtp_user
        self.smtp_password = settings.smtp_password
        self.from_email = settings.smtp_from_email
        self.from_name = settings.smtp_from_name
        self.use_tls = settings.smtp_use_tls

    def send_email(
        self,
        to_email: str,
        subject: str,
        html_content: str,
        text_content: Optional[str] = None
    ) -> bool:
        """
        Send an email.

        Args:
            to_email: Recipient email address
            subject: Email subject
            html_content: HTML content of the email
            text_content: Plain text content (optional)

        Returns:
            True if email sent successfully
        """
        try:
            msg = MIMEMultipart('alternative')
            msg['Subject'] = subject
            msg['From'] = f"{self.from_name} <{self.from_email}>"
            msg['To'] = to_email

            if text_content:
                part1 = MIMEText(text_content, 'plain')
                msg.attach(part1)

            part2 = MIMEText(html_content, 'html')
            msg.attach(part2)

            with smtplib.SMTP(self.smtp_host, self.smtp_port) as server:
                if self.use_tls:
                    server.starttls()
                
                server.login(self.smtp_user, self.smtp_password)
                server.send_message(msg)

            logger.info("Email sent")
            return True

        except Exception as e:
            logger.error(f"Failed to send email: {type(e).__name__}")
            return False

    def send(self, to_email: str, message: Email) -> bool:
        """Send one email built by app.services.email.templates."""
        return self.send_email(to_email, message.subject, message.html, message.text)

    def send_password_reset_email(self, to_email: str, reset_token: str, username: str) -> bool:
        link = f"{settings.frontend_url.rstrip('/')}/reset-password?token={reset_token}"
        return self.send(to_email, templates.password_reset(
            name=username, link=link, minutes=settings.password_reset_token_expire_minutes))

    def send_verification_email(self, to_email: str, verification_token: str, username: str) -> bool:
        link = f"{settings.frontend_url.rstrip('/')}/verify-email?token={verification_token}"
        return self.send(to_email, templates.verification(
            name=username, link=link, hours=VERIFICATION_LINK_HOURS))


email_service = EmailService()

__all__ = ['EmailService', 'email_service']