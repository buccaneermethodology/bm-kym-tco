from __future__ import annotations

import copy
import hashlib
import json
import os
import shutil
import tempfile
import ctypes
import sys
import stat
import secrets
from contextvars import ContextVar
from pathlib import Path
from typing import Any

from .common import ContractError, digest_bytes, digest_value, load_json, next_revision, project_root, utc_now
from .kym_ops import build_delta, reader_manifest_digest, render_kym, semantic_validate_kym, source_closure_digest
from .semantic_risk import audit_kym_candidate, _captured_analysis_view
from .reader_markdown import audit_reader_markdown
from .validation import validate_document


CLAIM_CEILING = "repo-local KYM candidate package only; candidate_not_approved; no semantic correctness, approval, receipt, release, or production readiness"
CASE_FINGERPRINTS = {"PACKAGE_CANDIDATE_SCHEMA_INVALID": "e852134b904f2489f2e71758082acfd8c1762b3d650cbf3d3f79412b89d1cffb", "PACKAGE_AUDIT_BLOCKER": "735ffebc97c2a684ea176131094ae528549d88d170463f7da872b3ccc74aa6cf"}


class ProtectedReadError(ContractError):
    pass


def _json_bytes(value: Any) -> bytes:
    return (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def _axes(execution: str, candidate: str, audit: str) -> dict[str, str]:
    return {"environment_status": "ready", "package_execution_status": execution, "candidate_status": candidate, "verification_status": "not_run", "audit_status": audit, "approval_status": "not_requested"}


def _package_dir(workspace: Path, root: Path, package_id: str, requested: Path | None) -> Path:
    reports = (root / "reports").resolve()
    target = reports / "kym-packages" / package_id if requested is None else (workspace.resolve() / requested).resolve()
    if requested is not None and (requested.is_absolute() or ".." in requested.parts):
        raise ContractError("package-dir 必须是 workspace 内 reports 相对路径")
    if target == reports or reports not in target.parents:
        raise ContractError("package-dir 必须位于 .kym-tco/<product-id>/reports/**")
    return target


def _command(step: str, argv: list[str], exit_code: int, summary: str, evidence_path: str | None) -> dict[str, Any]:
    return {"step": step, "argv": argv, "cwd": "workspace", "exit_code": exit_code, "stdout_summary": summary, "stderr_summary": "", "evidence_path": evidence_path, "engine_identity": "in_process_shared_function", "shell": False}


def _evidence_input_path(path: Path, workspace: Path) -> str:
    try:
        return path.resolve().relative_to(workspace).as_posix()
    except ValueError:
        return f"<external-input>/{path.name}"


def _assert_read_allowed(path: Path, workspace: Path, label: str) -> Path:
    resolved = path.resolve()
    try:
        relative = resolved.relative_to(workspace)
    except ValueError:
        raise ProtectedReadError(f"{label} 必须位于 workspace 内")
    lowered = [part.lower() for part in relative.parts]
    protected_tokens = {"approval", "approvals", "receipt", "receipts", "authorization", "authorizations"}
    protected = (
        ".git" in lowered or bool(protected_tokens & set(lowered))
        or (lowered and lowered[0] == "dashboard")
        or (len(lowered) >= 2 and lowered[0] == "kb" and lowered[1] == "data")
    )
    if protected:
        raise ProtectedReadError(f"{label} 不得读取 approval/receipt/authorization 或治理真源 surface")
    return resolved


def _seal_manifest(manifest: dict[str, Any]) -> dict[str, Any]:
    projection = copy.deepcopy(manifest)
    projection["self_integrity"]["digest"] = None
    manifest["self_integrity"]["digest"] = digest_value(projection)
    return manifest


def _assert_source_reads_allowed(candidate: dict[str, Any], root: Path, workspace: Path) -> None:
    refs = candidate.get("source_manifest_refs")
    if not isinstance(refs, list):
        return
    for ref in refs:
        if not isinstance(ref, str):
            continue
        manifest_path = _assert_read_allowed(root / ref, workspace, "source manifest")
        manifest = load_json(manifest_path)
        snapshot_ref = manifest.get("snapshot_ref")
        if isinstance(snapshot_ref, str):
            _assert_read_allowed(root / snapshot_ref, workspace, "source snapshot")
        chunks = manifest.get("chunks")
        if isinstance(chunks, list):
            for chunk in chunks:
                if isinstance(chunk, dict) and isinstance(chunk.get("ref"), str):
                    _assert_read_allowed(root / chunk["ref"], workspace, "source chunk")


def _failure_manifest(package_id: str, product_id: str, result: str, code: str, axes: dict[str, str], command: dict[str, Any]) -> dict[str, Any]:
    manifest = {"schema": "kym_tco.kym_package_manifest.v1", "package_id": package_id, "product_id": product_id, "state_axes": axes, "result": result, "finding_code": code, "case_fingerprint": CASE_FINGERPRINTS.get(code), "command_evidence": [command], "artifact_index": None, "self_integrity": {"path": "package-manifest.json", "path_scope": "package_dir", "digest": "sha256:" + "0" * 64, "digest_algorithm": "sha256_canonical_json_without_self_integrity_digest", "checksum_ref": "package-manifest.sha256", "producer": "package-manifest", "candidate_boundary": "candidate_not_approved"}, "claim_ceiling": CLAIM_CEILING}
    return _seal_manifest(manifest)


def _publish_failure(target: Path, manifest: dict[str, Any], extra_files: dict[str, bytes] | None = None) -> None:
    if target.exists():
        raise ContractError(f"package-dir 已存在，禁止覆盖: {target}")
    stage = target.parent / f".{target.name}.staging"
    if stage.exists():
        raise ContractError(f"package staging 已存在: {stage}")
    try:
        stage.mkdir(parents=True)
        for name, raw_file in (extra_files or {}).items():
            (stage / name).write_bytes(raw_file)
        raw = _json_bytes(manifest)
        (stage / "package-manifest.json").write_bytes(raw)
        (stage / "package-manifest.sha256").write_text(digest_bytes(raw) + "\n", encoding="utf-8")
        validate_document("kym_package_manifest", json.loads(raw))
        os.replace(stage, target)
    except Exception:
        shutil.rmtree(stage, ignore_errors=True)
        raise


def _policy_blocked_result(
    target: Path,
    package_id: str,
    product_id: str,
    argv: list[str],
    exc: ProtectedReadError,
) -> dict[str, Any]:
    manifest = _failure_manifest(
        package_id,
        product_id,
        "policy_blocked",
        "PACKAGE_PROTECTED_READ_FORBIDDEN",
        _axes("blocked", "not_generated", "not_run"),
        _command("read-policy", argv, 1, str(exc), "package-manifest.json"),
    )
    try:
        _publish_failure(target, manifest)
        return {**manifest, "package_dir": str(target)}
    except (ContractError, OSError):
        return {**manifest, "package_dir": None}


_analysis_publish_binding = ContextVar('kym_analysis_publish_binding', default=None)


def _publish_directory_no_replace(stage: Path, target: Path) -> None:
    """同文件系统目录的原子无覆盖发布；未知原语明确失败。"""
    libc = ctypes.CDLL(None, use_errno=True)
    binding = _analysis_publish_binding.get()
    if binding is not None and (stage, target) != binding[:2]:
        raise ContractError('ANALYSIS_PUBLISH_PATH_DRIFT')
    if sys.platform == 'darwin':
        fn = getattr(libc, 'renameatx_np' if binding else 'renamex_np', None)
        if fn is None:
            raise ContractError('ANALYSIS_ATOMIC_PUBLISH_UNSUPPORTED')
        if binding:
            fn.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
            result = fn(binding[2], os.fsencode(stage.name), binding[3], os.fsencode(target.name), 4)
        else:
            fn.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint]
            result = fn(os.fsencode(stage), os.fsencode(target), 4)
    elif sys.platform.startswith('linux'):
        fn = getattr(libc, 'renameat2', None)
        if fn is None:
            raise ContractError('ANALYSIS_ATOMIC_PUBLISH_UNSUPPORTED')
        fn.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
        result = fn(binding[2], os.fsencode(stage.name), binding[3], os.fsencode(target.name), 1) if binding else fn(-100, os.fsencode(stage), -100, os.fsencode(target), 1)
    else:
        raise ContractError('ANALYSIS_ATOMIC_PUBLISH_UNSUPPORTED')
    if result != 0:
        code = ctypes.get_errno()
        raise OSError(code, os.strerror(code), str(target))


