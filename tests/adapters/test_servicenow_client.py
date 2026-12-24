"""The ServiceNow client: settings, paging, checks on what ServiceNow leaves out, and retries."""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from typing import Any
from urllib.parse import unquote

import pytest
import requests

from infrahub_sync.adapters import servicenow_client
from infrahub_sync.adapters.servicenow_client import ServicenowClient, ServicenowError, TableRead, query_fields

from .servicenow_fakes import CREDENTIALS, PAGE_SIZE, URL, FakeSession, changed, load_capture, make_response

LOCATION_FIELDS = {"name"}


@pytest.fixture(name="waits")
def _waits(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    waits: list[float] = []
    monkeypatch.setattr(servicenow_client.time, "sleep", waits.append)
    return waits


@pytest.fixture(name="client")
def _client(monkeypatch: pytest.MonkeyPatch) -> ServicenowClient:
    return make_client(monkeypatch)


def make_client(monkeypatch: pytest.MonkeyPatch, **settings: object) -> ServicenowClient:
    for name, value in CREDENTIALS.items():
        monkeypatch.setenv(name, value)
    client = ServicenowClient({"url": URL, "page_size": PAGE_SIZE, **settings})
    client.session = FakeSession()  # ty: ignore[invalid-assignment]
    return client


def session(client: ServicenowClient) -> FakeSession:
    assert isinstance(client.session, FakeSession)
    return client.session


def empty_read() -> TableRead:
    return TableRead("cmn_location", "name=ihs-no-such-location", required=set(LOCATION_FIELDS))


# --- settings


@pytest.mark.parametrize(
    ("settings", "message"),
    [
        ({"ulr": URL}, "ulr: Extra inputs are not permitted"),
        ({"query": "active=true"}, "query: Extra inputs are not permitted"),
        ({"page_size": 0}, "page_size: Input should be greater than 0"),
        ({"resources": {"X": {"filter": "a=b"}}}, "resources.X.filter: Extra inputs"),
        ({"resources": {"X": {"links": {"m": {"table": "../sys_user", "match": "a", "value": "b"}}}}}, "table name"),
        ({"resources": {"X": {"links": {"m": {"table": "t", "match": "A", "value": "b"}}}}}, "field name"),
        ({"resources": {"X": {"links": {"a.b": {"table": "t", "match": "a", "value": "b"}}}}}, "the link name"),
        ({"resources": {"X": {"links": {"sys_id": {"table": "t", "match": "a", "value": "b"}}}}}, "named sys_id"),
        ({"resources": {"X": {"query": "Name=ihs"}}}, "'Name=ihs' is not a condition"),
        ({"resources": {"X": {"query": "active=true^ nmae=ihs"}}}, "' nmae=ihs' is not a condition"),
        ({"resources": {"X": {"query": "active"}}}, "'active' is not a condition"),
        ({"resources": {"X": {"query": "RLQUERYa.b,>=1^c=d"}}}, "RLQUERY without ENDRLQUERY"),
        ({"url": "http://example.service-now.com"}, "must use https"),
        ({"url": "https://example.service-now.com/api/now"}, "address of the instance only"),
        ({"url": "https://user:secret@example.service-now.com"}, "address of the instance only"),
        ({"url": "example.service-now.com"}, "address of the instance only"),
    ],
)
def test_invalid_settings_are_refused(monkeypatch: pytest.MonkeyPatch, settings: dict[str, Any], message: str) -> None:
    with pytest.raises(ValueError, match=message) as error:
        make_client(monkeypatch, **settings)
    assert "secret" not in str(error.value)


@pytest.mark.parametrize("name", ["SERVICENOW_USERNAME", "SERVICENOW_PASSWORD"])
def test_missing_credentials_name_the_variable(monkeypatch: pytest.MonkeyPatch, name: str) -> None:
    for key, value in CREDENTIALS.items():
        monkeypatch.setenv(key, value)
    monkeypatch.delenv(name)
    with pytest.raises(ValueError, match=f"the environment variable {name} is not set"):
        ServicenowClient({"url": URL})


def test_url_comes_from_the_environment_when_the_config_has_none(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SERVICENOW_URL", f"{URL}/")
    assert make_client(monkeypatch, url=None).base_url == URL


@pytest.mark.parametrize("url", ["https://Example.Service-Now.com", f"{URL}:443", f" {URL}/ "])
def test_the_address_has_one_form(monkeypatch: pytest.MonkeyPatch, url: str) -> None:
    """ServiceNow sends the next link in lowercase and without the port."""
    assert make_client(monkeypatch, url=url).base_url == URL


def test_http_is_accepted_for_a_local_address(monkeypatch: pytest.MonkeyPatch) -> None:
    assert make_client(monkeypatch, url="http://127.0.0.1:8080").base_url == "http://127.0.0.1:8080"


# --- encoded queries


@pytest.mark.parametrize(
    ("query", "fields"),
    [
        ("", set()),
        ("active=true", {"active"}),
        ("active=true^ORnameSTARTSWITHa^NQlocation.nameLIKEb", {"active", "name", "location.name"}),
        ("serial_numberISNOTEMPTY^ORDERBYDESCsys_updated_on", {"serial_number"}),
        ("sys_idIN1,2,3^u_site_codeNOT LIKEx", {"sys_id", "u_site_code"}),
        ("short_description=a^^name=b", {"short_description"}),
        ("nameISNOTEMPTY^RLQUERYcmdb_rel_ci.parent,>=1^type=x^ENDRLQUERY^active=true", {"name", "active"}),
        ("123TEXTQUERY321=router", set()),
        ("GOTOname>=a^EQ", {"name"}),
        ("active=true^", {"active"}),
    ],
)
def test_query_fields(query: str, fields: set[str]) -> None:
    assert query_fields(query) == fields


# --- reading pages


def test_page_two_of_a_filtered_read_keeps_the_filter(monkeypatch: pytest.MonkeyPatch) -> None:
    client = make_client(monkeypatch)
    request = TableRead("cmdb_ci_ip_address", "ip_addressISNOTEMPTY", required={"ip_address", "netmask", "nic"})

    rows = client.read(request)

    first, second = session(client).requests
    last = rows[PAGE_SIZE - 1]["sys_id"]
    assert first[1]["sysparm_query"] == "ip_addressISNOTEMPTY^ORDERBYsys_id"
    assert second[1] == {**first[1], "sysparm_query": f"ip_addressISNOTEMPTY^sys_id>{last}^ORDERBYsys_id"}
    assert len(rows) == 15
    assert [row["sys_id"] for row in rows] == sorted(row["sys_id"] for row in rows)


def test_a_short_page_does_not_end_the_read(client: ServicenowClient) -> None:
    first = changed("cmdb_model_hidden_rows")
    last = changed("cmdb_model_hidden_rows", headers={"Link": None})
    empty = changed("cmdb_model_hidden_rows", body={"result": []})
    empty["headers"]["Link"] = empty["headers"]["Link"].replace("sysparm_offset=50", "sysparm_offset=100")
    rows = first["body"]["result"]
    first["body"] = {"result": rows[:20]}
    last["body"] = {"result": rows[20:]}
    session(client).queued = [first, empty, last]

    assert client.read(TableRead("cmdb_model")) == rows

    assert len(rows) < 50
    requests_sent = [params for _, params in session(client).requests]
    assert requests_sent[1]["sysparm_query"] == f"sys_id>{rows[19]['sys_id']}^ORDERBYsys_id"
    # A page without a readable row gives no sys_id to continue from, so the link is followed.
    assert requests_sent[2]["sysparm_offset"] == "100"


def test_rows_that_the_account_cannot_read_are_reported(
    client: ServicenowClient, capsys: pytest.CaptureFixture[str]
) -> None:
    session(client).queued = [changed("cmdb_model_hidden_rows", headers={"Link": None, "X-Total-Count": "50"})]
    rows = client.read(TableRead("cmdb_model"))
    assert "holds rows that the account cannot read" in capsys.readouterr().out
    assert len(rows) < 50


def test_a_table_with_no_readable_row_stops_the_run(client: ServicenowClient) -> None:
    session(client).queued = [changed("sys_dictionary_no_readable_rows", headers={"Link": None})]
    with pytest.raises(ServicenowError, match="the account can read none of them"):
        client.read(TableRead("sys_dictionary"))


def test_an_empty_table_is_valid(client: ServicenowClient) -> None:
    session(client).queued = [load_capture("cmn_location_empty")]
    assert client.read(TableRead("cmn_location", required={"name"})) == []


class LiveTable:
    """A table that changes between two requests, read as ServiceNow reads it: by query, order and limit."""

    def __init__(self, count: int, changes: dict[int, tuple[list[str], list[str]]]) -> None:
        self.ids = [f"{number:032x}" for number in range(10, 10 + count)]
        self.changes = changes
        self.queries: list[str] = []

    def get(self, url: str, params: dict[str, str], **_: object) -> requests.Response:
        for removed, added in [self.changes.get(len(self.queries), ([], []))]:
            self.ids = sorted({*self.ids, *added} - set(removed))
        self.queries.append(params["sysparm_query"])
        after = params["sysparm_query"].partition("sys_id>")[2].partition("^")[0]
        matching = [sys_id for sys_id in self.ids if sys_id > after]
        page = matching[: int(params["sysparm_limit"])]
        headers = {"X-Total-Count": str(len(matching))}
        if len(page) < len(matching):
            headers["Link"] = f'<{url}?sysparm_offset={len(page)}>;rel="next"'
        rows = [{"sys_id": sys_id} for sys_id in page]
        return make_response({"status": 200, "headers": headers, "body": {"result": rows}})


def test_rows_deleted_and_created_during_the_read_move_no_other_row(client: ServicenowClient) -> None:
    """With an offset, a row deleted from page 1 moves the first row of page 2 out of the read."""
    deleted, created = f"{10:032x}", f"{5:032x}"
    table = LiveTable(35, {1: ([deleted], []), 2: ([], [created])})
    stable = set(table.ids) - {deleted}
    client.session = table  # ty: ignore[invalid-assignment]

    rows = [row["sys_id"] for row in client.read(TableRead("cmdb_ci"))]

    assert stable <= set(rows)
    assert len(rows) == len(set(rows)) == 35
    assert len(table.queries) == 4


def test_each_part_of_a_query_continues_after_the_last_row(client: ServicenowClient) -> None:
    table = LiveTable(15, {})
    client.session = table  # ty: ignore[invalid-assignment]
    # The fake table ignores the conditions; its rows hold the fields that the query names.
    client._check_fields = lambda *_: None  # ty: ignore[invalid-assignment]
    client.read(TableRead("cmdb_ci", "active=true^ORname=a^ORDERBYname^NQname=b^EQ"))
    last = f"{19:032x}"
    assert table.queries == [
        "active=true^ORname=a^NQname=b^ORDERBYsys_id",
        f"active=true^ORname=a^sys_id>{last}^NQname=b^sys_id>{last}^ORDERBYsys_id",
    ]


def netgear_read() -> TableRead:
    """Return the read whose request the netgear captures hold."""
    path = load_capture("cmdb_ci_netgear_page1")["request"]["path"]
    selected = unquote(path.split("sysparm_fields=")[1].split("&")[0]).split(",")
    return TableRead("cmdb_ci_netgear", required=set(selected), display_values=True)


def test_a_next_link_to_another_host_is_refused(client: ServicenowClient) -> None:
    page = changed("cmdb_ci_netgear_page1")
    page["headers"]["Link"] = page["headers"]["Link"].replace("example.service-now.com", "other.example.net")
    session(client).queued = [page]
    with pytest.raises(ServicenowError, match=r"refused a next link to another host, other\.example\.net"):
        client.read(netgear_read())
    assert len(session(client).requests) == 1


def test_a_next_link_that_repeats_stops_the_run(client: ServicenowClient) -> None:
    session(client).queued = [load_capture("cmdb_ci_netgear_page1")] * 3
    with pytest.raises(ServicenowError, match="already read"):
        client.read(netgear_read())


def test_a_row_without_sys_id_stops_the_run(client: ServicenowClient) -> None:
    session(client).queued = [changed("cmn_location_empty", body={"result": [{"name": "a"}]})]
    with pytest.raises(ServicenowError, match="a row has no sys_id"):
        client.read(empty_read())


# --- fields that ServiceNow leaves out without an error


def test_an_unknown_selected_field_stops_the_run(client: ServicenowClient) -> None:
    session(client).queued = [load_capture("cmn_location_unknown_field")]
    with pytest.raises(ServicenowError, match="cmn_location: no row has the field nmae"):
        client.read(TableRead("cmn_location", required={"nmae"}))


def test_an_unknown_field_in_a_query_stops_the_run(client: ServicenowClient) -> None:
    """ServiceNow ignores the condition and returns every row, so the sync would read the whole table."""
    session(client).queued = [load_capture("cmn_location_unknown_query_field")]
    with pytest.raises(ServicenowError, match="no row has the field nmae"):
        client.read(TableRead("cmn_location", "nmae=ihs"))


def test_a_query_with_no_result_is_checked_on_other_rows(client: ServicenowClient) -> None:
    session(client).queued = [load_capture("cmn_location_empty"), load_capture("cmn_location_unknown_field")]
    with pytest.raises(ServicenowError, match="no row has the field nmae"):
        client.read(TableRead("cmn_location", "nmae=ihs"))
    assert session(client).requests[1][1]["sysparm_query"] == "ORDERBYsys_id"


def test_the_check_of_the_names_continues_until_a_readable_row(client: ServicenowClient) -> None:
    hidden = changed("cmdb_model_hidden_rows", body={"result": []})
    hidden["headers"]["Link"] = hidden["headers"]["Link"].replace("cmdb_model", "cmn_location")
    session(client).queued = [load_capture("cmn_location_empty"), hidden, load_capture("cmn_location_unknown_field")]
    with pytest.raises(ServicenowError, match="no row has the field nmae"):
        client.read(TableRead("cmn_location", "nmae=ihs"))


def test_a_check_of_the_names_without_a_readable_row_stops_the_run(client: ServicenowClient) -> None:
    hidden = changed("cmdb_model_hidden_rows", headers={"Link": None}, body={"result": []})
    session(client).queued = [load_capture("cmn_location_empty"), hidden]
    with pytest.raises(ServicenowError, match="the account can read none of them"):
        client.read(TableRead("cmn_location", "nmae=ihs"))


def test_a_query_with_no_result_and_known_fields_is_valid(client: ServicenowClient) -> None:
    assert client.read(empty_read()) == []


def test_an_optional_field_can_be_unknown(client: ServicenowClient) -> None:
    session(client).queued = [load_capture("cmn_location_unknown_field")]
    assert len(client.read(TableRead("cmn_location", optional={"nmae"}))) == 1


# --- failures


@pytest.mark.parametrize(
    ("capture", "message"),
    [
        ("table_401", "HTTP 401: User is not authenticated.*check the user name and the password"),
        ("cmdb_rel_person_403", "HTTP 403: User Not Authorized.*no role that can read this table"),
        ("sys_dictionary_403_query_field", "HTTP 403: Insufficient rights to query records.*or a field of the query"),
        ("table_400_invalid", "HTTP 400: Invalid table cmdb_ci_vlan"),
    ],
)
def test_a_refused_request_is_not_retried(
    client: ServicenowClient, waits: list[float], capture: str, message: str
) -> None:
    session(client).queued = [load_capture(capture)]
    with pytest.raises(ServicenowError, match=message):
        client.read(empty_read())
    assert not waits


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"body": "<html>Your instance is hibernating</html>"}, "is not JSON; the instance can be hibernating"),
        ({"body": '{"result":[{"sys_id":"1"}'}, "is not JSON"),
        ({"body": {"result": {"sys_id": "1"}}}, "holds no complete list of rows"),
        ({"body": {"records": []}}, "holds no complete list of rows"),
        (
            {"body": {"result": [], "error": {"message": "Transaction cancelled", "detail": "too long"}}},
            "holds no complete list of rows: Transaction cancelled: too long; when .* smaller page_size",
        ),
        ({"status": 302, "body": ""}, "HTTP 302"),
        ({"status": 500, "body": ""}, "HTTP 500"),
    ],
)
def test_an_incomplete_answer_is_not_an_empty_table(
    client: ServicenowClient, waits: list[float], changes: dict[str, Any], message: str
) -> None:
    session(client).queued = [changed("cmn_location_empty", **changes)]
    with pytest.raises(ServicenowError, match=message):
        client.read(empty_read())
    assert not waits


