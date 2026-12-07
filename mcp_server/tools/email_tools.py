import os, smtplib
from email.message import EmailMessage
from pathlib import Path
from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parents[2] / ".env")

def send_escalation_email(customer_question: str, customer_name: str = "Customer") -> str:
    """Email the support team when the FAQ cannot answer a question."""
    msg = EmailMessage()
    msg["Subject"] = f"[Support Escalation] Question from {customer_name}"
    msg["From"] = os.getenv("GMAIL_USER")
    msg["To"] = os.getenv("SUPPORT_EMAIL")
    msg.set_content(f"Customer: {customer_name}\n\nQuestion:\n{customer_question}")
    try:
        with smtplib.SMTP_SSL("smtp.gmail.com", 465) as smtp:
            smtp.login(os.getenv("GMAIL_USER"), os.getenv("GMAIL_APP_PASSWORD"))
            smtp.send_message(msg)
        return "Escalated to our support team. They will email you within 24 hours."
    except Exception as e:
        return f"Could not send the email: {e}"