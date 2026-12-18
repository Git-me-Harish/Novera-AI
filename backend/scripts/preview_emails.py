"""Write every email Novera sends to HTML files, to look at them in a browser.

    cd backend
    ../venv/Scripts/python.exe scripts/preview_emails.py <folder>

Uses made-up names and links; sends nothing and needs no database.
"""
from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.services.email import templates  # noqa: E402

BASE = "https://novera.example"


def emails() -> dict[str, templates.Email]:
    until = datetime.now(timezone.utc) + timedelta(hours=4)
    return {
        "password-reset": templates.password_reset(name="Asha", link=f"{BASE}/reset-password?token=preview",
                                                   minutes=15),
        "verification": templates.verification(name="Asha", link=f"{BASE}/verify-email?token=preview", hours=24),
        "invitation": templates.invitation(organization="Acme Microfinance", inviter="Ravi Kumar",
                                           link=f"{BASE}/accept-invite?token=preview", days=7),
        "support-request": templates.support_notice(
            subject="Novera support asks to access Acme Microfinance",
            eyebrow="Support access request",
            heading="Novera support asks to access Acme Microfinance",
            paragraphs=["**support@novera.example** from Novera support asks for **view** access to "
                        "Acme Microfinance for 4 hours.", "Reason: Customer ticket 4821, a failing upload."],
            action=templates.Action("Review the request", f"{BASE}/admin/support"),
            facts=["Nothing is shared until an owner approves.",
                   "You choose the level and how long it lasts, and you can revoke it at any time."],
            reason="You received this because you are an owner of this organization on Novera.",
        ),
        "support-approved": templates.support_notice(
            subject="Support access to Acme Microfinance: approved",
            eyebrow="Support access",
            heading="Access to Acme Microfinance approved",
            paragraphs=[f"An owner of Acme Microfinance approved **view** access until {until:%d %b %Y %H:%M} UTC."],
            action=templates.Action("Open the platform console", f"{BASE}/platform/support"),
            reason="You received this because you asked for support access on Novera.",
        ),
    }


def main(argv: list[str]) -> int:
    folder = Path(argv[1] if len(argv) > 1 else "email-previews")
    folder.mkdir(parents=True, exist_ok=True)
    for name, email in emails().items():
        (folder / f"{name}.html").write_text(email.html, encoding="utf-8")
        (folder / f"{name}.txt").write_text(email.text, encoding="utf-8")
    print(f"Wrote {len(emails())} emails to {folder.resolve()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
