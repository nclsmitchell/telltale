from telltale.response_code import is_error_mode, normalize_response_code


def test_a_specific_code_is_unchanged() -> None:
    assert normalize_response_code("404") == "404"


def test_a_wildcard_code_is_uppercased() -> None:
    assert normalize_response_code("5xx") == "5XX"
    assert normalize_response_code("5XX") == "5XX"


def test_default_normalizes_to_none() -> None:
    assert normalize_response_code("default") is None


def test_a_non_code_string_normalizes_to_none() -> None:
    assert normalize_response_code("ok") is None


def test_success_and_redirect_codes_are_not_error_modes() -> None:
    assert is_error_mode("200") is False
    assert is_error_mode("3XX") is False


def test_client_and_server_error_codes_are_error_modes() -> None:
    assert is_error_mode("404") is True
    assert is_error_mode("5XX") is True


def test_informational_codes_are_not_error_modes() -> None:
    assert is_error_mode("1XX") is False
