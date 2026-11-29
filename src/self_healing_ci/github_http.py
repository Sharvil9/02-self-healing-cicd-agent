"""Bounded GitHub App authentication and the M03 read-only REST transport."""

from __future__ import annotations

import base64
import binascii
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime
from urllib.parse import urlsplit

API_ORIGIN = "https://api.github.com"
API_VERSION = "2026-03-10"
JSON_LIMIT = 512_000
LOG_LIMIT = 256_000
REQUEST_SECONDS = 10
SESSION_SECONDS = 90
MAX_REQUESTS = 36
_PERMISSIONS = {"actions": "read", "contents": "read"}

_ID = r"[1-9][0-9]{0,18}"
_SLUG = r"[A-Za-z0-9_-][A-Za-z0-9._-]{0,99}"
_REPO = rf"/repos/{_SLUG}/{_SLUG}"
_RUN = rf"{_REPO}/actions/runs/{_ID}"
_READ = re.compile(
    rf"(?:{_REPO}|{_RUN}|{_RUN}(?:/attempts/{_ID})?/jobs"
    rf"(?:\?per_page=(?:[1-9][0-9]?|100))?"
    rf"|{_REPO}/actions/workflows/{_ID}/runs\?event=push&status=failure&per_page=20"
    rf"|{_REPO}/git/(?:commits|trees|blobs)/[0-9a-f]{{40}}"
    rf"|{_REPO}/git/trees/[0-9a-f]{{40}}\?recursive=1)"
)
_JOB_LOG = re.compile(rf"{_REPO}/actions/jobs/{_ID}/logs")

# This helper receives secrets only on its anonymous stdin pipe. It neither
# follows redirects nor emits server error bodies, and has a parent-enforced
# deadline covering DNS, connect, headers, and a slow trickle of body bytes.
_HTTPS_WORKER = """
import base64, http.client, json, sys
from urllib.parse import urlsplit

try:
    config = json.load(sys.stdin)
    url = urlsplit(config['url'])
    connection = http.client.HTTPSConnection(url.hostname, url.port, timeout=config['timeout'])
    try:
        target = url.path or '/'
        if url.query:
            target += '?' + url.query
        connection.request(config['method'], target, body=config['body'],
                           headers=config['headers'])
        response = connection.getresponse()
        status = response.status
        data = b''
        limited = False
        unsupported_encoding = False
        if status in (200, 201):
            unsupported_encoding = response.getheader('Content-Encoding', 'identity') != 'identity'
            if not unsupported_encoding:
                declared = response.getheader('Content-Length')
                size = None if declared is None else int(declared)
                limited = size is not None and size > config['limit']
                if not limited:
                    data = response.read(config['limit'] + 1)
                    limited = len(data) > config['limit']
                    if size is not None and not limited and len(data) != size:
                        raise ValueError('incomplete response')
        result = {
            'status': status,
            'body': base64.b64encode(data if not limited else b'').decode('ascii'),
            'location': response.getheader('Location') if status == 302 else None,
            'rate_limited': status == 429 or (
                status == 403 and (
                    response.getheader('X-RateLimit-Remaining') == '0'
                    or response.getheader('Retry-After') is not None
                )
            ),
            'limited': limited,
            'unsupported_encoding': unsupported_encoding,
        }
        print(json.dumps(result))
    finally:
        connection.close()
except Exception:
    sys.exit(3)
"""


class GitHubError(RuntimeError):
    """Failure with a diagnostic safe to include in a local report."""


@dataclass(frozen=True)
class _Response:
    status: int
    body: bytes = field(default=b"", repr=False)
    location: str | None = field(default=None, repr=False)
    rate_limited: bool = False


def _identifier(value: str, setting: str) -> int:
    if not re.fullmatch(_ID, value):
        raise GitHubError(f"Set {setting} to a valid positive numeric identifier")
    return int(value)


