"""Liquid Glass L2 (2026-12-18): real refraction on the composer.

An SVG displacement map, generated from the element's SDF edge profile at its
actual size, is fed to backdrop-filter:url(). Chromium/Android WebView render
it; every other engine drops the declaration and keeps the L1 frost. Static
guards (the visual effect is verified in Chromium separately).
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
UI_CSS = ROOT / "static" / "ui.css"
UI_JS = ROOT / "static" / "ui.js"


def test_css_is_supports_gated_and_falls_back_to_l1():
    css = UI_CSS.read_text(encoding="utf-8")
    assert "@supports (backdrop-filter: url(#lg-composer)) {" in css
    rule = css[css.index("@supports (backdrop-filter: url(#lg-composer)) {"):]
    rule = rule[:rule.index("\n}")]
    assert "url(#lg-composer) blur(3px) saturate(180%) brightness(1.04)" in rule
    assert "body.glass-mode #input-container.lg-on" in rule


def test_map_generation_is_size_matched_and_opaque():
    js = UI_JS.read_text(encoding="utf-8")
    assert "function _lgMap(w, h, radius, depth)" in js
    assert "img.data[o + 3] = 255" in js  # alpha trap: 0 would premultiply R/G away
    assert "feDisplacementMap" in js and 'xChannelSelector="R"' in js
    assert "new ResizeObserver" in js  # regenerate on size change only
    assert "{sel: '#input-container', id: 'lg-composer'" in js
    # Only the composer: opaque controls would hide the refraction.
    assert "'#send-btn'" not in js


def test_sync_runs_on_glass_toggle_and_is_engine_gated():
    js = UI_JS.read_text(encoding="utf-8")
    assert "try{ _lgSync(); }catch(e){}" in js
    assert "CSS.supports('backdrop-filter', 'url(#lg-probe)')" in js
