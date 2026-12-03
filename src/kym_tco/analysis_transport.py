"""显式旁路原件捕获、同源审计和无环绑定；不创建业务批准。"""
from __future__ import annotations
import copy
import hashlib
import json
import re
import sys
import importlib.util
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from urllib.parse import unquote
from importlib import resources
from jsonschema import Draft202012Validator
from .common import ContractError, digest_bytes, digest_value, project_root
from .validation import validate_document, schema_document
from . import revision_relations as rr

_INTERNAL_ROLES = {'input_index', 'reader-kym', 'reader-detail', 'output-binding',
    'package-manifest', 'artifact-index', 'package-checksum', 'lineage'}
_RULE_ENGINE = None


def _rule_assets():
    """只从同一源码candidate或本解释器安装的Skill数据装载；不借全局CLI。"""
    global _RULE_ENGINE
    repo = Path(__file__).resolve().parents[2] / '.codex/skills/build-kym'
    installed = Path(sys.prefix) / 'share/bm-kym-tco/codex/skills/build-kym'
    home = repo if (repo / 'scripts/rule_trace.py').is_file() else installed
    code = home / 'scripts/rule_trace.py'
    schema = home / 'references/rule-trace.schema.json'
    if not code.is_file() or not schema.is_file():
        _fail('ANALYSIS_RULE_ENGINE_MISSING')
    code_raw, schema_raw = code.read_bytes(), schema.read_bytes()
    identity = (str(code), _sha(code_raw))
    if _RULE_ENGINE is None or _RULE_ENGINE[0] != identity:
        spec = importlib.util.spec_from_file_location('_kym_tco_analysis_rule_' + identity[1],code)
        engine = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = engine
        spec.loader.exec_module(engine)
        _RULE_ENGINE = (identity,engine)
    return _RULE_ENGINE[1],code_raw,schema_raw


def _raw(value):
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False) + '\n').encode()


def _sha(raw):
    return hashlib.sha256(raw).hexdigest()


def _json(raw):
    return rr._decode(raw)


def _fail(code, message=''):
    raise ContractError(code + (': ' + message if message else ''))


@dataclass(frozen=True)
class FileSnapshot:
    role: str
    path_scope: str
    relative_path: str
    raw: bytes
    sha256: str


@dataclass(frozen=True)
class CapturedBundle:
    phase: str
    analysis_set_id: str
    product_id: str
    mode: str
    index: FileSnapshot
    components: tuple
    closure_raw: bytes
    closure_sha256: str
    audit_context_raw: bytes
    audit_context_sha256: str


@dataclass(frozen=True)
class BundleAudit:
    report_raw: bytes
    relations_analysis: object
    relations_context: object
    relations_audit: object
    relations_projection: object = None
    rule_context: object = None
    rule_audit: object = None
    rule_projection: object = None

    @property
    def report(self):
        return _json(self.report_raw)


def _path(value):
    if (not isinstance(value, str) or not value or value != unquote(value)
        or value.startswith('/') or '\\' in value or ':' in value or '?' in value or '#' in value
        or any(ord(c) < 32 for c in value) or any(x in ('', '.', '..') for x in value.split('/'))):
        _fail('ANALYSIS_PATH_UNSAFE', str(value))
    return Path(*PurePosixPath(value).parts)


def _read_path(workspace, root, ref, *, scopes=('workspace', 'product_root'), package=None, reader=None):
    if (not isinstance(ref, dict) or set(ref) != {'path_scope', 'path', 'byte_sha256'}
        or not isinstance(ref['byte_sha256'], str) or not re.fullmatch('[0-9a-f]{64}', ref['byte_sha256'])):
        _fail('ANALYSIS_FILE_REF_SHAPE')
    scope = ref['path_scope']
    if scope not in scopes:
        _fail('ANALYSIS_PATH_SCOPE', str(scope))
    roots = {'workspace': workspace, 'product_root': root, 'package_dir': package, 'reader_input': reader}
    base = roots.get(scope)
    if base is None:
        _fail('ANALYSIS_PATH_SCOPE', scope)
    path = (base / _path(ref['path'])).resolve()
    try:
        path.relative_to(base.resolve())
        relative = path.relative_to(workspace.resolve())
    except ValueError:
        _fail('ANALYSIS_PATH_ESCAPE', ref['path'])
    parts = [p.lower() for p in relative.parts]
    protected = {'approval', 'approvals', 'receipt', 'receipts', 'authorization', 'authorizations', '.git'}
    if protected.intersection(parts) or (parts and parts[0] == 'dashboard') or parts[:2] == ['kb', 'data']:
        _fail('ANALYSIS_READ_FORBIDDEN', ref['path'])
    if not path.is_file():
        _fail('ANALYSIS_FILE_MISSING', ref['path'])
    return path


def _requested(workspace, value):
    path = Path(value)
    return (path if path.is_absolute() else workspace / path).resolve()


def _snapshot(role, ref, raw):
    if _sha(raw) != ref['byte_sha256']:
        _fail('ANALYSIS_INPUT_DIGEST_MISMATCH', role)
    return FileSnapshot(role, ref['path_scope'], ref['path'], raw, _sha(raw))


def _roles(bundle):
    if not isinstance(bundle, CapturedBundle):
        _fail('ANALYSIS_BUNDLE_REQUIRED')
    if _sha(bundle.closure_raw) != bundle.closure_sha256 or _sha(bundle.audit_context_raw) != bundle.audit_context_sha256:
        _fail('ANALYSIS_SNAPSHOT_DRIFT')
    if _sha(bundle.index.raw) != bundle.index.sha256:
        _fail('ANALYSIS_INDEX_DRIFT')
    roles = {}
    for snap in bundle.components:
        if not isinstance(snap, FileSnapshot) or snap.role in roles or _sha(snap.raw) != snap.sha256:
            _fail('ANALYSIS_SNAPSHOT_DRIFT')
        roles[snap.role] = snap
    original_index = _json(bundle.index.raw if bundle.phase == 'input-draft' else roles['input_index'].raw)
    validate_document('analysis_input_index', original_index)
    if (bundle.analysis_set_id != original_index['analysis_set_id'] or bundle.product_id != original_index['product_id']
        or bundle.mode != original_index['mode'] or bundle.phase not in ('input-draft','reader-input')):
        _fail('ANALYSIS_BUNDLE_IDENTITY')
    expected = {key: original_index[key] for key in ('draft','base','relations','rule_trace','model','registry') if original_index.get(key) is not None}
    for row in original_index['sources']['raw_artifacts'] + original_index['captures']:
        if row['role'] in expected:
            _fail('ANALYSIS_ROLE_DUPLICATE')
        expected[row['role']] = row['ref']
    metadata = _json(bundle.audit_context_raw)
    if metadata['role_refs'] != expected:
        _fail('ANALYSIS_CAPTURE_BINDING_DRIFT')
    expected_kinds = {key:key for key in ('draft','base','relations','rule_trace','model','registry') if original_index.get(key) is not None}
    expected_kinds.update({row['role']:row['kind'] for row in original_index['sources']['raw_artifacts'] + original_index['captures']})
    expected_aliases = {role:None for role in expected}
    expected_aliases.update({row['role']:row['alias_of'] for row in original_index['captures']})
    if metadata.get('role_kinds') != expected_kinds or metadata.get('aliases') != expected_aliases:
        _fail('ANALYSIS_CAPTURE_BINDING_DRIFT')
    for role, ref in expected.items():
        snap = roles.get(role)
        if snap is None or (snap.path_scope,snap.relative_path,snap.sha256) != (ref['path_scope'],ref['path'],ref['byte_sha256']):
            _fail('ANALYSIS_CAPTURE_BINDING_DRIFT',role)
    allowed = set(expected) | ({'input_index','reader-kym','reader-detail','output-binding','package-manifest','artifact-index','package-checksum','lineage'} if bundle.phase == 'reader-input' else set())
    if set(roles) != allowed:
        _fail('ANALYSIS_CAPTURE_ROLE_SET')
    closure = _closure_from_roles(_json(roles['draft'].raw),original_index,roles)
    if _raw(closure) != bundle.closure_raw:
        _fail('ANALYSIS_SOURCE_CLOSURE_MISMATCH')
    if 'base' in roles:
        _closure_from_roles(_json(roles['base'].raw),original_index,roles,check_digest=False)
    return roles


