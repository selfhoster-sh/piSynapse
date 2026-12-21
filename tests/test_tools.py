"""Tests for tool definitions and helpers."""

from tools import (
    TOOL_GROUPS,
    TOOL_NAMES,
    TOOLS,
    _as_bool,
    _safe_int,
    get_combined_tools,
    get_tools_for_group,
    parse_tool_args,
    validate_confirm_params,
)


class TestSafeInt:
    def test_valid_int(self):
        assert _safe_int("42", 0, "test") == 42
        assert _safe_int(42, 0, "test") == 42

    def test_default_on_none(self):
        assert _safe_int(None, 10, "test") == 10

    def test_raises_on_invalid(self):
        import pytest
        with pytest.raises(ValueError, match="test"):
            _safe_int("abc", 0, "test")

    def test_min_value_rejects_negative(self):
        import pytest
        with pytest.raises(ValueError, match=">= 1"):
            _safe_int(-5, 10, "limit", min_value=1)

    def test_min_value_allows_at_boundary(self):
        assert _safe_int(1, 10, "limit", min_value=1) == 1


class TestAsBool:
    def test_real_bool_passthrough(self):
        assert _as_bool(True) is True
        assert _as_bool(False) is False

    def test_string_false_is_false(self):
        assert _as_bool("false") is False
        assert _as_bool("0") is False
        assert _as_bool("no") is False
        assert _as_bool("") is False

    def test_string_true_is_true(self):
        assert _as_bool("true") is True
        assert _as_bool("1") is True
        assert _as_bool("yes") is True

    def test_unknown_value_uses_default(self):
        assert _as_bool("banana", default=False) is False
        assert _as_bool("banana", default=True) is True


class TestToolDefinitions:
    def test_all_tools_have_names(self):
        for t in TOOLS:
            assert "function" in t
            assert "name" in t["function"]

    def test_tool_names_match(self):
        defined = {t["function"]["name"] for t in TOOLS}
        assert defined == TOOL_NAMES
        assert len(TOOLS) == 24

    def test_web_search_registered_in_web_group(self):
        assert "web_search" in TOOL_NAMES
        assert "web_search" in TOOL_GROUPS["web"]
        names = {t["function"]["name"] for t in get_tools_for_group("web")}
        assert names == {"web_search", "get_datetime"}

    def test_tool_groups(self):
        for group, names in TOOL_GROUPS.items():
            for name in names:
                assert name in TOOL_NAMES, f"{name} in group {group} not in TOOL_NAMES"

    def test_get_tools_for_group(self):
        weather_tools = get_tools_for_group("weather")
        names = {t["function"]["name"] for t in weather_tools}
        assert "get_weather" in names
        assert "get_datetime" in names
        assert "create_calendar_event" not in names

    def test_get_combined_tools(self):
        combined = get_combined_tools()
        assert len(combined) > 0
        all_names = {t["function"]["name"] for t in combined}
        for names in TOOL_GROUPS.values():
            for n in names:
                assert n in all_names


class TestParseToolArgs:
    def test_dict_passthrough(self):
        assert parse_tool_args({"key": "val"}) == {"key": "val"}

    def test_json_string(self):
        assert parse_tool_args('{"key": "val"}') == {"key": "val"}

    def test_invalid_string(self):
        assert parse_tool_args("not json") == {"_parse_error": "not json"}

    def test_broken_payloads_do_not_collide(self):
        a = parse_tool_args('{"to": "a@x')
        b = parse_tool_args('{"to": "b@y')
        assert a != b  # distinct failures -> distinct dedup signatures

    def test_none(self):
        assert parse_tool_args(None) == {}


class TestValidateConfirmParams:
    def test_send_email_missing(self):
        err = validate_confirm_params("send_email", {})
        assert err is not None
        assert "to" in err

    def test_send_email_valid(self):
        err = validate_confirm_params("send_email", {"to": "a", "subject": "b", "body": "c"})
        assert err is None

    def test_unknown_tool(self):
        assert validate_confirm_params("get_weather", {}) is None


class TestWmoCondition:
    def test_condition_mapping(self):
        from weather import _wmo_condition
        assert _wmo_condition(0) == "Açık"
        assert _wmo_condition(2) == "Parçalı bulutlu"
        assert _wmo_condition(3) == "Kapalı"
        assert _wmo_condition(63) == "Yağmurlu"
        assert _wmo_condition(73) == "Karlı"
        assert _wmo_condition(95) == "Gök gürültülü"
        assert _wmo_condition(96) == "Gök gürültülü dolu"
        assert _wmo_condition(9999) == "Bilinmiyor"
        assert _wmo_condition(None) == "Bilinmiyor"

    def test_kind_mapping(self):
        from weather import _wmo_kind
        assert _wmo_kind(0) == "clear"
        assert _wmo_kind(1) == "partly"
        assert _wmo_kind(2) == "partly"
        assert _wmo_kind(3) == "cloud"
        assert _wmo_kind(45) == "fog"
        assert _wmo_kind(53) == "drizzle"
        assert _wmo_kind(63) == "rain"
        assert _wmo_kind(81) == "rain"
        assert _wmo_kind(73) == "snow"
        assert _wmo_kind(96) == "storm"
        assert _wmo_kind(9999) == "unknown"
        assert _wmo_kind(None) == "unknown"