def _analysis_package_dir(workspace, root, package_id, requested):
    reports = root / 'reports'
    if requested is None:
        target = reports / 'kym-packages' / package_id
    else:
        if requested.is_absolute() or '..' in requested.parts:
            raise ContractError('package-dir必须是workspace内reports相对路径')
        lexical = workspace / requested
        if os.path.lexists(lexical):
            raise ContractError('ANALYSIS_PACKAGE_TARGET_EXISTS: 禁止覆盖或复用已有目标')
        target = lexical
    if reports not in target.parents or os.path.lexists(target):
        raise ContractError('ANALYSIS_PACKAGE_TARGET_EXISTS: 目标必须未占用且位于reports内')
    return target


def _directory_flags():
    if not hasattr(os, 'O_DIRECTORY') or not hasattr(os, 'O_NOFOLLOW'):
        raise ContractError('ANALYSIS_ATOMIC_PUBLISH_UNSUPPORTED')
    return os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW


def _open_beneath(directory_fd, parts, *, create=False):
    fd = os.dup(directory_fd)
    try:
        for part in parts:
            if part in ('', '.', '..') or '/' in part:
                raise ContractError('ANALYSIS_OUTPUT_PATH')
            if create:
                try:
                    os.mkdir(part, dir_fd=fd)
                except FileExistsError:
                    pass
            child = os.open(part, _directory_flags(), dir_fd=fd)
            os.close(fd)
            fd = child
        return fd
    except BaseException:
        os.close(fd)
        raise