def test_an_error_does_not_show_the_credentials(client: ServicenowClient) -> None:
    password = CREDENTIALS["SERVICENOW_PASSWORD"]
    # The password crosses the place where the message is cut, so redacting after the cut would leave a part of it.
    text = "x" * (servicenow_client.MAX_ERROR_LENGTH - 5) + password
    session(client).queued = [
        changed("table_401", body={"error": {"message": f"Basic abc123== {password}", "detail": text}})
    ]
    with pytest.raises(ServicenowError) as error:
        client.read(empty_read())
    assert "abc123" not in str(error.value)
    assert password[:4] not in str(error.value)


# --- retries


def test_a_long_retry_after_stops_the_run_with_the_reset_time(client: ServicenowClient, waits: list[float]) -> None:
    session(client).queued = [load_capture("cmdb_ci_netgear_429")]
    with pytest.raises(ServicenowError, match=r"Rate limit of 10 requests per hour.*wait 1422 s.*resets at 2026-11-11"):
        client.read(empty_read())
    assert not waits


def test_the_retry_after_limit_is_a_setting(monkeypatch: pytest.MonkeyPatch, waits: list[float]) -> None:
    client = make_client(monkeypatch, max_retry_after=3600)
    session(client).queued = [load_capture("cmdb_ci_netgear_429")]
    client.read(empty_read())
    assert waits == [1422]