def _source_closure(document, root, source_rows, by_role, workspace):
    by_path = {}
    for row in source_rows:
        path = _read_path(workspace, root, row['ref'])
        by_path[path] = (row['kind'], by_role[row['role']].raw)
    used = set()
    def take(relative, kind):
        path = (root / _path(relative)).resolve()
        if path not in by_path or by_path[path][0] != kind:
            _fail('ANALYSIS_SOURCE_CLOSURE_MISSING', relative)
        used.add(path)
        return by_path[path][1]
    sources = []
    for ref in document['source_manifest_refs']:
        manifest_raw = take(ref, 'manifest')
        manifest = _json(manifest_raw)
        validate_document('source_manifest_v2' if manifest.get('schema') == 'kym_tco.source_manifest.v2' else 'source_manifest', manifest)
        snapshot = take(manifest['snapshot_ref'], 'snapshot')
        if digest_bytes(snapshot) != manifest['digest'] or len(snapshot.decode('utf-8').splitlines()) != manifest['line_count']:
            _fail('ANALYSIS_SOURCE_SNAPSHOT_MISMATCH', ref)
        lines = snapshot.decode('utf-8').splitlines()
        chunks = []
        start = 1
        for chunk in manifest['chunks']:
            payload = take(chunk['ref'], 'chunk')
            expected = ('\n'.join(lines[chunk['start_line']-1:chunk['end_line']]) + '\n').encode()
            if (digest_bytes(payload) != chunk['digest'] or payload != expected
                or chunk['char_count'] != len(payload.decode()) or chunk['start_line'] != start):
                _fail('ANALYSIS_SOURCE_CHUNK_MISMATCH', chunk['id'])
            start = chunk['end_line'] + 1
            chunks.append({'id': chunk['id'], 'ref': chunk['ref'], 'actual_digest': digest_bytes(payload)})
        if start != len(lines) + 1:
            _fail('ANALYSIS_SOURCE_CHUNK_MISMATCH', ref)
        content = copy.deepcopy(manifest)
        content.pop('ingested_at', None)
        sources.append({'manifest_ref': ref, 'manifest_content_digest': digest_value(content),
            'source_id': manifest['source_id'], 'snapshot_ref': manifest['snapshot_ref'],
            'snapshot_actual_digest': digest_bytes(snapshot), 'chunks': chunks})
    return {'schema': 'kym_tco.source_closure.v1', 'sources': sources}, used


def _subject_key(subject):
    kind = subject['kind']
    if kind in ('registry', 'current_context'):
        return (kind,)
    if kind == 'context':
        return kind, subject['id']
    return kind, subject['ref']['namespace'], subject['ref']['id']


def _capture_checks(index, roles, metadata):
    registry = _json(roles['registry'].raw)
    schema_raw = metadata['relations_schema_utf8'].encode()
    registry_schema = _json(schema_raw)['$defs']['registry']
    errors = list(Draft202012Validator(registry_schema).iter_errors(registry))
    if errors:
        _fail('ANALYSIS_REGISTRY_SCHEMA', errors[0].message)
    if registry['product_id'] != index['product_id'] or registry['analysis_set_id'] != index['analysis_set_id']:
        _fail('ANALYSIS_REGISTRY_IDENTITY')
    expected = {('registry',), ('current_context',)}
    context_ids = [x['id'] for x in registry['contexts']]
    entry_ids = [(x['ref']['namespace'], x['ref']['id']) for x in registry['entries']]
    if len(set(context_ids)) != len(context_ids) or len(set(entry_ids)) != len(entry_ids):
        _fail('ANALYSIS_REGISTRY_DUPLICATE')
    expected.update(('context', k) for k in context_ids)
    expected.update(('entry', ns, key) for ns, key in entry_ids)
    ledger = {}
    kinds = {x['role']: x['kind'] for x in index['captures']}
    used = set()
    forbidden = {'registry', 'relations', 'input_index'}
    aliases = metadata['aliases']
    def origin(role):
        return aliases.get(role) or role
    for row in index['registry_sources']:
        key = _subject_key(row['subject'])
        if key not in expected or key in ledger:
            _fail('ANALYSIS_REGISTRY_SOURCE_SUBJECT')
        source_roles = set(row['source_roles'])
        if (not source_roles or not source_roles <= roles.keys()
            or any(origin(role) in forbidden or kinds.get(origin(role)) == 'trace-detail' for role in source_roles)
            or (any(origin(role) == 'rule_trace' for role in source_roles) and key[0] != 'entry')):
            _fail('ANALYSIS_REGISTRY_SOURCE_ROLE', str(key))
        ledger[key] = source_roles
        used.update(source_roles)
    if set(ledger) != expected:
        _fail('ANALYSIS_REGISTRY_SOURCE_MISSING')
    for entry in registry['entries']:
        key = ('entry', entry['ref']['namespace'], entry['ref']['id'])
        for binding in entry['evidence_bindings']:
            role = binding['role']
            if kinds.get(role) != 'evidence' or role not in roles or role not in ledger[key]:
                _fail('ANALYSIS_EVIDENCE_ROLE_MISSING', role)
            if roles[role].sha256 != binding['sha256']:
                _fail('ANALYSIS_EVIDENCE_DIGEST_MISMATCH', role)
            used.add(role)
    trace = _json(roles['rule_trace'].raw) if 'rule_trace' in roles else None
    details = [r for r in index['captures'] if r['kind'] == 'trace-detail']
    if trace is None:
        if details or any(e['condition_refs'] or e['ref']['namespace'] in ('rule_condition','reader_observation','reader_scenario') for e in registry['entries']):
            _fail('ANALYSIS_TRACE_INVENTORY_REQUIRED')
    else:
        engine, _, trace_schema_raw = _rule_assets()
        try:
            engine.load_trace(roles['rule_trace'].raw,expected_sha256=roles['rule_trace'].sha256,schema_raw=trace_schema_raw)
        except ValueError as exc:
            _fail('ANALYSIS_TRACE_SCHEMA',str(exc))
        bindings = trace.get('bindings', [])
        for kind in ('kym', 'relations'):
            if sum(x['kind'] == kind for x in bindings) != 1:
                _fail('ANALYSIS_TRACE_REQUIRED_BINDING', kind)
        if sum(x['kind'] == 'detail' for x in bindings) != len(details) or len(details) > 1:
            _fail('ANALYSIS_TRACE_DETAIL_CAPTURE')
        for binding in bindings:
            kind = binding['kind']
            role = {'kym':'draft','relations':'relations','model':'model'}.get(kind)
            if kind == 'detail':
                role = details[0]['role'] if details else None
            if role is None or role not in roles:
                _fail('ANALYSIS_TRACE_BINDING_UNDECLARED', kind)
            snap = roles[role]
            original_path = snap.relative_path if snap.path_scope == 'workspace' else '.kym-tco/' + index['product_id'] + '/' + snap.relative_path
            if binding['path'] != original_path or binding['sha256'] != snap.sha256:
                _fail('ANALYSIS_TRACE_BINDING_MISMATCH', kind)
            used.add(role)
        if ('model' in roles) != (sum(x['kind'] == 'model' for x in bindings) == 1):
            _fail('ANALYSIS_TRACE_MODEL_CAPTURE')
        evidence_rows = [r for r in index['captures'] if r['kind'] == 'evidence']
        declared = {(r['ref']['path'], r['ref']['byte_sha256']) for r in evidence_rows}
        def walk(value):
            if isinstance(value, dict):
                for key, child in value.items():
                    if key == 'evidence_refs':
                        for e in child:
                            if (e['path'], e['sha256']) not in declared:
                                _fail('ANALYSIS_TRACE_EVIDENCE_UNDECLARED', e['path'])
                            used.update(r['role'] for r in evidence_rows if r['ref']['path'] == e['path'] and r['ref']['byte_sha256'] == e['sha256'])
                    else:
                        walk(child)
            elif isinstance(value, list):
                for child in value:
                    walk(child)
        walk(trace)
        observations = {r['id']: r for r in trace.get('observations', [])}
        for entry in registry['entries']:
            if entry['ref']['namespace'] != 'reader_observation':
                continue
            observation = observations.get(entry['ref']['id'])
            if observation is None:
                _fail('ANALYSIS_OBSERVATION_UNKNOWN')
            actual_refs = {(r['path'],r['sha256']) for r in observation.get('evidence_refs', [])}
            for binding in entry['evidence_bindings']:
                if (roles[binding['role']].relative_path,binding['sha256']) not in actual_refs:
                    _fail('ANALYSIS_OBSERVATION_EVIDENCE_ROLE')
    if any(row['role'] not in used for row in index['captures']):
        _fail('ANALYSIS_CAPTURE_ORPHAN')


