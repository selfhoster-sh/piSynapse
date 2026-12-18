"""Theme-scheme pins (user request 2026-12-18): single true-black dark scheme.

Light mode was removed and the dark/AMOLED split was collapsed into one
true-black (AMOLED) base palette, so glass mode can no longer render two
near-identical dark variants. These are static guards: the UI is CSS/JS only.
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
UI_CSS = ROOT / "static" / "ui.css"
UI_JS = ROOT / "static" / "ui.js"


def test_light_scheme_removed():
    css = UI_CSS.read_text(encoding="utf-8")
    js = UI_JS.read_text(encoding="utf-8")
    assert "body.theme-light" not in css
    assert "modeLight" not in js
    assert 'data-mode="light"' not in js
    # Stored 'light' must fall back to dark, not re-enable a light branch.
    assert "mode === 'light'" not in js


def test_single_true_black_scheme():
    css = UI_CSS.read_text(encoding="utf-8")
    js = UI_JS.read_text(encoding="utf-8")
    # AMOLED ramp merged into the base :root,body palette; no separate class.
    assert "--md-sys-color-surface-container-lowest:#000;" in css
    assert "--md-sys-color-surface:#000;" in css
    assert "body.amoled{" not in css
    assert "body.theme-light{" not in css
    # No mode segmented control / strings left in the settings UI.
    assert "mode-seg" not in js
    assert 'data-mode="dark"' not in js
    assert "modeLabel" not in js and "modeDark" not in js and "modeAmoled" not in js
    # Legacy callers still get a safe no-op shim that strips old scheme prefs.
    assert "function applyMode()" in js
    assert "classList.remove('theme-light', 'amoled')" in js
    assert "localStorage.removeItem('ps_mode')" in js


def test_glass_send_icon_uses_light_ink():
    css = UI_CSS.read_text(encoding="utf-8")
    glass_rule = css[css.index("body.glass-mode #send-btn:not(:disabled){"):]
    glass_rule = glass_rule[:glass_rule.index("}")]
    assert "color:var(--md-sys-color-on-surface)" in glass_rule
    stop_rule = css[css.index("body.glass-mode #send-btn.stop{"):]
    stop_rule = stop_rule[:stop_rule.index("}")]
    assert "color:var(--md-sys-color-on-error)" in stop_rule


def test_liquid_glass_l1_recipe_intact():
    css = UI_CSS.read_text(encoding="utf-8")
    assert "--glass-rim:" in css
    assert "--glass-sheen:" in css
    assert "blur(10px) saturate(180%) brightness(1.04)" in css
    # Light-only overrides must not survive.
    assert "body.theme-light.glass-mode" not in css
