"""Local tests for GitHub transport. No calls use a real GitHub credential."""

from __future__ import annotations

import base64
import http.client
import io
import json
import shutil
import subprocess
import sys
import time
from datetime import UTC, datetime, timedelta
from unittest.mock import Mock

import pytest

from self_healing_ci import github_http
from self_healing_ci.github_http import GitHubError, GitHubHTTP

JOB_LOG = "/repos/example/project/actions/jobs/7/logs"
TEST_TOKEN = "synthetic-installation-token"


def configure_mock_credentials(monkeypatch):
    monkeypatch.setenv("GITHUB_APP_ID", "2")
    monkeypatch.setenv("GITHUB_APP_INSTALLATION_ID", "3")
    monkeypatch.setenv("GITHUB_APP_PRIVATE_KEY_PATH", "/mock.pem")
    monkeypatch.setattr(github_http, "_app_jwt", Mock(return_value="synthetic-app-jwt"))


def mint_response(**changes):
    data = {
        "permissions": {"actions": "read", "contents": "read", "metadata": "read"},
        "repositories": [{"id": 19}],
        "token": TEST_TOKEN,
        "expires_at": (datetime.now(UTC) + timedelta(hours=1)).isoformat(),
    }
    data.update(changes)
    return github_http._Response(201, json.dumps(data).encode())


def test_mint_narrows_token_to_one_repository_and_read_permissions(monkeypatch):
    configure_mock_credentials(monkeypatch)
    request = Mock(side_effect=[mint_response(), github_http._Response(200, b'{"id":19}')])
    monkeypatch.setattr(GitHubHTTP, "_request", request)

    client = GitHubHTTP.from_environment(19)
    assert client.get_json("/repos/example/project") == {"id": 19}

    mint, read = request.call_args_list
    assert mint.args == ("POST", "https://api.github.com/app/installations/3/access_tokens")
    assert mint.kwargs["token"] == "synthetic-app-jwt"
    assert json.loads(mint.kwargs["body"]) == {
        "repository_ids": [19],
        "permissions": {"actions": "read", "contents": "read"},
    }
    assert read.args == ("GET", "https://api.github.com/repos/example/project")
    assert read.kwargs == {"token": TEST_TOKEN}


@pytest.mark.parametrize(
    ("changes", "match"),
    [
        ({"permissions": {"actions": "write", "contents": "read"}}, "permissions"),
        ({"permissions": {"actions": "read"}}, "permissions"),
        (
            {"permissions": {"actions": "read", "contents": "read", "issues": "read"}},
            "permissions",
        ),
        ({"repositories": [{"id": 20}]}, "repository scope"),
        ({"repositories": [{"id": 19}, {"id": 20}]}, "repository scope"),
        ({"token": "nonconforming\nvalue"}, "invalid installation access token"),
        ({"expires_at": "2000-01-01T00:00:00Z"}, "outside the allowed window"),
        ({"expires_at": "2099-01-01T00:00:00Z"}, "outside the allowed window"),
        ({"expires_at": "2026-01-01T00:00:00"}, "invalid installation token expiration"),
    ],
)
def test_mint_rejects_broader_invalid_or_expired_credentials(monkeypatch, changes, match):
    configure_mock_credentials(monkeypatch)
    monkeypatch.setattr(GitHubHTTP, "_request", Mock(return_value=mint_response(**changes)))
    with pytest.raises(GitHubError, match=match):
        GitHubHTTP.from_environment(19)


def test_missing_app_id_cannot_fall_back_to_developer_token(monkeypatch):
    monkeypatch.delenv("GITHUB_APP_ID", raising=False)
    monkeypatch.setenv("GITHUB_TOKEN", "synthetic-developer-token")
    request = Mock()
    monkeypatch.setattr(GitHubHTTP, "_request", request)

    with pytest.raises(GitHubError, match="GITHUB_APP_ID"):
        GitHubHTTP.from_environment(19)
    request.assert_not_called()