def load_input_bundle(workspace, product_id, index_path, *, candidate_path, base_path=None):
    workspace = Path(workspace).resolve()
    root = project_root(workspace, product_id)
    path = _requested(workspace, index_path)
    try:
        relative = path.relative_to(workspace).as_posix()
    except ValueError:
        _fail('ANALYSIS_INDEX_PATH_ESCAPE')
    # 同一入口也先执行保护面策略，再实际读索引。
    index_ref = {'path_scope':'workspace','path':relative,'byte_sha256':'0'*64}
    _read_path(workspace, root, index_ref, scopes=('workspace',))
    index_raw = path.read_bytes()
    index = _json(index_raw)
    validate_document('analysis_input_index', index)
    if index['product_id'] != product_id:
        _fail('ANALYSIS_PRODUCT_MISMATCH')
    index_ref['byte_sha256'] = _sha(index_raw)
    rows = []
    refs = {}
    kinds = {}
    path_roles = {}
    roles = {}
    def capture(role, ref, kind, alias=None):
        if role in roles or role == 'input_index':
            _fail('ANALYSIS_ROLE_DUPLICATE', role)
        actual = _read_path(workspace, root, ref)
        key = ref['path_scope'], ref['path']
        if alias is not None:
            if alias not in roles or metadata_alias.get(alias) is not None or refs[alias] != ref:
                _fail('ANALYSIS_ALIAS_INVALID', role)
            raw = roles[alias].raw
        else:
            if key in path_roles or actual in resolved_roles:
                _fail('ANALYSIS_ALIAS_REQUIRED', role)
            raw = actual.read_bytes()
        snap = _snapshot(role, ref, raw)
        roles[role] = snap; refs[role] = ref; kinds[role] = kind
        path_roles[key] = role; resolved_roles[actual] = role; metadata_alias[role] = alias
    metadata_alias = {}; resolved_roles = {}
    for role, name in [('draft','draft'),('base','base'),('relations','relations'),('rule_trace','rule_trace'),('model','model'),('registry','registry')]:
        if index.get(name) is not None:
            capture(role,index[name],role)
    if (index['mode'] == 'relations-and-rules') != ('rule_trace' in roles):
        _fail('ANALYSIS_TRACE_MODE_MISMATCH')
    if _read_path(workspace,root,index['draft']) != _requested(workspace,candidate_path):
        _fail('ANALYSIS_DRAFT_ARGUMENT_MISMATCH')
    if (base_path is None) != ('base' not in roles) or (base_path is not None and _read_path(workspace,root,index['base']) != _requested(workspace,base_path)):
        _fail('ANALYSIS_BASE_ARGUMENT_MISMATCH')
    reserved = {'draft','base','relations','rule_trace','model','registry'} | _INTERNAL_ROLES
    for row in index['sources']['raw_artifacts']:
        if row['role'] in reserved:
            _fail('ANALYSIS_ROLE_RESERVED',row['role'])
        capture(row['role'],row['ref'],row['kind'])
    pending = list(index['captures'])
    for aliases in (False,True):
        for row in pending:
            if (row['alias_of'] is not None) != aliases:
                continue
            if row['role'] in reserved:
                _fail('ANALYSIS_ROLE_RESERVED',row['role'])
            if row['kind'] in ('evidence','trace-detail') and row['ref']['path_scope'] != 'workspace':
                _fail('ANALYSIS_CAPTURE_SCOPE')
            capture(row['role'],row['ref'],row['kind'],row['alias_of'])
    draft = _json(roles['draft'].raw)
    validate_document('kym',draft)
    if draft['product_id'] != product_id:
        _fail('ANALYSIS_PRODUCT_MISMATCH')
    if 'model' in roles:
        model = _json(roles['model'].raw)
        model_schema = {'kym_tco.tco_model.v2':'tco_model_v2','kym_tco.tco_model.v3':'tco_model_v3','kym_tco.tco_model.v4':'tco_model_v4'}.get(model.get('schema'))
        if not model_schema:
            _fail('ANALYSIS_MODEL_SCHEMA')
        validate_document(model_schema,model)
        if model['product_id'] != product_id or model['source_kym_revision'] != draft['revision']:
            _fail('ANALYSIS_MODEL_IDENTITY')
    closure, used_paths = _source_closure(draft,root,index['sources']['raw_artifacts'],roles,workspace)
    if digest_value(closure) != index['sources']['existing_source_closure_digest']:
        _fail('ANALYSIS_SOURCE_CLOSURE_MISMATCH')
    if 'base' in roles:
        base = _json(roles['base'].raw)
        validate_document('kym',base)
        if base['product_id'] != product_id or draft['base_revision'] != base['revision']:
            _fail('ANALYSIS_BASE_IDENTITY')
        _, base_paths = _source_closure(base,root,index['sources']['raw_artifacts'],roles,workspace)
        used_paths.update(base_paths)
    actual_paths = {_read_path(workspace,root,r['ref']) for r in index['sources']['raw_artifacts']}
    if actual_paths != used_paths:
        _fail('ANALYSIS_SOURCE_ORPHAN')
    schema_raw = resources.files('kym_tco.schemas').joinpath('revision_relations_v1.schema.json').read_bytes()
    meta = {'role_refs':refs,'role_kinds':kinds,'aliases':metadata_alias,'relations_schema_utf8':schema_raw.decode(),
        'relations_code_sha256':_sha(Path(rr.__file__).read_bytes()),'transport_code_sha256':_sha(Path(__file__).read_bytes())}
    if 'rule_trace' in roles:
        _, rule_code, rule_schema = _rule_assets()
        meta.update(rule_code_sha256=_sha(rule_code),rule_schema_sha256=_sha(rule_schema))
    _capture_checks(index,roles,meta)
    context_raw = _raw(meta)
    closure_raw = _raw(closure)
    return CapturedBundle('input-draft',index['analysis_set_id'],product_id,index['mode'],
        _snapshot('input_index',index_ref,index_raw),tuple(roles[k] for k in sorted(roles)),
        closure_raw,_sha(closure_raw),context_raw,_sha(context_raw))