def _inode(info):
    return info.st_dev, info.st_ino


def _identity_at(fd, name):
    try:
        return os.stat(name, dir_fd=fd, follow_symlinks=False)
    except FileNotFoundError:
        return None


def _clear_owned_directory(fd):
    for name in os.listdir(fd):
        info = _identity_at(fd, name)
        if info is None:
            continue
        if stat.S_ISDIR(info.st_mode):
            child = os.open(name, _directory_flags(), dir_fd=fd)
            try:
                if _inode(os.fstat(child)) != _inode(info):
                    continue
                _clear_owned_directory(child)
            finally:
                os.close(child)
            actual = _identity_at(fd, name)
            if actual is not None and _inode(actual) == _inode(info):
                os.rmdir(name, dir_fd=fd)
        else:
            os.unlink(name, dir_fd=fd)


def _remove_owned_directory_at(fd, name, identity):
    info = _identity_at(fd, name)
    if info is None or not stat.S_ISDIR(info.st_mode) or _inode(info) != identity:
        return
    child = os.open(name, _directory_flags(), dir_fd=fd)
    try:
        if _inode(os.fstat(child)) != identity:
            return
        _clear_owned_directory(child)
    finally:
        os.close(child)
    actual = _identity_at(fd, name)
    if actual is not None and _inode(actual) == identity:
        os.rmdir(name, dir_fd=fd)


class _AnalysisOutputBoundary:
    """仅analysis输出使用：父链无链接，操作绑定已核目录FD。"""
    def __init__(self, workspace, paths):
        self.workspace = workspace
        self.paths = paths
        self.identities = {}
        self.fds = {}
        self.check()

    def check(self):
        for path in self.paths:
            try:
                relative = path.relative_to(self.workspace)
            except ValueError:
                raise ContractError('ANALYSIS_OUTPUT_PATH: 输出父目录不在workspace内')
            current = self.workspace
            for part in (None, *relative.parts):
                if part is not None:
                    current = current / part
                try:
                    info = current.lstat()
                except FileNotFoundError:
                    if current in self.identities:
                        raise ContractError('ANALYSIS_OUTPUT_PARENT_CHANGED: '+str(current))
                    break
                if not stat.S_ISDIR(info.st_mode):
                    raise ContractError('ANALYSIS_OUTPUT_PARENT_FORBIDDEN: '+str(current))
                identity = _inode(info)
                if current in self.identities and self.identities[current] != identity:
                    raise ContractError('ANALYSIS_OUTPUT_PARENT_CHANGED: '+str(current))
                self.identities[current] = identity

    def directory(self, path):
        self.check()
        if path not in self.fds:
            root_fd = os.open(self.workspace, _directory_flags())
            try:
                if _inode(os.fstat(root_fd)) != self.identities[self.workspace]:
                    raise ContractError('ANALYSIS_OUTPUT_PARENT_CHANGED')
                fd = _open_beneath(root_fd, path.relative_to(self.workspace).parts, create=True)
            finally:
                os.close(root_fd)
            try:
                self.check()
                if _inode(os.fstat(fd)) != self.identities[path]:
                    raise ContractError('ANALYSIS_OUTPUT_PARENT_CHANGED: '+str(path))
            except BaseException:
                os.close(fd)
                raise
            self.fds[path] = fd
        return self.fds[path]

    def close(self):
        for fd in self.fds.values():
            os.close(fd)
        self.fds.clear()