def _base64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _app_jwt(app_id: int, key_path: str) -> str:
    if not os.path.isabs(key_path):
        raise GitHubError("Set GITHUB_APP_PRIVATE_KEY_PATH to an absolute PEM file path")
    openssl = shutil.which("openssl")
    if openssl is None:
        raise GitHubError("OpenSSL is required to sign GitHub App JWTs")
    now = int(time.time())
    payload = {"iss": str(app_id), "iat": now - 60, "exp": now + 480}
    claims = _base64url(json.dumps(payload).encode())
    header = _base64url(b'{"alg":"RS256","typ":"JWT"}')
    message = f"{header}.{claims}".encode("ascii")
    try:
        descriptor = os.open(key_path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        try:
            info = os.fstat(descriptor)
            if (
                not stat.S_ISREG(info.st_mode)
                or info.st_uid != os.getuid()
                or info.st_mode & 0o077
                or not 0 < info.st_size <= 32_000
            ):
                raise GitHubError("Use a caller-owned private PEM file with mode 0600 or stricter")
            result = subprocess.run(
                [
                    openssl, "dgst", "-sha256", "-binary", "-sign", f"/dev/fd/{descriptor}",
                    "-sigopt", "rsa_padding_mode:pkcs1", "-passin", "pass:",
                ],
                input=message, capture_output=True, timeout=5, check=False,
                pass_fds=(descriptor,), env={},
            )
        finally:
            os.close(descriptor)
    except (OSError, subprocess.TimeoutExpired, ValueError):
        raise GitHubError("Unable to load or sign with the GitHub App private key") from None
    if result.returncode or not 256 <= len(result.stdout) <= 1024:
        raise GitHubError("Unable to sign with the GitHub App RSA private key")
    return f"{message.decode('ascii')}.{_base64url(result.stdout)}"


def _unique_fields(pairs: list[tuple[str, object]]) -> dict:
    result: dict = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON field")
        result[key] = value
    return result


def _decode_json(data: bytes) -> object:
    try:
        return json.loads(data, object_pairs_hook=_unique_fields)
    except (ValueError, RecursionError):
        raise GitHubError("GitHub returned invalid JSON") from None


def _json_object(data: bytes) -> dict:
    value = _decode_json(data)
    if not isinstance(value, dict):
        raise GitHubError("GitHub returned an unexpected response object")
    return value


def _log_destination(location: str | None) -> str:
    if location is None or not re.fullmatch(r"[!-~]{1,8192}", location) or "\\" in location:
        raise GitHubError("GitHub returned an invalid job log download URL")
    try:
        url = urlsplit(location)
        host = url.hostname or ""
        valid = (
            url.scheme == "https"
            and url.netloc.lower() in {host, f"{host}:443"}
            and url.port in {None, 443}
            and not url.fragment
            and url.path.startswith("/")
            and re.fullmatch(r"[a-z0-9-]+(?:\.[a-z0-9-]+)+", host)
            and (
                host == "actions.githubusercontent.com"
                or host.endswith(".actions.githubusercontent.com")
                or host.endswith(".blob.core.windows.net")
            )
        )
    except ValueError:
        valid = False
    if not valid:
        raise GitHubError("GitHub returned an unsupported job log download host")
    return location


def _expect(response: _Response, status: int, *, log: bool = False) -> None:
    if response.status == status:
        return
    if response.rate_limited or response.status == 429:
        raise GitHubError("GitHub rate limit reached; retry later")
    if log and response.status in {403, 404, 410}:
        raise GitHubError("GitHub job logs are unavailable, expired, or inaccessible")
    if response.status in {401, 403}:
        raise GitHubError("GitHub App authentication or permission check failed")
    if response.status == 404:
        raise GitHubError("GitHub resource is missing or inaccessible to the installed App")
    if 300 <= response.status < 400:
        raise GitHubError("Unexpected GitHub redirect")
    raise GitHubError(f"GitHub request failed with HTTP status {response.status}")


class GitHubHTTP:
    """One bounded GitHub session with a repository-scoped installation token."""

    def __init__(self) -> None:
        self._token: str | None = None
        self._expires_at = 0.0
        self._remaining = MAX_REQUESTS
        self._deadline = time.monotonic() + SESSION_SECONDS

    @classmethod
    def from_environment(cls, repository_id: int) -> GitHubHTTP:
        return cls._from_environment(repository_id, _PERMISSIONS)

    @classmethod
    def _from_environment(cls, repository_id: int, scope: dict[str, str]) -> GitHubHTTP:
        if type(repository_id) is not int or not re.fullmatch(_ID, str(repository_id)):
            raise GitHubError("A valid authorized repository ID is required")
        app_id = _identifier(os.environ.get("GITHUB_APP_ID", ""), "GITHUB_APP_ID")
        installation_id = _identifier(
            os.environ.get("GITHUB_APP_INSTALLATION_ID", ""), "GITHUB_APP_INSTALLATION_ID"
        )
        key_path = os.environ.get("GITHUB_APP_PRIVATE_KEY_PATH", "")
        jwt = _app_jwt(app_id, key_path)
        client = cls()
        response = client._request(
            "POST", f"{API_ORIGIN}/app/installations/{installation_id}/access_tokens",
            token=jwt,
            body=json.dumps({"repository_ids": [repository_id], "permissions": scope}),
        )
        _expect(response, 201)
        data = _json_object(response.body)
        permissions = data.get("permissions")
        if permissions not in (scope, {**scope, "metadata": "read"}):
            raise GitHubError("GitHub App token permissions do not match the requested scope")
        if "repositories" in data:
            repositories = data["repositories"]
            if not (
                isinstance(repositories, list) and len(repositories) == 1
                and isinstance(repositories[0], dict)
                and type(repositories[0].get("id")) is int
                and repositories[0]["id"] == repository_id
            ):
                raise GitHubError("GitHub App installation token repository scope does not match")
        token = data.get("token")
        if not isinstance(token, str) or not re.fullmatch(r"[A-Za-z0-9_.-]{16,8192}", token):
            raise GitHubError("GitHub returned an invalid installation access token")
        try:
            expires_at = datetime.fromisoformat(data.get("expires_at", ""))
            if expires_at.utcoffset() is None:
                raise ValueError("missing token expiration timezone")
            client._expires_at = expires_at.timestamp()
        except (ValueError, TypeError, OverflowError):
            raise GitHubError("GitHub returned an invalid installation token expiration") from None
        if not 0 < client._expires_at - time.time() <= 3660:
            raise GitHubError("GitHub installation token expiration is outside the allowed window")
        client._token = token
        return client

    def _authorization(self) -> str:
        if self._token is None or time.time() >= self._expires_at:
            raise GitHubError("A current GitHub App installation token is required")
        return self._token

    def _request(
        self, method: str, url: str, *, token: str | None = None,
        body: str | None = None, limit: int = JSON_LIMIT,
    ) -> _Response:
        if token is not None and not url.startswith(API_ORIGIN + "/"):
            raise GitHubError("GitHub credentials are restricted to the GitHub API origin")
        timeout = min(REQUEST_SECONDS, self._deadline - time.monotonic())
        if self._remaining <= 0 or timeout <= 0:
            raise GitHubError("GitHub request budget exhausted")
        self._remaining -= 1
        headers = {"User-Agent": "self-healing-ci", "Accept-Encoding": "identity"}
        if token is not None:
            headers.update({
                "Authorization": f"Bearer {token}",
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": API_VERSION,
            })
        if body is not None:
            headers["Content-Type"] = "application/json"
        config = {
            "method": method, "url": url, "headers": headers, "body": body,
            "timeout": timeout, "limit": limit,
        }
        try:
            result = subprocess.run(
                [sys.executable, "-I", "-c", _HTTPS_WORKER],
                input=json.dumps(config).encode("utf-8"),
                capture_output=True, timeout=timeout, check=False, env={},
            )
        except subprocess.TimeoutExpired:
            raise GitHubError("GitHub network deadline exceeded") from None
        except OSError:
            raise GitHubError("GitHub network helper was unavailable") from None
        if result.returncode:
            raise GitHubError("GitHub network response could not be retrieved")
        envelope = _json_object(result.stdout)
        if envelope.get("limited"):
            raise GitHubError("GitHub response exceeded the configured byte limit")
        if envelope.get("unsupported_encoding"):
            raise GitHubError("GitHub returned an unsupported response encoding")
        try:
            status = envelope["status"]
            data = base64.b64decode(envelope["body"], validate=True)
            location = envelope["location"]
            rate_limited = envelope["rate_limited"]
        except (KeyError, ValueError, TypeError, binascii.Error):
            raise GitHubError("GitHub network helper returned an invalid response") from None
        if (
            type(status) is not int or not 100 <= status <= 599 or len(data) > limit
            or (location is not None and not isinstance(location, str))
            or type(rate_limited) is not bool
        ):
            raise GitHubError("GitHub network helper returned an invalid response")
        return _Response(status, data, location, rate_limited)

    def get_json(self, path: str) -> dict:
        if not _READ.fullmatch(path):
            raise GitHubError("Unsupported GitHub read endpoint")
        response = self._request("GET", API_ORIGIN + path, token=self._authorization())
        _expect(response, 200)
        return _json_object(response.body)

    def get_job_log(self, path: str) -> bytes:
        if not _JOB_LOG.fullmatch(path):
            raise GitHubError("Unsupported GitHub job log endpoint")
        redirect = self._request("GET", API_ORIGIN + path, token=self._authorization(), limit=0)
        _expect(redirect, 302, log=True)
        destination = _log_destination(redirect.location)
        # Signed URLs authorize a single download. Only the API request above
        # carries the installation token. The helper never follows redirects.
        download = self._request("GET", destination, limit=LOG_LIMIT)
        _expect(download, 200, log=True)
        if not download.body:
            raise GitHubError("GitHub job log was empty")
        return download.body