def _input_index(bundle,roles):
    return _json(bundle.index.raw if bundle.phase == 'input-draft' else roles['input_index'].raw)


def analysis_identity(bundle):
    roles = _roles(bundle)
    index_snapshot = bundle.index if bundle.phase == 'input-draft' else roles['input_index']
    original_roles = _json(bundle.audit_context_raw)['role_refs']
    inputs = [{'role':role,'path_scope':roles[role].path_scope,'path':roles[role].relative_path,'byte_sha256':roles[role].sha256}
        for role in original_roles if role != 'draft']
    value={'schema':'kym_tco.analysis_input_identity.v1','draft_byte_sha256':roles['draft'].sha256,
        'input_index_byte_sha256':index_snapshot.sha256,'components':sorted(inputs,key=lambda r:(r['role'],r['path_scope'],r['path']))}
    full=_sha(json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode())
    return {'algorithm':'sha256_canonical_analysis_input_v1','full_sha256':full,'package_id':'kym-package-'+full[:12]}


def analysis_package_id(bundle):
    return analysis_identity(bundle)['package_id']


def audit_bundle(bundle):
    roles=_roles(bundle);meta=_json(bundle.audit_context_raw);index=_input_index(bundle,roles)
    if meta.get('relations_schema_utf8') != resources.files('kym_tco.schemas').joinpath('revision_relations_v1.schema.json').read_text():
        _fail('ANALYSIS_SCHEMA_DRIFT')
    if (meta['relations_code_sha256'] != _sha(Path(rr.__file__).read_bytes())
        or meta['transport_code_sha256'] != _sha(Path(__file__).read_bytes())):
        _fail('ANALYSIS_ENGINE_DRIFT')
    _capture_checks(index,roles,meta)
    schema_raw=meta['relations_schema_utf8'].encode()
    schema=_json(schema_raw)
    analysis=rr.load_relations(roles['relations'].raw,expected_sha256=roles['relations'].sha256,schema_raw=schema_raw)
    evidence=tuple((r['role'],roles[r['role']].raw) for r in index['captures'] if r['kind']=='evidence')
    context=rr.freeze_relations_context(kym_raw=roles['draft'].raw,registry_raw=roles['registry'].raw,
        registry_schema_raw=_raw(schema['$defs']['registry']),base_raw=roles['base'].raw if 'base' in roles else None,
        model_raw=roles['model'].raw if 'model' in roles else None,evidence_raws=evidence)
    audited=rr.audit_relations(analysis,context=context)
    findings=_json(audited.raw)['findings']
    projected=None
    if not any(x['severity']=='error' for x in findings):
        projected=rr.project_relations(analysis,context=context,audit=audited)
    rule_context=rule_audit=rule_projection=None
    if bundle.mode=='relations-and-rules':
        engine,rule_code,rule_schema=_rule_assets()
        if (meta.get('rule_code_sha256')!=_sha(rule_code) or meta.get('rule_schema_sha256')!=_sha(rule_schema)):
            _fail('ANALYSIS_RULE_ENGINE_DRIFT')
        if getattr(engine,'_PHASE_PROTOCOL',None)!='kym_tco.rule_registry_context.v3':
            _fail('ANALYSIS_RULE_ENGINE_PROTOCOL_REQUIRED','必须实际v3消费者，禁止降级')
        if projected is not None:
            trace=engine.load_trace(roles['rule_trace'].raw,expected_sha256=roles['rule_trace'].sha256,schema_raw=rule_schema)
            rule_context=build_shared_rule_context(bundle=bundle,relations_analysis=analysis,
                relations_context=context,relations_audit=audited,trace_snapshot=trace)
            rule_audit=engine.audit_trace(trace,context=rule_context)
            rule_findings=_json(rule_audit.raw)['findings']
            findings += rule_findings
            if not any(x['severity']=='error' for x in rule_findings):
                rule_projection=engine.project_trace(trace,context=rule_context,audit=rule_audit)
    report={'schema':'kym_tco.analysis_audit.v1','phase':bundle.phase,'analysis_set_id':bundle.analysis_set_id,
        'product_id':bundle.product_id,'findings':findings,'error_count':sum(x['severity']=='error' for x in findings),
        'warning_count':sum(x['severity']=='warning' for x in findings),'semantic_review':'not_observed',
        'check_scope':{'relations_audit':'performed','rule_condition_observation_audit':('performed' if rule_audit is not None else 'not_run_relations_blocked') if bundle.mode=='relations-and-rules' else 'not_applicable_relations_only',
            'legacy_assessment_audit':'not_run_input_draft' if bundle.phase=='input-draft' else 'outer_actual_detail_required'},
        'input_identity':analysis_identity(bundle),'context_sha256':context.sha256,'analysis_sha256':analysis.sha256}
    if rule_audit is not None:
        report['rule_audit_sha256']=_sha(rule_audit.raw)
        report['check_scope'].update(_json(rule_audit.raw)['check_scope'])
    return BundleAudit(_raw(report),analysis,context,audited,projected,rule_context,rule_audit,rule_projection)