class _AnalysisStage:
    def __init__(self, boundary, target):
        self.boundary = boundary
        self.parent_fd = boundary.directory(target.parent)
        self.path = target.parent / ('.'+target.name+'.'+secrets.token_hex(12)+'.staging')
        self.fd = None
        try:
            os.mkdir(self.path.name, 0o700, dir_fd=self.parent_fd)
            self.fd = os.open(self.path.name, _directory_flags(), dir_fd=self.parent_fd)
            self.identity = _inode(os.fstat(self.fd))
            self.require()
        except BaseException:
            try:
                if self.fd is not None:
                    self.cleanup(target, published=False)
            finally:
                if self.fd is not None:
                    os.close(self.fd)
                boundary.close()
            raise

    def require(self):
        self.boundary.check()
        info = _identity_at(self.parent_fd, self.path.name)
        if info is None or not stat.S_ISDIR(info.st_mode) or _inode(info) != self.identity:
            raise ContractError('ANALYSIS_PACKAGE_STAGE_OWNERSHIP')

    def write(self, rel, raw):
        path = Path(rel)
        if path.is_absolute() or '..' in path.parts:
            raise ContractError('ANALYSIS_OUTPUT_PATH')
        fd = _open_beneath(self.fd, path.parts[:-1], create=True)
        try:
            file_fd = os.open(path.name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o666, dir_fd=fd)
            with os.fdopen(file_fd, 'wb') as stream:
                stream.write(raw)
        finally:
            os.close(fd)

    def read(self, rel):
        path = Path(rel)
        fd = _open_beneath(self.fd, path.parts[:-1])
        try:
            return _read_at(fd, path.name)
        finally:
            os.close(fd)

    def move_payload(self, rel):
        path = Path(rel)
        source_fd = _open_beneath(self.fd, ('payload', *path.parts[:-1]))
        try:
            target_fd = _open_beneath(self.fd, path.parts[:-1], create=True)
            try:
                if _identity_at(target_fd, path.name) is not None:
                    raise ContractError('ANALYSIS_PAYLOAD_CONFLICT')
                os.rename(path.name, path.name, src_dir_fd=source_fd, dst_dir_fd=target_fd)
            finally:
                os.close(target_fd)
        finally:
            os.close(source_fd)

    def remove_payload(self):
        fd = _open_beneath(self.fd, ('payload',))
        try:
            _clear_owned_directory(fd)
        finally:
            os.close(fd)
        os.rmdir('payload', dir_fd=self.fd)

    def cleanup(self, target, *, published):
        # 只清理持有的原stage inode；不跟随被替换的可见父链。
        _clear_owned_directory(self.fd)
        _remove_owned_directory_at(self.parent_fd, self.path.name, self.identity)
        if published:
            _remove_owned_directory_at(self.parent_fd, target.name, self.identity)

    def close(self):
        os.close(self.fd)
        self.boundary.close()


def _read_at(fd, name):
    file_fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW, dir_fd=fd)
    with os.fdopen(file_fd, 'rb') as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise ContractError('ANALYSIS_OUTPUT_FILE_TYPE')
        return stream.read()


def _analysis_policy_blocked_result(package_id, product_id, argv, exc):
    manifest = _failure_manifest(package_id, product_id, 'policy_blocked',
        'PACKAGE_PROTECTED_READ_FORBIDDEN', _axes('blocked', 'not_generated', 'not_run'),
        _command('read-policy', argv, 1, str(exc), None))
    return {**manifest, 'package_dir': None}


def _owned_directory(path, identity):
    try:
        info = path.lstat()
    except OSError:
        return False
    return stat.S_ISDIR(info.st_mode) and (info.st_dev, info.st_ino) == identity


def build_kym_candidate_package(workspace: Path, product_id: str, candidate_path: Path,
        base_path: Path | None = None, package_dir: Path | None = None, *,
        target_review_context=None, analysis_bundle=None) -> dict[str, Any]:
    if analysis_bundle is None:
        return _build_kym_candidate_package(workspace, product_id, candidate_path, base_path,
            package_dir, target_review_context=target_review_context)
    with _captured_analysis_view(workspace, product_id, analysis_bundle) as (_, source_root, _, policy_digest):
        return _build_kym_candidate_package(workspace, product_id, candidate_path, base_path,
            package_dir, target_review_context=target_review_context, analysis_bundle=analysis_bundle,
            _source_root=source_root, _policy_digest=policy_digest)


