from telltale.promql import route_method_and_status_from_promql


def test_extracts_route_and_method_from_one_selector() -> None:
    route, method, _status = route_method_and_status_from_promql(
        'rate(http_requests_total{route="/todos", method="GET"}[5m]) > 0.1'
    )
    assert route == "/todos"
    assert method == "GET"


def test_a_route_value_containing_braces_is_not_truncated() -> None:
    route, _method, _status = route_method_and_status_from_promql('up{route="/users/{id}"} == 0')
    assert route == "/users/{id}"


def test_regex_matchers_do_not_produce_a_route_template() -> None:
    route, _method, _status = route_method_and_status_from_promql('up{route=~"/users/.*"} == 0')
    assert route is None


def test_no_recognized_label_names_yields_all_none() -> None:
    route, method, status = route_method_and_status_from_promql("up == 0")
    assert route is None
    assert method is None
    assert status is None


def test_first_recognized_match_wins_per_field() -> None:
    # Two selectors, both with a route label — the first one found should be used, not the
    # last, and the fields (route/method/status) are independent of each other.
    route, method, _status = route_method_and_status_from_promql(
        'a{route="/first"} + on() b{route="/second", method="POST"}'
    )
    assert route == "/first"
    assert method == "POST"


def test_an_unrecognized_label_name_is_ignored() -> None:
    route, _method, _status = route_method_and_status_from_promql(
        'up{totally_unrelated="/users/{id}"} == 0'
    )
    assert route is None


def test_an_exact_status_code_is_extracted() -> None:
    _route, _method, status = route_method_and_status_from_promql('up{code="404"} == 0')
    assert status == "404"


def test_the_two_dot_wildcard_convention_is_recognized_as_a_class() -> None:
    _route, _method, status = route_method_and_status_from_promql(
        'rate(http_requests_total{code=~"5.."}[5m]) > 0.1'
    )
    assert status == "5XX"


def test_an_arbitrary_regex_is_not_interpreted_as_a_status_class() -> None:
    _route, _method, status = route_method_and_status_from_promql('up{code=~"40[0-9]"} == 0')
    assert status is None


def test_a_non_code_shaped_status_value_normalizes_to_none() -> None:
    _route, _method, status = route_method_and_status_from_promql('up{code="ok"} == 0')
    assert status is None


def test_status_code_label_alternates_are_recognized() -> None:
    for label in ("code", "status", "status_code", "http_status"):
        _route, _method, status = route_method_and_status_from_promql(f'up{{{label}="500"}} == 0')
        assert status == "500", label
