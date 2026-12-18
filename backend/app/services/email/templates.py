"""Every email Novera sends, in one layout drawn from the app's design system.

The layout follows docs/Design.md and frontend/src/index.css: a soft stone
page, a white card with a hairline border, the product name set as a text
wordmark, display headings, a near-black pill button, and flat surfaces (no
gradients, no shadows). Mail apps ignore web fonts and block remote images
by default, so the wordmark is text, fonts fall back to Arial, and nothing
depends on an image loading.

Callers pass plain text. Everything is escaped here; ``**words**`` marks the
only emphasis allowed. Each email also has a plain-text part with the same
words and the full link.
"""
from __future__ import annotations

import html
import re
from dataclasses import dataclass
from typing import Optional, Sequence

# Design tokens (frontend/src/index.css, light theme).
CANVAS = "#ffffff"
SURFACE = "#eeece7"
INK = "#212121"
INK_MUTED = "#616161"
SUBTLE = "#93939f"
BORDER = "#d9d9dd"
PRIMARY = "#17171c"
ON_PRIMARY = "#ffffff"
LINK = "#1863dc"
DISPLAY = "'Space Grotesk', Arial, Helvetica, sans-serif"
BODY = "Inter, Arial, Helvetica, sans-serif"
MONO = "'IBM Plex Mono', Menlo, Consolas, monospace"

PRODUCT = "Novera"
_BOLD = re.compile(r"\*\*(.+?)\*\*")


@dataclass(frozen=True)
class Email:
    subject: str
    html: str
    text: str


@dataclass(frozen=True)
class Action:
    label: str
    url: str

    def __post_init__(self) -> None:
        # Links are built from FRONTEND_URL; refuse anything but a web link so
        # a bad setting can never put a script or data URL in an email.
        if not self.url.lower().startswith(("https://", "http://")):
            raise ValueError("email links must be http(s) URLs")


def _inline(text: str) -> str:
    strong = f'<strong style="font-weight:600;color:{PRIMARY};">'
    return _BOLD.sub(lambda m: f"{strong}{m.group(1)}</strong>", html.escape(text))


def _plain(text: str) -> str:
    return _BOLD.sub(r"\1", text)


def render(*, subject: str, preheader: str, eyebrow: str, heading: str, paragraphs: Sequence[str],
           action: Optional[Action] = None, facts: Sequence[str] = (), reason: str,
           greeting: Optional[str] = None) -> Email:
    """One email in the shared layout.

    ``preheader`` is the line mail apps show beside the subject; ``eyebrow``
    the small label above the heading; ``facts`` a short list in a stone
    panel (expiry, what happens next); ``reason`` why the person received it.
    """
    body = []
    if greeting:
        body.append(_paragraph(greeting))
    body += [_paragraph(p) for p in paragraphs]
    if action:
        body.append(_button(action))
        body.append(_fallback_link(action.url))
    if facts:
        body.append(_facts(facts))

    page = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="light">
<meta name="supported-color-schemes" content="light">
<title>{html.escape(subject)}</title>
</head>
<body style="margin:0;padding:0;background-color:{SURFACE};">
<div style="display:none;max-height:0;overflow:hidden;opacity:0;color:{SURFACE};">{html.escape(preheader)}</div>
<table role="presentation" width="100%" cellspacing="0" cellpadding="0" border="0" style="background-color:{SURFACE};">
<tr><td align="center" style="padding:40px 16px;">
<table role="presentation" width="100%" cellspacing="0" cellpadding="0" border="0" style="max-width:560px;">
<tr><td style="padding:0 8px 20px 8px;font-family:{DISPLAY};font-size:22px;line-height:28px;letter-spacing:-0.02em;color:{INK};">{PRODUCT}</td></tr>
<tr><td style="background-color:{CANVAS};border:1px solid {BORDER};border-radius:22px;padding:40px 40px 32px 40px;">
<p style="margin:0 0 12px 0;font-family:{MONO};font-size:12px;line-height:16px;letter-spacing:0.08em;text-transform:uppercase;color:{INK_MUTED};">{html.escape(eyebrow)}</p>
<h1 style="margin:0 0 24px 0;font-family:{DISPLAY};font-size:28px;line-height:34px;font-weight:400;letter-spacing:-0.01em;color:{PRIMARY};">{html.escape(heading)}</h1>
{"".join(body)}
</td></tr>
<tr><td style="padding:24px 8px 0 8px;font-family:{BODY};font-size:12px;line-height:18px;color:{SUBTLE};">
{html.escape(reason)}<br>This is an automated message from {PRODUCT}; replies are not read.
</td></tr>
</table>
</td></tr>
</table>
</body>
</html>
"""
    return Email(subject=subject, html=page, text=_text(heading, greeting, paragraphs, action, facts, reason))


def _paragraph(text: str) -> str:
    return (f'<p style="margin:0 0 16px 0;font-family:{BODY};font-size:16px;line-height:26px;color:{INK};">'
            f"{_inline(text)}</p>")


def _button(action: Action) -> str:
    url = html.escape(action.url, quote=True)
    # A table cell carries the colour so the pill survives clients that drop
    # padding on links; the link itself is the whole clickable area.
    return f"""<table role="presentation" cellspacing="0" cellpadding="0" border="0" style="margin:28px 0 24px 0;">
