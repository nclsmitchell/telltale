from pathlib import Path

from telltale.models import HttpMethod
from telltale.openapi import parse_openapi


def write(tmp_path: Path, name: str, content: str) -> Path:
    path = tmp_path / name
    path.write_text(content)
    return path


def test_parses_a_basic_yaml_spec(tmp_path: Path) -> None:
    path = write(
        tmp_path,
        "openapi.yaml",
        """
        openapi: 3.1.0
        paths:
          /users/{id}:
            get:
              operationId: getUser
              responses:
                "200":
                  description: ok
                "404":
                  description: not found
        """,
    )

    route_set = parse_openapi(path)

    assert len(route_set.routes) == 1
    route = route_set.routes[0]
    assert route.path_template == "/users/{id}"
    assert route.method == HttpMethod.GET
    assert route.operation_id == "getUser"
    assert set(route.response_codes) == {"200", "404"}
    assert route.source_line == 6


def test_parses_a_json_spec_with_real_line_numbers(tmp_path: Path) -> None:
    path = write(
        tmp_path,
        "openapi.json",
        """{
  "openapi": "3.1.0",
  "paths": {
    "/users": {
      "post": {
        "operationId": "createUser",
        "responses": {"201": {"description": "created"}}
      }
    }
  }
}
""",
    )

    route_set = parse_openapi(path)

    assert len(route_set.routes) == 1
    assert route_set.routes[0].method == HttpMethod.POST
    assert route_set.routes[0].source_line == 5


def test_multiple_methods_on_one_path_produce_multiple_routes(tmp_path: Path) -> None:
    path = write(
        tmp_path,
        "openapi.yaml",
        """
        paths:
          /items:
            get:
              responses: {"200": {}}
            post:
              responses: {"201": {}}
        """,
    )

    route_set = parse_openapi(path)

    methods = {r.method for r in route_set.routes}
    assert methods == {HttpMethod.GET, HttpMethod.POST}


def test_response_codes_include_ranges_and_default(tmp_path: Path) -> None:
    path = write(
        tmp_path,
        "openapi.yaml",
        """
        paths:
          /items:
            get:
              responses:
                "200": {}
                "5XX": {}
                default: {}
        """,
    )

    route_set = parse_openapi(path)

    assert set(route_set.routes[0].response_codes) == {"200", "5XX", "default"}


def test_response_code_is_read_even_when_its_value_is_a_ref(tmp_path: Path) -> None:
    # The response CODE is always a literal dict key — resolving the $ref'd value isn't needed
    # to know the code exists, only to know what the value contains, which this parser doesn't
    # care about (specs/telltale.md's error-mode dimension is Slice 3, not Slice 1).
    path = write(
        tmp_path,
        "openapi.yaml",
        """
        components:
          responses:
            NotFound:
              description: not found
        paths:
          /items/{id}:
            get:
              responses:
                "404":
                  $ref: "#/components/responses/NotFound"
        """,
    )

    route_set = parse_openapi(path)

    assert route_set.routes[0].response_codes == ("404",)


def test_a_path_item_ref_is_resolved_locally(tmp_path: Path) -> None:
    path = write(
        tmp_path,
        "openapi.yaml",
        """
        components:
          pathItems:
            Pets:
              get:
                responses: {"200": {}}
        paths:
          /pets:
            $ref: "#/components/pathItems/Pets"
        """,
    )

    route_set = parse_openapi(path)

    assert len(route_set.routes) == 1
    assert route_set.routes[0].path_template == "/pets"
    assert route_set.routes[0].method == HttpMethod.GET


def test_an_unresolvable_external_ref_is_skipped_not_a_crash(tmp_path: Path) -> None:
    path = write(
        tmp_path,
        "openapi.yaml",
        """
        paths:
          /pets:
            $ref: "shared.yaml#/PetsPath"
          /items:
            get:
              responses: {"200": {}}
        """,
    )

    route_set = parse_openapi(path)

    assert len(route_set.routes) == 1
    assert route_set.routes[0].path_template == "/items"


def test_a_document_with_no_paths_key_returns_an_empty_routeset(tmp_path: Path) -> None:
    path = write(tmp_path, "openapi.yaml", "openapi: 3.1.0\n")
    assert parse_openapi(path).routes == ()


def test_a_non_mapping_document_degrades_to_empty_not_a_crash(tmp_path: Path) -> None:
    path = write(tmp_path, "openapi.yaml", "- just\n- a\n- list\n")
    assert parse_openapi(path).routes == ()


def test_non_method_keys_on_a_path_item_are_ignored(tmp_path: Path) -> None:
    path = write(
        tmp_path,
        "openapi.yaml",
        """
        paths:
          /items:
            summary: A summary, not an operation
            parameters: []
            get:
              responses: {"200": {}}
        """,
    )

    route_set = parse_openapi(path)

    assert len(route_set.routes) == 1
    assert route_set.routes[0].method == HttpMethod.GET