def build_shared_rule_context(*,bundle,relations_analysis,relations_context,relations_audit,trace_snapshot):
    """纯适配：仅从同一捕获tuple与重放projection派生共享v3，不读取文件。"""
    if not isinstance(bundle,CapturedBundle) or bundle.phase not in ('input-draft','reader-input'):
        _fail('ANALYSIS_BUNDLE_REQUIRED')
    roles={}
    for snap in bundle.components:
        if not isinstance(snap,FileSnapshot) or snap.role in roles or _sha(snap.raw)!=snap.sha256:
            _fail('ANALYSIS_FACTORY_SNAPSHOT_BINDING')
        roles[snap.role]=snap
    if _sha(bundle.index.raw)!=bundle.index.sha256 or _sha(bundle.audit_context_raw)!=bundle.audit_context_sha256:
        _fail('ANALYSIS_FACTORY_SNAPSHOT_BINDING')
    index=_input_index(bundle,roles)
    if (index['analysis_set_id'],index['product_id'],index['mode'])!=(bundle.analysis_set_id,bundle.product_id,bundle.mode):
        _fail('ANALYSIS_BUNDLE_IDENTITY')
    expected={key:index[key] for key in ('draft','base','relations','registry','rule_trace','model') if index.get(key) is not None}
    for row in index['sources']['raw_artifacts']+index['captures']:
        if row['role'] in expected:_fail('ANALYSIS_ROLE_DUPLICATE')
        expected[row['role']]=row['ref']
    if _json(bundle.audit_context_raw)['role_refs']!=expected:
        _fail('ANALYSIS_CAPTURE_BINDING_DRIFT')
    for role,ref in expected.items():
        snap=roles.get(role)
        if snap is None or (snap.path_scope,snap.relative_path,snap.sha256)!=(ref['path_scope'],ref['path'],ref['byte_sha256']):
            _fail('ANALYSIS_FACTORY_SNAPSHOT_BINDING')
    if _RULE_ENGINE is None or getattr(_RULE_ENGINE[1],'_PHASE_PROTOCOL',None)!='kym_tco.rule_registry_context.v3':
        _fail('ANALYSIS_RULE_ENGINE_PROTOCOL_REQUIRED')
    engine=_RULE_ENGINE[1]
    if bundle.mode!='relations-and-rules' or 'rule_trace' not in roles:
        _fail('ANALYSIS_TRACE_MODE_MISMATCH')
    if (relations_analysis.raw!=roles['relations'].raw or relations_analysis.sha256!=roles['relations'].sha256
        or trace_snapshot.raw!=roles['rule_trace'].raw or trace_snapshot.sha256!=roles['rule_trace'].sha256):
        _fail('ANALYSIS_FACTORY_SNAPSHOT_BINDING')
    schema_raw=_json(bundle.audit_context_raw)['relations_schema_utf8'].encode()
    if relations_analysis.schema_raw!=schema_raw:
        _fail('ANALYSIS_FACTORY_SCHEMA_BINDING')
    expected_context=rr.freeze_relations_context(kym_raw=roles['draft'].raw,registry_raw=roles['registry'].raw,
        registry_schema_raw=_raw(_json(schema_raw)['$defs']['registry']),
        base_raw=roles['base'].raw if 'base' in roles else None,
        model_raw=roles['model'].raw if 'model' in roles else None,
        evidence_raws=tuple((r['role'],roles[r['role']].raw) for r in index['captures'] if r['kind']=='evidence'))
    if relations_context!=expected_context:
        _fail('ANALYSIS_FACTORY_CONTEXT_BINDING')
    projection=_json(rr.project_relations(relations_analysis,context=relations_context,audit=relations_audit).raw)
    registry=_json(dict(relations_context.input_raws)['registry'])
    kym=_json(roles['draft'].raw);model=_json(roles['model'].raw) if 'model' in roles else None
    trace=_json(trace_snapshot.raw)
    caps={}
    if model is not None:
        for node in model['nodes']:
            if node.get('node_kind')=='m1':
                caps[node['id']]={'namespace':'tco_m','source_statement_ids':node.get('source_statement_refs',[]),
                    'coverage_requirement_ids':[r['id'] for r in node.get('coverage_requirements',[])]}
    else:
        statements={s['id']:s for s in kym['statements']}
        selected={row['capability_ref']['id'] for row in trace['capability_rules']
            if row['capability_ref']['namespace']=='kym_node'}
        def actual_refs(node):
            refs={key for key in node.get('statement_refs',[]) if key in statements}
            for child in node.get('children',[]):refs.update(actual_refs(child))
            return refs
        def visit(node,in_rules=False):
            root=node['id']=='business_rules' or str(node.get('title','')).casefold()=='business rules'
            active=in_rules or root
            refs=actual_refs(node)
            if active and not root and refs and (node['id'] in selected or not node.get('children')):
                caps[node['id']]={'namespace':'kym_node','source_statement_ids':sorted(refs),'coverage_requirement_ids':[]}
                return
            for child in node.get('children',[]):visit(child,active)
        visit(kym['tree'])
    analysis_binding={'path':_logical_path({'path_scope':roles['relations'].path_scope,'path':roles['relations'].relative_path},bundle.product_id),'sha256':roles['relations'].sha256}
    relations={}
    for row in projection['relations']:
        relations[row['id']]={'analysis_binding':analysis_binding,'target_profile_id':row['target_profile_id'],
            'target_entry_ref':{'namespace':'reader_explanation','id':'tp-requirement/'+row['target_profile_id']+'/'+row['requirement_ref']['id']},
            'requirement_ref':row['requirement_ref'],'capability_ref':row['capability_ref'],'relation':row['relation'],
            'basis':row['rationale'],'source_refs':row['basis_refs'],'contribution_scope':row['contribution_scope'],'uncovered':row['uncovered']}
    observations={r['id']:r for r in trace['observations']}
    entries={r['ref']['id']:{k:copy.deepcopy(v) for k,v in r.items() if k not in ('ref','product_id','analysis_set_id')}
        for r in registry['entries'] if r['ref']['namespace']=='reader_observation'}
    contexts={r['id']:copy.deepcopy(r['context']) for r in registry['contexts']}
    dispositions={};states={r['disposition_id']:r for r in projection['disposition_registry']}
    def refset(rows):return {(r['namespace'],r['id']) for r in rows}
    for review in projection['conclusion_reviews']:
        state=states[review['disposition_id']];old=refset(review['old_statement_refs']);new=refset(review['new_statement_refs'])
        explicit=refset(review['observation_refs']);edges=[]
        for identity,entry in sorted(entries.items()):
            actual=observations.get(identity)
            if actual is None:continue
            sources=refset(entry['source_statement_refs'])
            hits_old=bool(sources & old);hits_new=bool(sources & new)
            if not (hits_old or hits_new):continue
            side='new' if hits_new and not hits_old and ('reader_observation',identity) in explicit else 'old' if hits_old and not hits_new else 'unknown'
            actual_conditions=refset([mapping['condition_ref'] for mapping in actual['mappings']])
            for condition in entry['condition_refs']:
                if (condition['namespace'],condition['id']) not in actual_conditions:continue
                edges.append({'observation_ref':{'namespace':'reader_observation','id':identity},'condition_ref':condition,
                    'source_statement_refs':entry['source_statement_refs'],'evidence_roles':entry['evidence_bindings'],
                    'observation_context_ref':entry['context_ref'],'conclusion_side':side})
        statement_refs=sorted({(r['namespace'],r['id']) for r in review['old_statement_refs']+review['new_statement_refs']})
        dispositions[review['disposition_id']]={'analysis_binding':analysis_binding,'decision':review['decision'],
            'statement_refs':[{'namespace':ns,'id':key} for ns,key in statement_refs],
            'old_statement_refs':review['old_statement_refs'],'new_statement_refs':review['new_statement_refs'],
            'old_context':review['old_context'],'new_context':review['new_context'],
            'covered_condition_refs':state['covered_condition_refs'],'observation_context_ref':state['observation_context_ref'],
            'applicable_context_refs':state['applicable_context_refs'],'observation_refs':state['observation_refs'],
            'observation_condition_edges':edges,'current_scope_state':state['current_scope_state'],
            'comparison_basis':state['comparison_basis'],'basis':review['rationale'],'claim_ceiling':review['new_context']['claim_ceiling']}
    evidence_roles={r['role']:{'path':roles[r['role']].relative_path,'sha256':roles[r['role']].sha256} for r in index['captures'] if r['kind']=='evidence'}
    bindings=copy.deepcopy(trace['bindings']);legacy=[]
    phase={'phase':bundle.phase,'reader_binding':None,'legacy_check_mode':'not_applicable_input_draft'}
    if bundle.phase=='reader-input':
        binding_names={'normalized_kym':'reader-kym','detail':'reader-detail','output_binding':'output-binding'}
        refs={key:{'path_scope':roles[role].path_scope,'path':roles[role].relative_path,'byte_sha256':roles[role].sha256} for key,role in binding_names.items()}
        phase.update(reader_binding=refs,legacy_check_mode='required_reader_input')
        for role in binding_names.values():
            snap=roles[role];ref={'path_scope':snap.path_scope,'path':snap.relative_path}
            bindings.append({'kind':role,'path':snap.relative_path,'sha256':snap.sha256})
        detail=_json(roles['reader-detail'].raw)
        for key,cap in detail['capabilities'].items():
            namespace=caps.get(key,{}).get('namespace')
            if namespace is None:_fail('ANALYSIS_DETAIL_CAPABILITY_UNKNOWN',key)
            for assessment in cap.get('assessment',[]):
                legacy.append({**copy.deepcopy(assessment),'capability_ref':{'namespace':namespace,'id':key}})
    context={'context_protocol':'kym_tco.rule_registry_context.v3','analysis_set_id':bundle.analysis_set_id,'product_id':bundle.product_id,
        'kym':kym,'capabilities':caps,'input_bindings':bindings,'resolved_evidence':list(evidence_roles.values()),
        'evidence_roles':evidence_roles,'relations':relations,'observation_entries':entries,'observation_contexts':contexts,
        'current_context_ref':registry['current_context_ref'],'dispositions':dispositions,'legacy_assessments':legacy,
        'entry_registry':projection['entry_registry'],'phase_contract':phase}
    return engine.freeze_context(copy.deepcopy(context))