<tr><td style="background-color:{PRIMARY};border-radius:32px;">
<a href="{url}" style="display:inline-block;padding:14px 28px;font-family:{BODY};font-size:15px;line-height:20px;font-weight:500;color:{ON_PRIMARY};text-decoration:none;border-radius:32px;">{html.escape(action.label)}</a>
</td></tr>
</table>"""


def _fallback_link(url: str) -> str:
    safe = html.escape(url, quote=True)
    return (f'<p style="margin:0 0 6px 0;font-family:{BODY};font-size:13px;line-height:20px;color:{INK_MUTED};">'
            "If the button does not work, paste this link into your browser:</p>"
            f'<p style="margin:0 0 24px 0;font-family:{MONO};font-size:13px;line-height:20px;word-break:break-all;">'
            f'<a href="{safe}" style="color:{LINK};text-decoration:underline;">{html.escape(url)}</a></p>')


def _facts(facts: Sequence[str]) -> str:
    rows = "".join(
        f'<tr><td style="padding:4px 0;font-family:{BODY};font-size:14px;line-height:22px;color:{INK_MUTED};">'
        f"{_inline(fact)}</td></tr>" for fact in facts
    )
    return (f'<table role="presentation" width="100%" cellspacing="0" cellpadding="0" border="0" '
            f'style="background-color:{SURFACE};border-radius:16px;">'
            f'<tr><td style="padding:16px 20px;"><table role="presentation" width="100%" cellspacing="0" '
            f'cellpadding="0" border="0">{rows}</table></td></tr></table>')


def _text(heading: str, greeting: Optional[str], paragraphs: Sequence[str], action: Optional[Action],
          facts: Sequence[str], reason: str) -> str:
    parts = [PRODUCT, "", heading, ""]
    if greeting:
        parts += [_plain(greeting), ""]
    for paragraph in paragraphs:
        parts += [_plain(paragraph), ""]
    if action:
        parts += [f"{action.label}: {action.url}", ""]
    for fact in facts:
        parts.append(f"- {_plain(fact)}")
    if facts:
        parts.append("")
    parts += [reason, f"This is an automated message from {PRODUCT}; replies are not read."]
    return "\n".join(parts) + "\n"


# ── the emails ───────────────────────────────────────────────────────────────

def _hello(name: Optional[str]) -> Optional[str]:
    return f"Hello {name}," if name else None


def password_reset(*, name: Optional[str], link: str, minutes: int) -> Email:
    return render(
        subject=f"Reset your {PRODUCT} password",
        preheader=f"Choose a new password. The link works for {minutes} minutes.",
        eyebrow="Password reset",
        heading="Choose a new password",
        greeting=_hello(name),
        paragraphs=["We received a request to reset the password for your account. "
                    "Use the button below to choose a new one."],
        action=Action("Reset password", link),
        facts=[f"The link works for **{minutes} minutes** and can be used once.",
               "Resetting signs you out on every device.",
               "If you did not ask for this, ignore this email: your password stays the same."],
        reason="You received this because someone asked to reset the password for this email address.",
    )


def verification(*, name: Optional[str], link: str, hours: int) -> Email:
    return render(
        subject=f"Confirm your email for {PRODUCT}",
        preheader=f"Confirm this address to finish setting up your account. The link works for {hours} hours.",
        eyebrow="Confirm your email",
        heading="Confirm your email address",
        greeting=_hello(name),
        paragraphs=["Confirm that this address is yours to finish setting up your account."],
        action=Action("Confirm email", link),
        facts=[f"The link works for **{hours} hours**. You can ask for a new one from the sign-in page.",
               "If you did not create an account, ignore this email."],
        reason="You received this because this email address was used to create an account.",
    )


def invitation(*, organization: str, inviter: str, link: str, days: int) -> Email:
    return render(
        subject=f"Join {organization} on {PRODUCT}",
        preheader=f"{inviter} invited you to {organization}.",
        eyebrow="Invitation",
        heading=f"Join {organization}",
        paragraphs=[f"**{inviter}** invited you to join **{organization}** on {PRODUCT}, "
                    "where your team asks questions of its own documents."],
        action=Action("Accept invitation", link),
        facts=[f"The invitation works for **{days} days** and can be used once.",
               "Already have an account? Sign in with this email address to accept it."],
        reason="You received this because someone invited this email address to an organization.",
    )


def support_notice(*, subject: str, eyebrow: str, heading: str, paragraphs: Sequence[str],
                   action: Optional[Action] = None, facts: Sequence[str] = (), reason: str) -> Email:
    return render(subject=subject, preheader=_plain(paragraphs[0]) if paragraphs else heading, eyebrow=eyebrow,
                  heading=heading, paragraphs=paragraphs, action=action, facts=facts, reason=reason)


__all__ = ["Action", "Email", "invitation", "password_reset", "render", "support_notice", "verification"]