def test_ephemeral_rsa_key_can_sign_without_exposing_key_in_jwt(tmp_path):
    openssl = shutil.which("openssl")
    if openssl is None:
        pytest.skip("OpenSSL unavailable")
    key_path = tmp_path / "ephemeral.pem"
    subprocess.run(
        [openssl, "genpkey", "-algorithm", "RSA", "-pkeyopt", "rsa_keygen_bits:2048",
         "-out", str(key_path)],
        check=True, capture_output=True, timeout=5,
    )
    key_path.chmod(0o600)
    jwt = github_http._app_jwt(12, str(key_path))
    header, payload, signature = jwt.split(".")
    signature_path = tmp_path / "signature.bin"
    signature_path.write_bytes(base64.urlsafe_b64decode(signature + "=" * (-len(signature) % 4)))
    subprocess.run(
        [openssl, "dgst", "-sha256", "-prverify", str(key_path), "-signature", str(signature_path)],
        input=f"{header}.{payload}".encode(), check=True, capture_output=True, timeout=5,
    )
    claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    assert claims["iss"] == "12"
    assert 0 < claims["exp"] - time.time() <= 480


def test_signing_rejects_group_readable_key_before_invoking_openssl(tmp_path, monkeypatch):
    key = tmp_path / "unprotected.pem"
    key.write_text("placeholder")
    key.chmod(0o640)
    monkeypatch.setattr(shutil, "which", Mock(return_value="/usr/bin/openssl"))
    run = Mock()
    monkeypatch.setattr(subprocess, "run", run)

    with pytest.raises(GitHubError, match="0600"):
        github_http._app_jwt(12, str(key))
    run.assert_not_called()


def authorized_client():
    client = GitHubHTTP()
    client._token = TEST_TOKEN
    client._expires_at = time.time() + 300
    return client


def worker_envelope(
    status=200, *, data=b"", location=None, limited=False, rate_limited=False,
    unsupported_encoding=False,
):
    return subprocess.CompletedProcess(
        [], 0, json.dumps({
            "status": status,
            "body": base64.b64encode(data).decode(),
            "location": location,
            "limited": limited,
            "rate_limited": rate_limited,
            "unsupported_encoding": unsupported_encoding,
        }).encode(), b"",
    )


def test_one_credential_free_signed_log_download(monkeypatch):
    signed = "https://example.blob.core.windows.net/logs/7?signature=synthetic"
    worker = Mock(side_effect=[
        worker_envelope(302, location=signed),
        worker_envelope(data=b"test log\n"),
    ])
    monkeypatch.setattr(subprocess, "run", worker)

    assert authorized_client().get_job_log(JOB_LOG) == b"test log\n"
    api, download = worker.call_args_list
    api_input, download_input = (json.loads(call.kwargs["input"]) for call in (api, download))
    assert api_input["url"] == "https://api.github.com" + JOB_LOG
    assert api_input["headers"]["Authorization"] == f"Bearer {TEST_TOKEN}"
    assert download_input["url"] == signed
    assert download_input["limit"] == github_http.LOG_LIMIT
    assert "Authorization" not in download_input["headers"]
    assert "X-GitHub-Api-Version" not in download_input["headers"]
    for call in (api, download):
        assert call.kwargs["env"] == {}
        assert call.kwargs["timeout"] == github_http.REQUEST_SECONDS
        assert TEST_TOKEN not in " ".join(call.args[0])
        assert "signature=synthetic" not in " ".join(call.args[0])


@pytest.mark.parametrize(
    "location",
    [
        "/relative",
        "http://example.blob.core.windows.net/logs/7?secret=synthetic",
        "https://example.blob.core.windows.net.attacker.test/log",
        "https://example.blob.core.windows.net@attacker.test/log",
        "https://user@example.blob.core.windows.net/log",
        "https://127.0.0.1/log",
        "https://example.blob.core.windows.net:444/log",
        "https://example.blob.core.windows.net/log#fragment",
        "https://example.blob.core.windows.net/log\nbad",
    ],
)
def test_signed_log_rejects_unsupported_destinations(monkeypatch, location):
    worker = Mock(return_value=worker_envelope(302, location=location))
    monkeypatch.setattr(subprocess, "run", worker)
    with pytest.raises(GitHubError, match="invalid|unsupported") as caught:
        authorized_client().get_job_log(JOB_LOG)
    assert location not in str(caught.value)
    worker.assert_called_once()


def test_download_redirect_stops_after_two_requests(monkeypatch):
    signed = "https://runner.actions.githubusercontent.com/log?token=synthetic"
    worker = Mock(side_effect=[
        worker_envelope(302, location=signed),
        worker_envelope(302, location="https://bad.test/log"),
    ])
    monkeypatch.setattr(subprocess, "run", worker)
    with pytest.raises(GitHubError, match="Unexpected GitHub redirect"):
        authorized_client().get_job_log(JOB_LOG)
    assert worker.call_count == 2