def _archive_paths(bundle, roles):
    index = _input_index(bundle,roles)
    aliases = {r['role']:r['alias_of'] for r in index['captures']}
    source_roles={r['role'] for r in index['sources']['raw_artifacts']}
    fixed={'draft':'draft.json','base':'base.json','model':'model.json','relations':'relations.json',
        'registry':'registry.json','rule_trace':'rule-trace.json'}
    paths={}
    for role in _json(bundle.audit_context_raw)['role_refs']:
        if aliases.get(role) is not None:
            continue
        if role in fixed:
            paths[role]='analysis/inputs/'+fixed[role]
        else:
            prefix='analysis/sources/' if role in source_roles else 'analysis/inputs/captures/'
            paths[role]=prefix+_sha(role.encode())+'/content'
    for role,target in aliases.items():
        if target is not None:
            if target not in paths:
                _fail('ANALYSIS_ALIAS_INVALID')
            paths[role]=paths[target]
    if len({v for k,v in paths.items() if aliases.get(k) is None}) != sum(aliases.get(k) is None for k in paths):
        _fail('ANALYSIS_ARCHIVE_COLLISION')
    return paths


def package_payloads(bundle, audit, *, normalized_raw, lineage_raw, revision_ref, lineage_ref='lineage.json'):
    if bundle.phase != 'input-draft':
        _fail('ANALYSIS_PACKAGE_PHASE')
    roles=_roles(bundle)
    current=audit_bundle(bundle)
    if not isinstance(audit,BundleAudit) or audit != current or current.report['error_count'] or current.relations_projection is None:
        _fail('ANALYSIS_AUDIT_BINDING_MISMATCH')
    draft=_json(roles['draft'].raw);normalized=_json(normalized_raw);lineage=_json(lineage_raw)
    validate_document('kym',normalized);validate_document('kym_package_lineage',lineage)
    allowed={'revision','base_revision','created_at'}
    if {k:v for k,v in draft.items() if k not in allowed} != {k:v for k,v in normalized.items() if k not in allowed}:
        _fail('ANALYSIS_NORMALIZATION_SEMANTIC_DRIFT')
    changes=[{'field':key,'before':draft[key],'after':normalized[key]} for key in sorted(allowed) if draft[key] != normalized[key]]
    closure_digest=digest_value(_json(bundle.closure_raw))
    if lineage['candidate_digest'] != digest_value(normalized) or lineage['source_closure_digest'] != closure_digest:
        _fail('ANALYSIS_LINEAGE_MISMATCH')
    base=_json(roles['base'].raw) if 'base' in roles else None
    if lineage['base_digest'] != (digest_value(base) if base else None) or lineage['base_revision'] != normalized['base_revision']:
        _fail('ANALYSIS_LINEAGE_BASE_MISMATCH')
    if base is not None:
        from .kym_ops import build_delta
        delta=build_delta(base,normalized)
        if lineage['delta_digest'] != digest_value(delta):
            _fail('ANALYSIS_LINEAGE_DELTA_MISMATCH')
    if 'model' in roles and _json(roles['model'].raw)['source_kym_revision'] != normalized['revision']:
        _fail('ANALYSIS_MODEL_NORMALIZED_REVISION_MISMATCH')
    paths=_archive_paths(bundle,roles)
    def reference(role):
        return {'path_scope':roles[role].path_scope,'path':roles[role].relative_path,'byte_sha256':roles[role].sha256}
    def archived(role):
        return {'path_scope':'package_dir','path':paths[role],'byte_sha256':roles[role].sha256}
    index_archived={'path_scope':'package_dir','path':'analysis/inputs/input-index.json','byte_sha256':bundle.index.sha256}
    source_index=_input_index(bundle,roles)
    binding={'schema':'kym_tco.analysis_output_binding.v1','phase':'output-binding',
        'analysis_set_id':bundle.analysis_set_id,'product_id':bundle.product_id,
        'input_index':{'role':'input_index','original_ref':{'path_scope':bundle.index.path_scope,'path':bundle.index.relative_path,'byte_sha256':bundle.index.sha256},'archived_ref':index_archived},
        'inputs':[{'role':role,'original_ref':reference(role),'archived_ref':archived(role)} for role in sorted(paths)],
        'output_revision':{'path_scope':'product_root','path':revision_ref,'byte_sha256':_sha(normalized_raw)},
        'normalized_content_digest':digest_value(normalized),
        'lineage':{'path_scope':'package_dir','path':lineage_ref,'byte_sha256':_sha(lineage_raw)},
        'sources':{'closure_algorithm':'kym_tco.source_closure.v1','existing_source_closure_digest':closure_digest,
            'raw_artifacts':[{'role':r['role'],'kind':r['kind'],'ref':archived(r['role'])} for r in source_index['sources']['raw_artifacts']]},
        'normalization_changes':changes,'analysis_identity':analysis_identity(bundle)}
    validate_document('analysis_output_binding',binding)
    payloads={}
    def put(path,raw,producer):
        _path(path)
        if path in payloads and payloads[path][0] != raw:
            _fail('ANALYSIS_ARCHIVE_COLLISION',path)
        # 同一原件的显式别名不能覆盖 canonical source producer。
        if path not in payloads or payloads[path][1] != 'analysis-source-snapshot':
            payloads[path]=(raw,producer)
    put('analysis/inputs/input-index.json',bundle.index.raw,'analysis-input-snapshot')
    for role,path in paths.items():
        put(path,roles[role].raw,'analysis-source-snapshot' if role in {r['role'] for r in source_index['sources']['raw_artifacts']} else 'analysis-input-snapshot')
    put('analysis/input-audit.json',current.report_raw,'analysis-audit')
    put('analysis/relations-projection.json',current.relations_projection.raw,'analysis-projection')
    if current.rule_audit is not None:
        put('analysis/rule-context.json',current.rule_context.raw,'analysis-context-snapshot')
        put('analysis/rule-audit.json',current.rule_audit.raw,'analysis-audit')
        put('analysis/rule-projection.json',current.rule_projection.raw,'analysis-projection')
    put('analysis/output-binding.json',_raw(binding),'analysis-output-binding')
    put('analysis/capture-context.json',bundle.audit_context_raw,'analysis-context-snapshot')
    put('analysis/source-closure.json',bundle.closure_raw,'analysis-source-closure')
    return tuple((path,raw,producer) for path,(raw,producer) in sorted(payloads.items()))


