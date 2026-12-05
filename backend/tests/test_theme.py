"""Organization theme v2: defaults pass, unreadable themes are refused."""
import copy

import pytest
from fastapi import HTTPException

from app.api.endpoints.customization import validate_brand_settings
from app.services.branding.theme import CONTRAST_RULES, contrast, validate_theme

# docs/Design.md palette (frontend/src/theme/presets.ts must stay in sync)
LIGHT = {
    "canvas": "#ffffff", "surface": "#eeece7", "ink": "#212121", "ink_muted": "#616161",
    "border": "#d9d9dd", "primary": "#17171c", "on_primary": "#ffffff", "accent": "#ff7759", "on_accent": "#212121",
    "link": "#1863dc", "band": "#003c33", "on_band": "#ffffff", "focus": "#4c6ee6",
}
DARK = {
    "canvas": "#111114", "surface": "#1c1c21", "ink": "#f2f2f4", "ink_muted": "#b0b0bc",
    "border": "#2e2e36", "primary": "#f2f2f4", "on_primary": "#17171c", "accent": "#ff7759", "on_accent": "#17171c",
    "link": "#8fb0ff", "band": "#0b3d35", "on_band": "#ffffff", "focus": "#8ea2f2",
}


def _theme(**overrides):
    theme = {"version": 2, "colors": dict(LIGHT), "dark": {"enabled": True, "colors": dict(DARK)}}
    theme.update(overrides)
    return theme


def test_default_light_and_dark_palettes_meet_every_rule():
    for palette in (LIGHT, DARK):
        for fg, bg, minimum, _ in CONTRAST_RULES:
            assert contrast(palette[fg], palette[bg]) >= minimum, (fg, bg, palette)
    normalised = validate_theme(_theme())
    assert normalised["typography"] == {"display": "space-grotesk", "body": "inter", "mono": "ibm-plex-mono", "scale": "default"}
    assert normalised["density"] == "comfortable" and normalised["radius"] == "default"
    assert normalised["dark"]["default"] == "light"  # light is the primary theme


def test_unreadable_colours_are_refused_with_the_reason():
    bad = _theme(colors={**LIGHT, "ink_muted": "#cccccc"})
    with pytest.raises(ValueError) as exc:
        validate_theme(bad)
    assert "Secondary text on the page" in str(exc.value) and "needs 4.5:1" in str(exc.value)
    bad_dark = _theme(dark={"enabled": True, "colors": {**DARK, "on_primary": "#ffffff"}})
    with pytest.raises(ValueError, match="Dark theme: Button label"):
        validate_theme(bad_dark)


@pytest.mark.parametrize("change", [
    {"typography": {"display": "comic-sans"}},
    {"radius": "blob"},
    {"colors": {**LIGHT, "canvas": "white"}},
    {"colors": {**LIGHT, "extra": "#000000"}},
    {"sign_in": {"image_url": "https://tracker.example/pixel.png"}},
    {"sign_in": {"headline": "x" * 81}},
    {"unknown": True},
])
def test_out_of_contract_values_are_refused(change):
    with pytest.raises(ValueError):
        validate_theme(_theme(**change))


def test_sign_in_image_must_be_an_uploaded_branding_asset():
    ok = validate_theme(_theme(sign_in={"image_url": "/uploads/branding/abc_sign_in_1.png", "headline": "  Ask   anything "}))
    assert ok["sign_in"]["image_url"] == "/uploads/branding/abc_sign_in_1.png"
    assert ok["sign_in"]["headline"] == "Ask anything"


def test_endpoint_validation_normalises_or_returns_422():
    settings_ = {"theme": _theme(colors={k: v.upper() for k, v in LIGHT.items()}), "brand": {}}
    validate_brand_settings(settings_)
    assert settings_["theme"]["colors"]["canvas"] == "#ffffff"  # normalised in place
    with pytest.raises(HTTPException) as exc:
        validate_brand_settings({"theme": _theme(colors={**LIGHT, "link": "#9ec5ff"})})
    assert exc.value.status_code == 422 and "Links" in exc.value.detail


def test_dark_palette_is_optional_and_derived_client_side():
    theme = _theme(dark={"enabled": True})
    assert validate_theme(copy.deepcopy(theme))["dark"]["colors"] is None