@pytest.mark.parametrize(
    ("status", "limited", "match"),
    [(401, False, "authentication"), (403, True, "rate limit"), (429, True, "rate limit"),
     (404, False, "missing"), (500, False, "HTTP status 500")],
)
def test_api_failures_are_reported_without_external_body(monkeypatch, status, limited, match):
    worker = Mock(return_value=worker_envelope(
        status, data=b"synthetic-sensitive-body", rate_limited=limited,
    ))
    monkeypatch.setattr(subprocess, "run", worker)
    with pytest.raises(GitHubError, match=match) as caught:
        authorized_client().get_json("/repos/example/project")
    assert "synthetic-sensitive-body" not in str(caught.value)
    worker.assert_called_once()


@pytest.mark.parametrize("status", [403, 404, 410])
def test_job_logs_can_expire_or_be_inaccessible(monkeypatch, status):
    worker = Mock(return_value=worker_envelope(status))
    monkeypatch.setattr(subprocess, "run", worker)
    with pytest.raises(GitHubError, match="logs are unavailable, expired, or inaccessible"):
        authorized_client().get_job_log(JOB_LOG)


def test_network_size_deadline_and_count_limits_fail_closed(monkeypatch):
    worker = Mock(side_effect=[
        worker_envelope(limited=True),
        subprocess.TimeoutExpired("synthetic-worker", 1),
        worker_envelope(data=b'{"id":19}'),
    ])
    monkeypatch.setattr(subprocess, "run", worker)
    monkeypatch.setattr(github_http, "MAX_REQUESTS", 3)
    client = authorized_client()
    with pytest.raises(GitHubError, match="byte limit"):
        client.get_json("/repos/example/project")
    with pytest.raises(GitHubError, match="deadline exceeded"):
        client.get_json("/repos/example/project")
    assert client.get_json("/repos/example/project") == {"id": 19}
    with pytest.raises(GitHubError, match="budget exhausted"):
        client.get_json("/repos/example/project")
    assert worker.call_count == 3

    expired = authorized_client()
    expired._deadline = time.monotonic() - 1
    with pytest.raises(GitHubError, match="budget exhausted"):
        expired.get_json("/repos/example/project")
    assert worker.call_count == 3


@pytest.mark.parametrize(
    ("declared_length", "body", "limited"),
    [("6", b"abcdef", True), (None, b"abcdef", True), ("4", b"abc", False)],
)
def test_worker_bounds_body_reads_and_rejects_truncation(
    monkeypatch, capsys, declared_length, body, limited,
):
    response = Mock(status=200)
    response.getheader.side_effect = {"Content-Length": declared_length}.get
    response.read.return_value = body
    connection = Mock()
    connection.getresponse.return_value = response
    monkeypatch.setattr(http.client, "HTTPSConnection", Mock(return_value=connection))
    config = {
        "url": "https://api.github.com/repos/example/project", "method": "GET",
        "headers": {}, "body": None, "timeout": 1, "limit": 5,
    }
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(config)))
    if declared_length == "4":
        with pytest.raises(SystemExit) as caught:
            exec(github_http._HTTPS_WORKER, {})
        assert caught.value.code == 3
        assert not capsys.readouterr().out
    else:
        exec(github_http._HTTPS_WORKER, {})
        output = json.loads(capsys.readouterr().out)
        assert output["limited"] is limited
        assert not output["body"]

    if declared_length == "6":
        response.read.assert_not_called()
    else:
        response.read.assert_called_once_with(6)
    connection.close.assert_called_once()


@pytest.mark.parametrize(
    "path",
    ["/repos/example/project/issues", "//attacker.test/path", "/repos/example/..",
     "/repos/example/project/git/trees/main", "/repos/example/project/actions/runs/3/rerun",
     "/repos/example/project/actions/runs/3/jobs?per_page=300"],
)
def test_only_expected_read_routes_are_allowed(monkeypatch, path):
    worker = Mock()
    monkeypatch.setattr(subprocess, "run", worker)
    with pytest.raises(GitHubError, match="Unsupported GitHub read endpoint"):
        authorized_client().get_json(path)
    worker.assert_not_called()


@pytest.mark.parametrize("data", [b'{"id":1,"id":19}', b"[]", b"{", b"\xff"])
def test_malformed_json_body_is_rejected(monkeypatch, data):
    worker = Mock(return_value=worker_envelope(data=data))
    monkeypatch.setattr(subprocess, "run", worker)
    with pytest.raises(GitHubError, match="invalid JSON|unexpected response object"):
        authorized_client().get_json("/repos/example/project")