def _build_kym_candidate_package(workspace: Path, product_id: str, candidate_path: Path, base_path: Path | None = None, package_dir: Path | None = None, *, target_review_context=None, analysis_bundle=None, _source_root=None, _policy_digest=None) -> dict[str, Any]:
    workspace = workspace.resolve()
    root = project_root(workspace, product_id)
    source_root = _source_root or root
    captured = {item.role: item.raw for item in analysis_bundle.components} if analysis_bundle is not None else {}
    argv = ["kym", "package-candidate", "--product-id", product_id, "--candidate", _evidence_input_path(candidate_path, workspace)]
    if base_path is not None:
        argv.extend(["--base", _evidence_input_path(base_path, workspace)])
    if package_dir is not None:
        argv.extend(["--package-dir", package_dir.as_posix()])
    fallback_id = "kym-package-" + hashlib.sha256(str(candidate_path).encode("utf-8")).hexdigest()[:12]
    boundary = None
    if analysis_bundle is not None:
        from .analysis_transport import analysis_package_id
        package_id = analysis_package_id(analysis_bundle)
        target = _analysis_package_dir(workspace, root, package_id, package_dir)
        parents = [root / 'kym/revisions', root / 'kym/views', root / 'reports', target.parent]
        if base_path is not None:
            parents.append(root / 'kym/deltas')
        boundary = _AnalysisOutputBoundary(workspace, parents)
        argv.extend(['--analysis-index', analysis_bundle.index.relative_path])
    try:
        candidate_resolved = _assert_read_allowed(candidate_path, workspace, "candidate")
    except ProtectedReadError as exc:
        if analysis_bundle is not None:
            return _analysis_policy_blocked_result(package_id, product_id, argv, exc)
        target = _package_dir(workspace, root, fallback_id, package_dir)
        return _policy_blocked_result(target, fallback_id, product_id, argv, exc)
    raw_candidate = captured['draft'] if analysis_bundle is not None else candidate_resolved.read_bytes()
    if analysis_bundle is None:
        package_id = "kym-package-" + hashlib.sha256(raw_candidate).hexdigest()[:12]
        target = _package_dir(workspace, root, package_id, package_dir)
    def fail_result(manifest, extras=None):
        if analysis_bundle is not None:
            return {**manifest, 'package_dir': None}
        try:
            _publish_failure(target, manifest, extras)
            return {**manifest, 'package_dir': str(target)}
        except (ContractError, OSError):
            return {**manifest, 'package_dir': None}
    try:
        base_resolved = _assert_read_allowed(base_path, workspace, "base") if base_path else None
    except ProtectedReadError as exc:
        if analysis_bundle is not None:
            return _analysis_policy_blocked_result(package_id, product_id, argv, exc)
        return _policy_blocked_result(target, package_id, product_id, argv, exc)
    try:
        candidate = json.loads(raw_candidate) if analysis_bundle is not None else load_json(candidate_resolved)
    except (ContractError, OSError, ValueError) as exc:
        manifest = _failure_manifest(package_id, product_id, "candidate_schema_invalid", "PACKAGE_CANDIDATE_SCHEMA_INVALID", _axes("failed", "invalid_candidate", "not_run"), _command("validate", argv, 2, str(exc), "package-manifest.json"))
        return fail_result(manifest)
    try:
        if analysis_bundle is None:
            _assert_source_reads_allowed(candidate, root, workspace)
    except ProtectedReadError as exc:
        return _policy_blocked_result(target, package_id, product_id, argv, exc)
    try:
        semantic_validate_kym(candidate, source_root)
    except (ContractError, OSError, ValueError) as exc:
        manifest = _failure_manifest(package_id, product_id, "candidate_schema_invalid", "PACKAGE_CANDIDATE_SCHEMA_INVALID", _axes("failed", "invalid_candidate", "not_run"), _command("validate", argv, 2, str(exc), "package-manifest.json"))
        return fail_result(manifest)

    if base_resolved is not None:
        try:
            base_for_policy = json.loads(captured['base']) if analysis_bundle is not None else load_json(base_resolved)
            if analysis_bundle is None:
                _assert_source_reads_allowed(base_for_policy, root, workspace)
        except ProtectedReadError as exc:
            return _policy_blocked_result(target, package_id, product_id, argv, exc)

    audit = audit_kym_candidate(workspace, product_id, candidate_resolved, base_resolved,
        target_review_context=target_review_context, analysis_bundle=analysis_bundle)
    if analysis_bundle is not None and audit['analysis']['runtime_policy_digest'] != _policy_digest:
        raise ContractError('ANALYSIS_POLICY_DRIFT: 运行配置在审计和封包间变化')
    analysis_audit = None
    if analysis_bundle is not None:
        from .analysis_transport import audit_bundle
        analysis_audit = audit_bundle(analysis_bundle)
    blockers = [item for item in audit["findings"] if item.get("severity") == "error" or (item.get("confidence") == "high" and item.get("resolution_required") is True)]
    if blockers:
        manifest = _failure_manifest(package_id, product_id, "candidate_audit_blocked", "PACKAGE_AUDIT_BLOCKER", _axes("blocked", "candidate_not_approved", "blocker"), _command("lint-audit", argv, 1, f"{len(blockers)} blocking findings", "audit.json"))
        return fail_result(manifest, {"audit.json": _json_bytes(audit)})

    base = None
    normalized = copy.deepcopy(candidate)
    revision = "r001"
    delta = None
    if base_path is not None:
        base = json.loads(captured['base']) if analysis_bundle is not None else load_json(base_resolved)
        if analysis_bundle is None:
            _assert_source_reads_allowed(base, root, workspace)
        semantic_validate_kym(base, source_root, enforce_template=False)
        if normalized.get("base_revision") != base["revision"]:
            raise ContractError("candidate.base_revision 与 base revision 不一致")
        revision_inputs = list((root / "kym/revisions").glob("kym-r*.json"))
        if analysis_bundle is not None:
            # 显式捕获的真实base同样限定新编号，不能在新store复用其ID。
            revision_inputs.append(Path("kym-" + base["revision"] + ".json"))
        revision = next_revision(revision_inputs)
    elif list((root / "kym/revisions").glob("kym-r*.json")):
        raise ContractError("已有 revision；package-candidate 必须提供 --base")
    normalized["revision"] = revision
    normalized["base_revision"] = base["revision"] if base else None
    normalized["created_at"] = utc_now()
    semantic_validate_kym(normalized, source_root)
    if target_review_context is not None:
        from .target_source_interpretation import verified_profile_ids
        verified_profile_ids(target_review_context,workspace,product_id,normalized)
    if base is not None:
        delta = build_delta(base, normalized)
    render_options = {'analysis_projection': analysis_audit.relations_projection} if analysis_audit is not None else {}
    reader = render_kym(normalized, source_root, **render_options).encode("utf-8")
    reader_audit = audit_reader_markdown(reader.decode("utf-8"), expected=render_kym(normalized, source_root, **render_options))
    if reader_audit["error_count"]:
        manifest = _failure_manifest(
            package_id,
            product_id,
            "candidate_audit_blocked",
            "PACKAGE_AUDIT_BLOCKER",
            _axes("blocked", "candidate_not_approved", "blocker"),
            _command("reader-markdown", argv, 1, "noncanonical reader Markdown", "reader-audit.json"),
        )
        return fail_result(manifest, {"reader-audit.json": _json_bytes(reader_audit)})
    closure = source_closure_digest(normalized, source_root)
    revision_rel = f"kym/revisions/kym-{revision}.json"
    reader_rel = f"kym/views/kym-{revision}.md"
    delta_rel = f"kym/deltas/{base['revision']}-to-{revision}.json" if base else None
    lineage = {"schema": "kym_tco.kym_package_lineage.v1", "lineage_kind": "revision" if base else "initial", "base_revision": base["revision"] if base else None, "base_digest": digest_value(base) if base else None, "candidate_digest": digest_value(normalized), "source_closure_digest": closure, "delta_status": "present" if delta else "not_applicable_initial_revision", "delta_ref": delta_rel, "delta_digest": digest_value(delta) if delta else None}
    validate_document("kym_package_lineage", lineage)
    source_inventory = {
        "schema": "kym_tco.kym_package_source_manifest.v1",
        "digest_kind": "manifest_content_excluding_ingested_at",
        "sources": [
            {"path": ref, "digest": reader_manifest_digest(load_json(source_root / ref))}
            for ref in normalized["source_manifest_refs"]
        ],
        "source_closure_digest": closure,
    }
    validation_report = {"status": "passed", "candidate_digest": digest_value(normalized), "revision": revision}
    payloads: dict[str, tuple[bytes, str]] = {
        revision_rel: (_json_bytes(normalized), "store-revision"), reader_rel: (reader, "render-reader"),
        "source-manifest.json": (_json_bytes(source_inventory), "source-closure"), "validation.json": (_json_bytes(validation_report), "validate"),
        "audit.json": (_json_bytes(audit), "lint-audit"), "reader-audit.json": (_json_bytes(reader_audit), "reader-markdown"), "lineage.json": (_json_bytes(lineage), "lineage"),
    }
    if target_review_context is not None:
        from .target_source_interpretation import package_evidence
        for rel,raw in package_evidence(target_review_context,workspace,product_id,normalized).items():
            payloads[rel]=(raw,'host-target-source-input')
    if delta is not None and delta_rel is not None:
        payloads[delta_rel] = (_json_bytes(delta), "build-delta")
    if analysis_bundle is not None:
        from .analysis_transport import audit_bundle, package_payloads
        analysis_audit = audit_bundle(analysis_bundle)
        for rel, raw, producer in package_payloads(analysis_bundle, analysis_audit,
                normalized_raw=payloads[revision_rel][0], lineage_raw=payloads['lineage.json'][0],
                revision_ref=revision_rel):
            if rel in payloads or Path(rel).is_absolute() or '..' in Path(rel).parts:
                raise ContractError('ANALYSIS_PAYLOAD_CONFLICT: 分析输出路径冲突')
            payloads[rel] = (raw, producer)
        payloads['analysis/runtime-policy.json'] = ((source_root / 'config.json').read_bytes(), 'analysis-runtime-policy')
    canonical_paths = {revision_rel, reader_rel, *([delta_rel] if delta_rel else [])}
    artifacts = [{"path": path, "path_scope": "product_root" if path in canonical_paths else "package_dir", "digest": digest_bytes(raw), "producer": producer, "candidate_boundary": "candidate_not_approved"} for path, (raw, producer) in sorted(payloads.items())]
    index = {"schema": "kym_tco.kym_package_artifact_index.v1", "package_id": package_id, "artifacts": artifacts}
    validate_document("kym_package_artifact_index", index)
    index_raw = _json_bytes(index)
    commands = [_command("validate", argv, 0, "schema and semantics passed", "validation.json"), _command("lint-audit", argv, 0, "shared audit engine passed", "audit.json"), _command("reader-markdown", argv, 0, "canonical grammar and rerender bytes passed", "reader-audit.json"), _command("publish", argv, 0, "staged payload ready", "artifact-index.json")]
    manifest = {"schema": "kym_tco.kym_package_manifest.v1", "package_id": package_id, "product_id": product_id, "state_axes": _axes("completed", "candidate_not_approved", "passed"), "result": "candidate_package_ready", "finding_code": None, "case_fingerprint": None, "command_evidence": commands, "artifact_index": {"path": "artifact-index.json", "path_scope": "package_dir", "digest": digest_bytes(index_raw), "producer": "artifact-index", "candidate_boundary": "candidate_not_approved"}, "self_integrity": {"path": "package-manifest.json", "path_scope": "package_dir", "digest": "sha256:" + "0" * 64, "digest_algorithm": "sha256_canonical_json_without_self_integrity_digest", "checksum_ref": "package-manifest.sha256", "producer": "package-manifest", "candidate_boundary": "candidate_not_approved"}, "claim_ceiling": CLAIM_CEILING}
    _seal_manifest(manifest)
    validate_document("kym_package_manifest", manifest)
    manifest_raw = _json_bytes(manifest)
    if target.exists():
        raise ContractError(f"package-dir 已存在，禁止覆盖: {target}")
    stage_io = None
    if analysis_bundle is not None:
        try:
            stage_io = _AnalysisStage(boundary, target)
        except (ContractError, OSError) as exc:
            boundary.close()
            failure = _failure_manifest(package_id, product_id, 'publish_failed', 'PACKAGE_PUBLISH_FAILED', _axes('failed', 'candidate_not_approved', 'passed'), _command('publish', argv, 2, str(exc), None))
            return {**failure, 'package_dir': None}
        stage = stage_io.path
    else:
        stage = target.parent / f".{target.name}.staging"
        if stage.exists():
            raise ContractError(f"package staging 已存在: {stage}")
        stage.mkdir(parents=True)
    stage_identity = stage_io.identity if stage_io is not None else (stage.stat().st_dev, stage.stat().st_ino)
    def require_stage():
        if stage_io is not None:
            stage_io.require()
    published: list = []
    canonical_identities = {}
    published_directory = False
    try:
        for rel, (raw, _) in payloads.items():
            require_stage()
            if stage_io is not None:
                stage_io.write('payload/'+rel, raw)
                staged_raw = stage_io.read('payload/'+rel)
            else:
                staged = stage / "payload" / rel
                staged.parent.mkdir(parents=True, exist_ok=True)
                staged.write_bytes(raw)
                staged_raw = staged.read_bytes()
            if digest_bytes(staged_raw) != digest_bytes(raw):
                raise ContractError(f"staging readback digest mismatch: {rel}")
        if target_review_context is not None:
            from .target_source_interpretation import verified_profile_ids,package_evidence
            staged_candidate=json.loads(stage_io.read('payload/'+revision_rel)) if stage_io is not None else load_json(stage/'payload'/revision_rel)
            verified_profile_ids(target_review_context,workspace,product_id,staged_candidate)
            for rel,raw in package_evidence(target_review_context,workspace,product_id,staged_candidate).items():
                actual_raw = stage_io.read('payload/'+rel) if stage_io is not None else (stage/'payload'/rel).read_bytes()
                if actual_raw!=raw:
                    raise ContractError('Target staging control evidence 漂移')
        require_stage()
        if stage_io is not None:
            stage_io.write('artifact-index.json', index_raw)
            stage_io.write('package-manifest.json', manifest_raw)
            stage_io.write('package-manifest.sha256', (digest_bytes(manifest_raw)+'\n').encode('utf-8'))
        else:
            (stage / "artifact-index.json").write_bytes(index_raw)
            (stage / "package-manifest.json").write_bytes(manifest_raw)
            (stage / "package-manifest.sha256").write_text(digest_bytes(manifest_raw) + "\n", encoding="utf-8")
        canonical_fds = {}
        for rel in canonical_paths:
            destination = root / rel
            if stage_io is not None:
                fd = boundary.directory(destination.parent)
                canonical_fds[rel] = fd
                occupied = _identity_at(fd, destination.name) is not None
            else:
                occupied = destination.exists()
            if occupied:
                raise ContractError(f"canonical artifact 已存在，禁止覆盖: {destination}")
        for rel in canonical_paths:
            destination = root / rel
            if analysis_bundle is not None:
                require_stage()
                source_fd = _open_beneath(stage_io.fd, ('payload', *Path(rel).parts[:-1]))
                fd = canonical_fds[rel]
                try:
                    original = _identity_at(source_fd, destination.name)
                    if original is None or not stat.S_ISREG(original.st_mode):
                        raise ContractError('ANALYSIS_CANONICAL_OWNERSHIP')
                    identity = _inode(original)
                    os.link(destination.name, destination.name, src_dir_fd=source_fd, dst_dir_fd=fd, follow_symlinks=False)
                    published.append((fd, destination.name, identity))
                    canonical_identities[rel] = identity
                    actual = _identity_at(fd, destination.name)
                    if actual is None or not stat.S_ISREG(actual.st_mode) or _inode(actual) != identity:
                        raise ContractError('ANALYSIS_CANONICAL_OWNERSHIP')
                    os.unlink(destination.name, dir_fd=source_fd)
                finally:
                    os.close(source_fd)
                boundary.check()
                actual_raw = _read_at(fd, destination.name)
            else:
                destination.parent.mkdir(parents=True, exist_ok=True)
                os.replace(stage / 'payload' / rel, destination)
                actual_raw = destination.read_bytes()
            if actual_raw != payloads[rel][0]:
                raise ContractError(f"canonical readback byte mismatch: {rel}")
            if analysis_bundle is None:
                published.append(destination)
        for rel in set(payloads) - canonical_paths:
            require_stage()
            if stage_io is not None:
                stage_io.move_payload(rel)
            else:
                destination = stage / rel
                destination.parent.mkdir(parents=True, exist_ok=True)
                os.replace(stage / "payload" / rel, destination)
        require_stage()
        if stage_io is not None:
            stage_io.remove_payload()
        else:
            shutil.rmtree(stage / "payload", ignore_errors=True)
        if analysis_bundle is not None:
            require_stage()
            token = _analysis_publish_binding.set((stage, target, stage_io.parent_fd, stage_io.parent_fd))
            try:
                _publish_directory_no_replace(stage, target)
            finally:
                _analysis_publish_binding.reset(token)
            published_directory = True
            boundary.check()
            target_info = _identity_at(stage_io.parent_fd, target.name)
            if target_info is None or not stat.S_ISDIR(target_info.st_mode) or _inode(target_info) != stage_identity:
                raise ContractError('ANALYSIS_PACKAGE_STAGE_OWNERSHIP')
            if stage_io.read('package-manifest.json') != manifest_raw:
                raise ContractError('ANALYSIS_PUBLISH_READBACK: 最终manifest不符')
            for rel, (raw, _) in payloads.items():
                if rel in canonical_paths:
                    info = _identity_at(canonical_fds[rel], Path(rel).name)
                    if info is None or not stat.S_ISREG(info.st_mode) or _inode(info) != canonical_identities[rel]:
                        raise ContractError('ANALYSIS_CANONICAL_OWNERSHIP')
                actual_raw = _read_at(canonical_fds[rel], Path(rel).name) if rel in canonical_paths else stage_io.read(rel)
                if actual_raw != raw:
                    raise ContractError('ANALYSIS_PUBLISH_READBACK: '+rel)
                if rel in canonical_paths:
                    info = _identity_at(canonical_fds[rel], Path(rel).name)
                    if info is None or _inode(info) != canonical_identities[rel]:
                        raise ContractError('ANALYSIS_CANONICAL_OWNERSHIP')
            boundary.check()
            target_info = _identity_at(stage_io.parent_fd, target.name)
            if target_info is None or _inode(target_info) != stage_identity:
                raise ContractError('ANALYSIS_PACKAGE_STAGE_OWNERSHIP')
        else:
            os.replace(stage, target)
    except Exception as exc:
        for item in reversed(published):
            if isinstance(item, tuple):
                fd, name, identity = item
                actual = _identity_at(fd, name)
                if actual is not None and stat.S_ISREG(actual.st_mode) and _inode(actual) == identity:
                    os.unlink(name, dir_fd=fd)
            else:
                item.unlink(missing_ok=True)
        if stage_io is not None:
            stage_io.cleanup(target, published=published_directory)
        else:
            if _owned_directory(stage, stage_identity):
                shutil.rmtree(stage, ignore_errors=True)
            if published_directory and _owned_directory(target, stage_identity):
                shutil.rmtree(target)
        failure = _failure_manifest(package_id, product_id, "publish_failed", "PACKAGE_PUBLISH_FAILED", _axes("failed", "candidate_not_approved", "passed"), _command("publish", argv, 2, str(exc), None))
        return {**failure, "package_dir": None}
    finally:
        if stage_io is not None:
            stage_io.close()
    return {**manifest, "package_dir": str(target)}
