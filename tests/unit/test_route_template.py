from telltale.route_template import normalize_path_template


def test_curly_brace_and_colon_params_normalize_the_same() -> None:
    assert normalize_path_template("/users/{id}") == normalize_path_template("/users/:id")


def test_multiple_params_all_normalize() -> None:
    result = normalize_path_template("/orgs/{orgId}/users/{userId}")
    assert result == "/orgs/{}/users/{}"


def test_trailing_slash_is_ignored() -> None:
    assert normalize_path_template("/users") == normalize_path_template("/users/")


def test_root_path_normalizes_to_itself() -> None:
    assert normalize_path_template("/") == "/"


def test_a_literal_path_with_no_params_is_unchanged() -> None:
    assert normalize_path_template("/healthz") == "/healthz"


def test_different_routes_do_not_normalize_the_same() -> None:
    assert normalize_path_template("/users/{id}") != normalize_path_template("/orders/{id}")


def test_a_colon_that_is_not_a_param_is_left_alone() -> None:
    # No word character immediately after ':' — not the :param convention, so it's left as-is
    # rather than guessed at.
    assert normalize_path_template("/time/12:30") == "/time/12:30"