def _logical_path(ref, product_id):
    _path(ref['path'])
    if ref['path_scope']=='workspace':
        return ref['path']
    if ref['path_scope']=='product_root':
        return '.kym-tco/'+product_id+'/'+ref['path']
    _fail('ANALYSIS_ORIGINAL_SCOPE')


def _closure_from_roles(document,index,roles,*,check_digest=True):
    sources=[]
    captured={(_logical_path(row['ref'],index['product_id']),row['kind']):roles[row['role']].raw for row in index['sources']['raw_artifacts']}
    def take(relative,kind):
        key=('.kym-tco/'+index['product_id']+'/'+_path(relative).as_posix(),kind)
        if key not in captured:
            _fail('ANALYSIS_SOURCE_CLOSURE_MISSING',relative)
        return captured[key]
    for ref in document['source_manifest_refs']:
        manifest=_json(take(ref,'manifest'));snapshot=take(manifest['snapshot_ref'],'snapshot')
        validate_document('source_manifest_v2' if manifest.get('schema')=='kym_tco.source_manifest.v2' else 'source_manifest',manifest)
        lines=snapshot.decode().splitlines();chunks=[];start=1
        if digest_bytes(snapshot)!=manifest['digest'] or len(lines)!=manifest['line_count']:
            _fail('ANALYSIS_SOURCE_SNAPSHOT_MISMATCH')
        for chunk in manifest['chunks']:
            raw=take(chunk['ref'],'chunk');expected=('\n'.join(lines[chunk['start_line']-1:chunk['end_line']])+'\n').encode()
            if raw!=expected or digest_bytes(raw)!=chunk['digest'] or chunk['start_line']!=start or chunk['char_count']!=len(raw.decode()):
                _fail('ANALYSIS_SOURCE_CHUNK_MISMATCH')
            start=chunk['end_line']+1
            chunks.append({'id':chunk['id'],'ref':chunk['ref'],'actual_digest':digest_bytes(raw)})
        if start!=len(lines)+1:
            _fail('ANALYSIS_SOURCE_CHUNK_MISMATCH')
        content=copy.deepcopy(manifest);content.pop('ingested_at',None)
        sources.append({'manifest_ref':ref,'manifest_content_digest':digest_value(content),'source_id':manifest['source_id'],
            'snapshot_ref':manifest['snapshot_ref'],'snapshot_actual_digest':digest_bytes(snapshot),'chunks':chunks})
    closure={'schema':'kym_tco.source_closure.v1','sources':sources}
    if check_digest and digest_value(closure)!=index['sources']['existing_source_closure_digest']:
        _fail('ANALYSIS_SOURCE_CLOSURE_MISMATCH')
    return closure


