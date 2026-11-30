"""Repository-scoped GitHub App transport for verified repair publication."""

from __future__ import annotations

import json
import os
import re
from collections.abc import Mapping
from urllib.parse import urlencode

from .github_gateway import _BRANCH, _REPOSITORY, _matches, _object, _positive_id, _same_id, _sha
from .github_http import API_ORIGIN, GitHubError, GitHubHTTP, _decode_json, _expect, _json_object
from .patches import MAX_FILE_BYTES, PatchRejected, _validate_source_path
from .policy import PatchSafetyPolicy

_WRITE_PERMISSIONS = {"contents": "write", "pull_requests": "write"}
_REPAIR_BRANCH = re.compile(r"codex/repair-([1-9][0-9]{0,18})-[0-9a-f]{12}")
_PULL_PAGE_SIZE = 2
_MAX_TREE_DELTA_BYTES = 500_000


def _check_repair_branch(branch: str) -> None:
    match = _REPAIR_BRANCH.fullmatch(branch) if isinstance(branch, str) else None
    if match is None or not _positive_id(int(match[1])):
        raise GitHubError("branch is outside the repair publication namespace")


def _check_branch(branch: str) -> None:
    if (
        not _matches(branch, _BRANCH) or ".." in branch or branch.endswith(".")
        or any(
            not part or part.startswith(".") or part.endswith(".lock")
            for part in branch.split("/")
        )
    ):
        raise GitHubError("invalid GitHub publication branch name")


def _check_base_branch(branch: str) -> None:
    _check_branch(branch)
    if branch.casefold().startswith("codex/repair-"):
        raise GitHubError("repair branches cannot serve as publication bases")


def _ref_sha(result: dict, branch: str) -> str:
    obj = _object(result.get("object"))
    if result.get("ref") != f"refs/heads/{branch}" or obj.get("type") != "commit":
        raise GitHubError("GitHub reference does not match the requested branch")
    return _sha(obj.get("sha"))


def _check_text(text: str, limit: int, *, multiline: bool = False) -> None:
    if (
        not isinstance(text, str) or not 0 < len(text) <= limit or not text.strip()
        or any(
            ord(character) < 32 and not (multiline and character in "\n\t")
            for character in text
        )
        or "\x7f" in text
    ):
        raise GitHubError("invalid or oversized GitHub publication text")
    try:
        size = len(text.encode("utf-8"))
    except UnicodeEncodeError:
        raise GitHubError("GitHub publication text must be valid UTF-8") from None
    if size > limit:
        raise GitHubError("invalid or oversized GitHub publication text")


def _tree_entry(path: str, content: bytes | None, *, workspace: bool) -> dict[str, str | None]:
    if not isinstance(path, str) or len(path) > 220:
        raise GitHubError("publication requires an authorized Python source path")
    try:
        _validate_source_path(path)
    except PatchRejected:
        raise GitHubError("publication requires an authorized Python source path") from None
    if workspace and content is None:
        return {"path": path, "mode": "100644", "type": "blob", "sha": None}
    if (
        type(content) is not bytes or len(content) > MAX_FILE_BYTES
        or (not workspace and not content)
        or b"\0" in content or b"\r" in content or (content and not content.endswith(b"\n"))
    ):
        raise GitHubError("publication requires bounded LF Python source bytes")
    try:
        source = content.decode("utf-8")
    except UnicodeDecodeError:
        raise GitHubError("publication requires UTF-8 Python source bytes") from None
    return {"path": path, "mode": "100644", "type": "blob", "content": source}


