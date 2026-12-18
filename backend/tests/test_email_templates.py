"""Phase 6h.2: every email shares one design-system layout and escapes what it is given."""
import re

import pytest

from app.services.email import templates
from app.services.email.templates import Action

LINK = "https://novera.example/reset-password?token=abc&next=1"


def _all():
    return {
        "reset": templates.password_reset(name="Asha", link=LINK, minutes=15),
        "verify": templates.verification(name=None, link=LINK, hours=24),
        "invite": templates.invitation(organization="Acme", inviter="Ravi", link=LINK, days=7),
        "support": templates.support_notice(
            subject="Support access requested", eyebrow="Support access", heading="Approve support access",
            paragraphs=["**Staff** asked for access."], action=Action("Review request", LINK),
            facts=["Ends **tomorrow**."], reason="You own this organization."),
    }


@pytest.mark.parametrize("kind", ["reset", "verify", "invite", "support"])
def test_every_email_uses_the_design_system_layout(kind):
    email = _all()[kind]
    page = email.html
    assert page.startswith("<!DOCTYPE html>")
    assert ">Novera</td>" in page                       # text wordmark
    assert "<img" not in page.lower()                    # nothing depends on an image loading
    assert "gradient" not in page.lower()
    assert "box-shadow" not in page.lower()
    assert templates.PRIMARY in page and templates.SURFACE in page
    # The link appears in both parts, escaped in HTML, whole in text.
    assert LINK.replace("&", "&amp;") in page
    assert LINK in email.text
    assert "**" not in email.text and "**" not in page
    # Colours used are only design tokens.
    tokens = {templates.CANVAS, templates.SURFACE, templates.INK, templates.INK_MUTED, templates.SUBTLE,
              templates.BORDER, templates.PRIMARY, templates.ON_PRIMARY, templates.LINK}
    assert set(re.findall(r"#[0-9a-fA-F]{6}\b", page)) <= tokens


def test_text_is_escaped_and_only_bold_markup_survives():
    email = templates.invitation(organization="<script>alert(1)</script>", inviter='Eve "x" & co',
                                 link=LINK, days=7)
    assert "<script>" not in email.html
    assert "&lt;script&gt;" in email.html
    assert "Eve &quot;x&quot; &amp; co" in email.html
    assert '<strong style="font-weight:600;' in email.html
    # The plain-text part stays readable, unescaped.
    assert "Eve \"x\" & co invited you to join <script>alert(1)</script>" in email.text


def test_greeting_is_optional():
    assert "Hello Asha," in _all()["reset"].text
    assert "Hello" not in _all()["verify"].text


@pytest.mark.parametrize("url", ["javascript:alert(1)", "data:text/html,x", "/relative", ""])
def test_buttons_refuse_non_web_links(url):
    with pytest.raises(ValueError):
        Action("Open", url)


def test_expiry_is_stated():
    assert "15 minutes" in _all()["reset"].text
    assert "24 hours" in _all()["verify"].text
    assert "7 days" in _all()["invite"].text
