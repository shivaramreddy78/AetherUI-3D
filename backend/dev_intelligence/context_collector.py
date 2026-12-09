"""Secret-excluding, bounded workspace context collector for Phase 5 AI intelligence."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from backend.schemas.dev_intelligence import ContextCollectionStats
from backend.workspace.fs_guard import WorkspaceSecurityError, resolve_safe_target, validate_project_id
from backend.workspace.storage import WorkspaceManager

MAX_CONTEXT_FILES = 24
MAX_FILE_CONTEXT_BYTES = 16 * 1024
MAX_TOTAL_CONTEXT_BYTES = 48 * 1024

_SENSITIVE_NAMES: frozenset[str] = frozenset(
    {
        ".env",
        ".npmrc",
        ".pypirc",
        ".netrc",
        "id_rsa",
        "id_ed25519",
        "credentials.json",
        "secrets.json",
        "service-account.json",
    }
)
_SENSITIVE_EXTENSIONS: frozenset[str] = frozenset(
    {".pem", ".key", ".p12", ".pfx", ".jks", ".keystore", ".crt", ".env"}
)
_SENSITIVE_SUBSTRINGS: tuple[str, ...] = (
    "secret",
    "credential",
    "private_key",
    "privkey",
    "apikey",
    "api_key",
    "auth_token",
    "access_token",
    "password",
)

_INLINE_SECRET_RULES: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"AIza[0-9A-Za-z\-_]{10,}"), "[REDACTED_GOOGLE_API_KEY]"),
    (re.compile(r"(?i)bearer\s+[A-Za-z0-9._\-]{8,}"), "Bearer [REDACTED_TOKEN]"),
    (
        re.compile(
            r"(?is)-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----.*?-----END [A-Z0-9 ]*PRIVATE KEY-----"
        ),
        "[REDACTED_PRIVATE_KEY_BLOCK]",
    ),
    (
        re.compile(
            r"(?i)(\b(?:api[_-]?key|secret|password|passwd|auth[_-]?token|access[_-]?token|x-goog-api-key)\b\s*[:=]\s*['\"])([^'\"]+)(['\"])"
        ),
        r"\1[REDACTED_SECRET]\3",
    ),
    (re.compile(r"/(?:Users|home|private|var/folders)/[^\s'\"<>]+"), "/[REDACTED_HOST_PATH]"),
)

_BINARY_OR_SKIP_EXTENSIONS: frozenset[str] = frozenset(
    {".png", ".jpg", ".jpeg", ".webp", ".gif", ".ico", ".woff", ".woff2", ".ttf", ".zip", ".pdf"}
)


@dataclass(frozen=True, slots=True)
class CollectedWorkspaceFile:
    """In-memory snapshot of one permitted, redacted workspace text file."""

    path: str
    extension: str
    byte_size: int
    raw_content: str
    redacted_content: str
    truncated: bool


@dataclass(frozen=True, slots=True)
class WorkspaceContextBundle:
    """Bounded collection of safe workspace files plus secret-exclusion telemetry."""

    project_id: str
    project_name: str
    project_revision: int
    files: list[CollectedWorkspaceFile]
    excluded_sensitive_paths: list[str]
    stats: ContextCollectionStats


def is_sensitive_path(rel_path: str) -> bool:
    """Return True if rel_path looks like a secret, credential, key, or dotfile."""
    norm = rel_path.strip().replace("\\", "/")
    if not norm:
        return True
    pure = PurePosixPath(norm)
    for part in pure.parts:
        lower = part.lower()
        if lower.startswith("."):
            return True
        if lower in _SENSITIVE_NAMES:
            return True
    name_lower = pure.name.lower()
    if name_lower.startswith(".env"):
        return True
    if pure.suffix.lower() in _SENSITIVE_EXTENSIONS:
        return True
    return any(marker in norm.lower() for marker in _SENSITIVE_SUBSTRINGS)


def redact_sensitive_content(text: str) -> str:
    """Scrub inline API keys, tokens, PEM blocks, and host paths before AI/log use."""
    redacted = text
    for pattern, replacement in _INLINE_SECRET_RULES:
        redacted = pattern.sub(replacement, redacted)
    return redacted


def collect_workspace_context(
    manager: WorkspaceManager,
    project_id: str,
    *,
    max_files: int = MAX_CONTEXT_FILES,
    max_file_bytes: int = MAX_FILE_CONTEXT_BYTES,
    max_total_bytes: int = MAX_TOTAL_CONTEXT_BYTES,
) -> WorkspaceContextBundle:
    """Safely collect bounded, non-sensitive UTF-8 files strictly inside a project's files root."""
    pid = validate_project_id(project_id)
    with manager._lock_for(pid):
        raw_manifest = manager._load_raw_manifest(pid)
        files_root = manager._files_root(pid)
        if files_root.is_symlink():
            raise WorkspaceSecurityError("Workspace directory symlink detected.")
        resolved_root = files_root.resolve()

        candidate_paths: list[str] = []
        excluded_sensitive: list[str] = []
        skipped_other = 0

        if files_root.exists():
            for current_dir, dirnames, filenames in os.walk(resolved_root, followlinks=False):
                dirnames.sort()
                filenames.sort()
                cur = Path(current_dir)
                # Verify zero symlinks anywhere in the directory tree cleanly in one walk.
                safe_dirs: list[str] = []
                for dname in dirnames:
                    dpath = cur / dname
                    if dpath.is_symlink():
                        raise WorkspaceSecurityError("Symlink directory detected inside workspace.")
                    rel_d = dpath.relative_to(resolved_root).as_posix()
                    if dname.startswith(".") or is_sensitive_path(rel_d):
                        excluded_sensitive.append(rel_d)
                    else:
                        safe_dirs.append(dname)
                dirnames[:] = safe_dirs

                for fname in filenames:
                    fpath = cur / fname
                    if fpath.is_symlink():
                        raise WorkspaceSecurityError("Symlink file detected inside workspace.")
                    if fname.startswith(".tmp_aether_"):
                        continue
                    rel_f = fpath.relative_to(resolved_root).as_posix()
                    if is_sensitive_path(rel_f):
                        excluded_sensitive.append(rel_f)
                        continue
                    candidate_paths.append(rel_f)

        collected: list[CollectedWorkspaceFile] = []
        bytes_used = 0
        truncated_bundle = False

        for rel_path in candidate_paths:
            if len(collected) >= max_files:
                skipped_other += 1
                truncated_bundle = True
                continue
            ext = PurePosixPath(rel_path).suffix.lower()
            if ext in _BINARY_OR_SKIP_EXTENSIONS:
                skipped_other += 1
                continue
            try:
                norm_rel, target = resolve_safe_target(
                    files_root,
                    rel_path,
                    is_folder=True,
                    max_depth=manager.config.max_folder_depth,
                )
            except Exception:
                # Non-editable or unusual filename still shouldn't break project scan; mark skipped safely.
                skipped_other += 1
                continue
            if not target.is_file():
                skipped_other += 1
                continue

            raw_bytes = target.read_bytes()
            if b"\x00" in raw_bytes:
                skipped_other += 1
                continue
            try:
                text = raw_bytes.decode("utf-8")
            except UnicodeDecodeError:
                skipped_other += 1
                continue

            redacted = redact_sensitive_content(text)
            encoded_redacted = redacted.encode("utf-8")
            file_truncated = False
            if len(encoded_redacted) > max_file_bytes:
                redacted = encoded_redacted[:max_file_bytes].decode("utf-8", errors="ignore") + "\n...[truncated]..."
                encoded_redacted = redacted.encode("utf-8")
                file_truncated = True
                truncated_bundle = True

            if bytes_used + len(encoded_redacted) > max_total_bytes:
                skipped_other += 1
                truncated_bundle = True
                continue

            bytes_used += len(encoded_redacted)
            collected.append(
                CollectedWorkspaceFile(
                    path=norm_rel,
                    extension=ext,
                    byte_size=len(raw_bytes),
                    raw_content=text,
                    redacted_content=redacted,
                    truncated=file_truncated,
                )
            )

        stats = ContextCollectionStats(
            files_total=len(candidate_paths) + len(excluded_sensitive),
            files_included=len(collected),
            files_excluded_sensitive=len(excluded_sensitive),
            files_skipped_limit_or_binary=skipped_other,
            context_bytes_used=bytes_used,
            max_context_bytes=max_total_bytes,
            truncated=truncated_bundle,
        )
        return WorkspaceContextBundle(
            project_id=pid,
            project_name=str(raw_manifest.get("name", pid)),
            project_revision=int(raw_manifest.get("revision", 1)),  # type: ignore[arg-type]
            files=collected,
            excluded_sensitive_paths=excluded_sensitive,
            stats=stats,
        )