class GitHubWriteHTTP:
    """Typed writes through a bounded session dedicated to the authorized repository."""

    def __init__(self, repository: str, repository_id: int, http: GitHubHTTP) -> None:
        if not _matches(repository, _REPOSITORY) or not _positive_id(repository_id):
            raise GitHubError("publication requires a canonical repository name and numeric ID")
        self._name = repository
        self._id = repository_id
        self._owner = repository.split("/", 1)[0]
        self._path = f"/repos/{repository}"
        self._http = http

    @classmethod
    def from_environment(cls, repository: str, repository_id: int) -> GitHubWriteHTTP:
        if (
            not _matches(repository, _REPOSITORY) or not _positive_id(repository_id)
            or repository != os.environ.get("GITHUB_APP_ALLOWED_REPOSITORY")
            or str(repository_id) != os.environ.get("GITHUB_APP_ALLOWED_REPOSITORY_ID")
        ):
            raise GitHubError("repository is outside the authorized GitHub App publication scope")
        return cls(repository, repository_id, GitHubHTTP._from_environment(
            repository_id, _WRITE_PERMISSIONS,
        ))

    def repository(self) -> dict:
        result = self._get_object("")
        if (
            not _same_id(result.get("id"), self._id) or result.get("full_name") != self._name
            or result.get("fork") is not False
        ):
            raise GitHubError("GitHub repository identity does not match publication scope")
        return result

    def ref(self, branch: str) -> str | None:
        _check_branch(branch)
        response = self._http._request(
            "GET", f"{API_ORIGIN}{self._path}/git/ref/heads/{branch}",
            token=self._http._authorization(),
        )
        if response.status == 404:
            return None
        _expect(response, 200)
        return _ref_sha(_json_object(response.body), branch)

    def commit(self, sha: str) -> dict:
        result = self._get_object(f"/git/commits/{_sha(sha)}")
        if result.get("sha") != sha:
            raise GitHubError("GitHub commit does not match the requested SHA")
        return result

    def tree(self, sha: str) -> dict:
        result = self._get_object(f"/git/trees/{_sha(sha)}?recursive=1")
        if result.get("sha") != sha:
            raise GitHubError("GitHub tree does not match the requested SHA")
        return result

    def create_tree(
        self, base_tree: str, files: Mapping[str, bytes | None], *,
        workspace_limit: int | None = None,
    ) -> str:
        if workspace_limit is not None and (
            type(workspace_limit) is not int or not 1 <= workspace_limit <= 100
        ):
            raise GitHubError("publication has an invalid workspace file budget")
        limit = workspace_limit or PatchSafetyPolicy().max_changed_files
        if (
            not isinstance(files, Mapping)
            or not 1 <= len(files) <= limit
            or sum(len(content) for content in files.values() if type(content) is bytes)
            > _MAX_TREE_DELTA_BYTES
        ):
            raise GitHubError("publication requires a bounded set of Python source files")
        entries = [
            _tree_entry(path, content, workspace=workspace_limit is not None)
            for path, content in files.items()
        ]
        entries.sort(key=lambda entry: entry["path"])
        result = self._post("/git/trees", {
            "base_tree": _sha(base_tree),
            "tree": entries,
        })
        return _sha(result.get("sha"))

    def create_commit(self, tree: str, parent: str, message: str) -> str:
        _check_text(message, 1_024, multiline=True)
        result = self._post("/git/commits", {
            "tree": _sha(tree), "parents": [_sha(parent)], "message": message,
        })
        return _sha(result.get("sha"))

    def create_branch(self, branch: str, sha: str) -> None:
        _check_repair_branch(branch)
        result = self._post("/git/refs", {"ref": f"refs/heads/{branch}", "sha": _sha(sha)})
        if _ref_sha(result, branch) != sha:
            raise GitHubError("GitHub repair branch does not match the requested commit")

    def find_pulls(self, branch: str) -> list[dict]:
        _check_repair_branch(branch)
        query = urlencode({
            "state": "all", "head": f"{self._owner}:{branch}", "per_page": _PULL_PAGE_SIZE,
        })
        result = _decode_json(self._get(f"/pulls?{query}"))
        if not isinstance(result, list) or len(result) > _PULL_PAGE_SIZE:
            raise GitHubError("GitHub pull request lookup returned an invalid page")
        return [_object(pull) for pull in result]

    def create_pull(self, branch: str, base: str, title: str, body: str) -> dict:
        _check_repair_branch(branch)
        _check_base_branch(base)
        _check_text(title, 200)
        _check_text(body, 8_192, multiline=True)
        return self._post("/pulls", {
            "head": branch, "base": base, "title": title, "body": body,
        })

    def _get_object(self, suffix: str) -> dict:
        return _json_object(self._get(suffix))

    def _get(self, suffix: str) -> bytes:
        response = self._http._request(
            "GET", API_ORIGIN + self._path + suffix, token=self._http._authorization(),
        )
        _expect(response, 200)
        return response.body

    def _post(self, suffix: str, payload: dict) -> dict:
        response = self._http._request(
            "POST", API_ORIGIN + self._path + suffix, token=self._http._authorization(),
            body=json.dumps(payload),
        )
        _expect(response, 201)
        return _json_object(response.body)