def load_reader_bundle(workspace, product_id, index_path):
    workspace=Path(workspace).resolve();path=_requested(workspace,index_path)
    try: relative=path.relative_to(workspace).as_posix()
    except ValueError:_fail('ANALYSIS_INDEX_PATH_ESCAPE')
    initial_ref={'path_scope':'workspace','path':relative,'byte_sha256':'0'*64}
    _read_path(workspace,workspace,initial_ref,scopes=('workspace',))
    raw=path.read_bytes();index=_json(raw);validate_document('reader_analysis_index',index)
    if product_id is not None and index['product_id']!=product_id:_fail('ANALYSIS_PRODUCT_MISMATCH')
    product_id=index['product_id'];root=project_root(workspace,product_id);reader_root=path.parent
    manifest_ref=index['package_manifest']
    manifest_path=_read_path(workspace,root,manifest_ref)
    if manifest_path.name!='package-manifest.json' or (root/'reports').resolve() not in manifest_path.parents:
        _fail('ANALYSIS_PACKAGE_PATH')
    package=manifest_path.parent;manifest_raw=manifest_path.read_bytes();_snapshot('package-manifest',manifest_ref,manifest_raw)
    manifest=_json(manifest_raw);validate_document('kym_package_manifest',manifest)
    axes=manifest['state_axes']
    if (manifest['product_id']!=product_id or manifest['result']!='candidate_package_ready'
        or axes['package_execution_status']!='completed' or axes['audit_status']!='passed'
        or axes['candidate_status']!='candidate_not_approved'):_fail('ANALYSIS_PACKAGE_NOT_READY')
    projected=copy.deepcopy(manifest);projected['self_integrity']['digest']=None
    if digest_value(projected)!=manifest['self_integrity']['digest']:_fail('ANALYSIS_MANIFEST_INTEGRITY')
    def external(ref,scopes):
        p=_read_path(workspace,root,ref,scopes=scopes,package=package,reader=reader_root)
        data=p.read_bytes();_snapshot('check',ref,data);return data,p
    checksum_raw,checksum_path=external(index['package_checksum'],('workspace','product_root','package_dir'))
    if (checksum_path!=(package/_path(manifest['self_integrity']['checksum_ref'])).resolve()
        or checksum_raw.decode().strip()!=digest_bytes(manifest_raw)):_fail('ANALYSIS_PACKAGE_CHECKSUM')
    artifact_raw,artifact_path=external(index['artifact_index'],('workspace','product_root','package_dir'))
    advertised=manifest['artifact_index']
    if advertised['path_scope']!='package_dir' or artifact_path!=(package/_path(advertised['path'])).resolve() or digest_bytes(artifact_raw)!=advertised['digest']:
        _fail('ANALYSIS_ARTIFACT_INDEX_BINDING')
    artifact_index=_json(artifact_raw);validate_document('kym_package_artifact_index',artifact_index)
    if artifact_index['package_id']!=manifest['package_id']:_fail('ANALYSIS_PACKAGE_IDENTITY')
    payloads={};entries={}
    for item in artifact_index['artifacts']:
        key=item['path_scope'],item['path']
        if key in payloads:_fail('ANALYSIS_ARTIFACT_DUPLICATE')
        if item['path_scope']=='product_root':
            allowed={'store-revision':'kym/revisions/','render-reader':'kym/views/','build-delta':'kym/deltas/'}
            if item['producer'] not in allowed or not item['path'].startswith(allowed[item['producer']]):
                _fail('ANALYSIS_CANONICAL_ARTIFACT_SCOPE')
        ref={'path_scope':item['path_scope'],'path':item['path'],'byte_sha256':item['digest'].removeprefix('sha256:')}
        data,_=external(ref,('product_root','package_dir'));payloads[key]=data;entries[key]=item
    def payload(ref,producer=None):
        key=ref['path_scope'],ref['path']
        if key not in payloads or _sha(payloads[key])!=ref['byte_sha256'] or (producer and entries[key]['producer']!=producer):
            _fail('ANALYSIS_PACKAGE_PAYLOAD_BINDING',ref['path'])
        return payloads[key]
    if index['output_binding']['path_scope']!='package_dir':_fail('ANALYSIS_OUTPUT_BINDING_SCOPE')
    binding_raw=payload(index['output_binding'],'analysis-output-binding');binding=_json(binding_raw);validate_document('analysis_output_binding',binding)
    if binding['product_id']!=product_id or binding['analysis_set_id']!=index['analysis_set_id']:_fail('ANALYSIS_SET_MISMATCH')
    old_index_ref=binding['input_index']['archived_ref'];old_index_raw=payload(old_index_ref,'analysis-input-snapshot');old_index=_json(old_index_raw);validate_document('analysis_input_index',old_index)
    if old_index['product_id']!=product_id or old_index['analysis_set_id']!=index['analysis_set_id'] or old_index['mode']!=index['mode']:_fail('ANALYSIS_SET_MISMATCH')
    mappings={r['role']:r for r in binding['inputs']}
    if len(mappings)!=len(binding['inputs']):_fail('ANALYSIS_OUTPUT_ROLE_DUPLICATE')
    expected={key:old_index[key] for key in ('draft','base','relations','rule_trace','model','registry') if old_index.get(key) is not None}
    for row in old_index['sources']['raw_artifacts']+old_index['captures']:
        if row['role'] in expected:_fail('ANALYSIS_ROLE_DUPLICATE')
        expected[row['role']]=row['ref']
    if set(mappings)!=set(expected):_fail('ANALYSIS_OUTPUT_ROLE_SET')
    roles={}
    for role,ref in expected.items():
        mapping=mappings[role]
        if mapping['original_ref']!=ref or mapping['archived_ref']['path_scope']!='package_dir' or mapping['archived_ref']['byte_sha256']!=ref['byte_sha256']:
            _fail('ANALYSIS_ORIGINAL_ARCHIVED_MISMATCH',role)
        data=payload(mapping['archived_ref'])
        roles[role]=_snapshot(role,ref,data)
    if index['registry']!=mappings['registry']['archived_ref'] or index['relations']!=mappings['relations']['archived_ref']:
        _fail('ANALYSIS_READER_REGISTRY_BINDING')
    expected_trace=mappings['rule_trace']['archived_ref'] if 'rule_trace'in mappings else None
    expected_model=mappings['model']['archived_ref'] if 'model'in mappings else None
    if index['rule_trace']!=expected_trace or index.get('model')!=expected_model:_fail('ANALYSIS_READER_COMPONENT_BINDING')
    captured={r['role']:r for r in index['captures']}
    if len(captured)!=len(index['captures']) or set(captured)!={r['role'] for r in old_index['captures']}:_fail('ANALYSIS_READER_CAPTURE_SET')
    for row in old_index['captures']:
        want={**row,'ref':mappings[row['role']]['archived_ref']}
        if captured[row['role']]!=want:_fail('ANALYSIS_READER_CAPTURE_BINDING')
    if index['actual_revision']!=binding['output_revision'] or index['lineage']!=binding['lineage']:_fail('ANALYSIS_READER_OUTPUT_BINDING')
    actual_ref=index['actual_revision']
    if actual_ref['path_scope']!='product_root':_fail('ANALYSIS_ACTUAL_REVISION_SCOPE')
    actual=payload(actual_ref,'store-revision');normalized=_json(actual);validate_document('kym',normalized)
    if actual_ref['path']!='kym/revisions/kym-'+normalized['revision']+'.json':_fail('ANALYSIS_ACTUAL_REVISION_PATH')
    if normalized['product_id']!=product_id or digest_value(normalized)!=binding['normalized_content_digest']:_fail('ANALYSIS_NORMALIZED_CONTENT_MISMATCH')
    draft=_json(roles['draft'].raw);metadata_keys={'revision','base_revision','created_at'}
    if {k:v for k,v in draft.items() if k not in metadata_keys}!={k:v for k,v in normalized.items() if k not in metadata_keys}:_fail('ANALYSIS_NORMALIZATION_SEMANTIC_DRIFT')
    changes=[{'field':k,'before':draft[k],'after':normalized[k]} for k in sorted(metadata_keys) if draft[k]!=normalized[k]]
    if sorted(binding['normalization_changes'],key=lambda r:r['field'])!=changes:_fail('ANALYSIS_NORMALIZATION_RECORD_MISMATCH')
    lineage_raw=payload(index['lineage'],'lineage');lineage=_json(lineage_raw);validate_document('kym_package_lineage',lineage)
    closure=_closure_from_roles(draft,old_index,roles)
    if lineage['candidate_digest']!=digest_value(normalized) or lineage['source_closure_digest']!=digest_value(closure):_fail('ANALYSIS_LINEAGE_MISMATCH')
    base=_json(roles['base'].raw) if 'base'in roles else None
    if lineage['base_digest']!=(digest_value(base) if base else None) or lineage['base_revision']!=normalized['base_revision']:_fail('ANALYSIS_LINEAGE_BASE_MISMATCH')
    if base:
        from .kym_ops import build_delta
        if lineage['delta_digest']!=digest_value(build_delta(base,normalized)):_fail('ANALYSIS_LINEAGE_DELTA_MISMATCH')
    detail_raw,_=external(index['detail'],('reader_input','product_root'))
    detail=_json(detail_raw)
    if detail.get('schema')!='kym_tco.reader_detail.v1':_fail('ANALYSIS_DETAIL_SCHEMA')
    kym_binding=detail.get('bindings',{}).get('kym',{})
    if kym_binding.get('sha256')!=_sha(actual) or kym_binding.get('path')!=_logical_path(actual_ref,product_id):_fail('ANALYSIS_DETAIL_KYM_BINDING')
    if 'model'in roles:
        model=_json(roles['model'].raw);binding_model=detail.get('bindings',{}).get('model',{})
        if model['product_id']!=product_id or model['source_kym_revision']!=normalized['revision'] or binding_model.get('sha256')!=roles['model'].sha256:
            _fail('ANALYSIS_DETAIL_MODEL_BINDING')
    elif detail.get('bindings',{}).get('model'):_fail('ANALYSIS_MODEL_REQUIRED')
    # 读取包内真正由input阶段生成并封口的context，不重读旧workspace。
    meta_ref={'path_scope':'package_dir','path':'analysis/capture-context.json','byte_sha256':entries[('package_dir','analysis/capture-context.json')]['digest'].removeprefix('sha256:')}
    meta_raw=payload(meta_ref,'analysis-context-snapshot')
    extras={
        'input_index':_snapshot('input_index',binding['input_index']['original_ref'],old_index_raw),
        'reader-kym':_snapshot('reader-kym',actual_ref,actual),
        'reader-detail':_snapshot('reader-detail',index['detail'],detail_raw),
        'output-binding':_snapshot('output-binding',index['output_binding'],binding_raw),
        'package-manifest':_snapshot('package-manifest',manifest_ref,manifest_raw),
        'artifact-index':_snapshot('artifact-index',index['artifact_index'],artifact_raw),
        'package-checksum':_snapshot('package-checksum',index['package_checksum'],checksum_raw),
        'lineage':_snapshot('lineage',index['lineage'],lineage_raw)}
    closure_raw=_raw(closure)
    initial=CapturedBundle('input-draft',index['analysis_set_id'],product_id,index['mode'],extras['input_index'],tuple(roles[k]for k in sorted(roles)),closure_raw,_sha(closure_raw),meta_raw,_sha(meta_raw))
    if analysis_identity(initial)!=binding['analysis_identity'] or manifest['package_id']!=analysis_package_id(initial):_fail('ANALYSIS_FULL_IDENTITY_MISMATCH')
    original_audit=audit_bundle(initial)
    if payloads.get(('package_dir','analysis/input-audit.json'))!=original_audit.report_raw:_fail('ANALYSIS_INPUT_AUDIT_REPLAY')
    roles.update(extras)
    initial_ref['byte_sha256']=_sha(raw)
    return CapturedBundle('reader-input',index['analysis_set_id'],product_id,index['mode'],_snapshot('reader_index',initial_ref,raw),
        tuple(roles[k]for k in sorted(roles)),closure_raw,_sha(closure_raw),meta_raw,_sha(meta_raw))
