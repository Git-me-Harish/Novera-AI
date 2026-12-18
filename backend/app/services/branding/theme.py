"""Organization theme (custom_settings.theme, version 2).

Organizations can change every colour role, fonts (from a curated, self-
hosted list), corner shape, density, the sign-in page and whether members may
switch to a dark theme. What they cannot do is make the product unreadable:
every text/background pair a member will see is checked against WCAG AA here,
so a hand-written API request is held to the same rules as the editor (which
offers one-click fixes before saving).

Semantic status colours (error, success, warning) are not themeable: their
meaning must not change between organizations.
"""
from __future__ import annotations

import re
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

HEX = re.compile(r"^#[0-9a-fA-F]{6}$")

DISPLAY_FONTS = ("space-grotesk", "inter", "manrope", "sora", "dm-sans", "ibm-plex-sans", "fraunces", "playfair-display")
BODY_FONTS = ("inter", "ibm-plex-sans", "dm-sans", "manrope", "source-sans-3", "nunito-sans", "space-grotesk")
MONO_FONTS = ("ibm-plex-mono", "jetbrains-mono", "space-mono", "roboto-mono")

# (foreground, background, minimum ratio, what the member sees)
CONTRAST_RULES: tuple[tuple[str, str, float, str], ...] = (
    ("ink", "canvas", 4.5, "Text on the page"),
    ("ink", "surface", 4.5, "Text on cards"),
    ("ink_muted", "canvas", 4.5, "Secondary text on the page"),
    ("ink_muted", "surface", 4.5, "Secondary text on cards"),
    ("on_primary", "primary", 4.5, "Button label"),
    ("primary", "canvas", 3.0, "Button against the page"),
    ("link", "canvas", 4.5, "Links"),
    ("on_accent", "accent", 4.5, "Text on accent chips"),
    ("on_band", "band", 4.5, "Text on feature bands"),
    ("focus", "canvas", 3.0, "Keyboard focus ring"),
)


def _luminance(hex_color: str) -> float:
    def channel(c: int) -> float:
        v = c / 255
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4

    r, g, b = (int(hex_color[i:i + 2], 16) for i in (1, 3, 5))
    return 0.2126 * channel(r) + 0.7152 * channel(g) + 0.0722 * channel(b)


def contrast(a: str, b: str) -> float:
    la, lb = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


class Palette(BaseModel):
    model_config = ConfigDict(extra="forbid")

    canvas: str
    surface: str
    ink: str
    ink_muted: str
    border: str
    primary: str
    on_primary: str
    accent: str
    on_accent: str
    link: str
    band: str
    on_band: str
    focus: str

    @field_validator("*")
    @classmethod
    def _hex(cls, value: str) -> str:
        if not isinstance(value, str) or not HEX.match(value):
            raise ValueError("must be a colour like #1a2b3c")
        return value.lower()

    def contrast_failures(self, label: str) -> list[str]:
        failures = []
        for fg, bg, minimum, what in CONTRAST_RULES:
            ratio = contrast(getattr(self, fg), getattr(self, bg))
            if ratio < minimum:
                failures.append(f"{label}: {what} is {ratio:.2f}:1, needs {minimum}:1 ({fg} on {bg})")
        return failures


class Typography(BaseModel):
    model_config = ConfigDict(extra="forbid")

    display: Literal[DISPLAY_FONTS] = "space-grotesk"  # type: ignore[valid-type]
    body: Literal[BODY_FONTS] = "inter"  # type: ignore[valid-type]
    mono: Literal[MONO_FONTS] = "ibm-plex-mono"  # type: ignore[valid-type]
    scale: Literal["compact", "default", "large"] = "default"


class DarkMode(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Light is the product's primary theme; an organization may let members
    # switch to dark. "system" follows each member's OS when enabled.
    enabled: bool = False
    default: Literal["light", "system"] = "light"
    colors: Optional[Palette] = None  # None: derived from the light palette


class SignIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    headline: str = Field(default="", max_length=80)
    subheadline: str = Field(default="", max_length=200)
    layout: Literal["split", "centered"] = "split"
    panel: Literal["band", "image", "plain"] = "band"
    image_url: Optional[str] = Field(default=None, max_length=300)

    @field_validator("headline", "subheadline")
    @classmethod
    def _text(cls, value: str) -> str:
        return " ".join((value or "").split())

    @field_validator("image_url")
    @classmethod
    def _own_asset(cls, value: Optional[str]) -> Optional[str]:
        # Only images uploaded to this server: an arbitrary URL would let a
        # theme load third-party content on every member's sign-in page.
        from app.services.storage import BRANDING_URL

        if value and not BRANDING_URL.match(value):
            raise ValueError("must be an image uploaded through the branding page")
        return value or None


class Theme(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: Literal[2] = 2
    preset: Optional[str] = Field(default=None, max_length=40)
    colors: Palette
    typography: Typography = Typography()
    radius: Literal["sharp", "default", "round"] = "default"
    density: Literal["compact", "comfortable", "spacious"] = "comfortable"
    dark: DarkMode = DarkMode()
    sign_in: SignIn = SignIn()

    @model_validator(mode="after")
    def _readable(self) -> "Theme":
        failures = self.colors.contrast_failures("Light theme")
        if self.dark.colors is not None:
            failures += self.dark.colors.contrast_failures("Dark theme")
        if failures:
            raise ValueError("; ".join(failures))
        return self


def validate_theme(raw: dict) -> dict:
    """Validated, normalised theme JSON, or ValueError with readable reasons."""
    return Theme.model_validate(raw).model_dump(mode="json")