@pytest.mark.parametrize("status", [429, 502, 503, 504])
def test_a_temporary_status_is_retried_after_the_time_that_servicenow_asks(
    client: ServicenowClient, waits: list[float], status: int
) -> None:
    session(client).queued = [changed("cmdb_ci_netgear_429", status=status, headers={"Retry-After": "7"})]
    client.read(empty_read())
    assert waits == [7]


def test_retry_after_can_be_a_date(client: ServicenowClient, waits: list[float]) -> None:
    when = format_datetime(datetime.now(timezone.utc) + timedelta(seconds=90))
    session(client).queued = [changed("cmdb_ci_netgear_429", headers={"Retry-After": when})]
    client.read(empty_read())
    assert 80 < waits[0] <= 90


@pytest.mark.parametrize("value", [None, "soon", "nan", "inf"])
def test_without_a_usable_retry_after_the_delay_is_capped(
    client: ServicenowClient, waits: list[float], value: str | None
) -> None:
    session(client).queued = [changed("cmdb_ci_netgear_429", headers={"Retry-After": value})] * 5
    client.read(empty_read())
    assert len(waits) == 5
    assert all(1 <= wait <= servicenow_client.BACKOFF_CAP for wait in waits)


def test_statuses_and_connection_failures_share_one_retry_budget(client: ServicenowClient, waits: list[float]) -> None:
    busy = changed("cmdb_ci_netgear_429", status=503, headers={"Retry-After": "1"})
    session(client).queued = [
        busy,
        requests.ConnectionError("dropped"),
        requests.ReadTimeout("slow"),
        requests.exceptions.ChunkedEncodingError("cut"),
        busy,
        requests.ConnectionError("dropped"),
    ]
    with pytest.raises(ServicenowError, match="ConnectionError after 5 retries"):
        client.read(empty_read())
    assert len(waits) == 5


def test_a_tls_error_is_not_retried(client: ServicenowClient, waits: list[float]) -> None:
    session(client).queued = [requests.exceptions.SSLError("certificate verify failed")]
    with pytest.raises(ServicenowError, match="the TLS connection failed: certificate verify failed"):
        client.read(empty_read())
    assert not waits


def test_logs_hold_no_credentials(
    client: ServicenowClient, waits: list[float], caplog: pytest.LogCaptureFixture, capsys: pytest.CaptureFixture[str]
) -> None:
    caplog.set_level(logging.DEBUG)
    session(client).queued = [requests.ConnectionError(CREDENTIALS["SERVICENOW_PASSWORD"])]
    client.read(empty_read())
    captured = capsys.readouterr()
    assert waits
    assert CREDENTIALS["SERVICENOW_PASSWORD"] not in captured.out + captured.err + caplog.text
