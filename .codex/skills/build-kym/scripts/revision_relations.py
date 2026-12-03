"""只读的关系与结论分析；结构适用不代表语义批准或观察通过。

所有原件和schema由调用者传入；此模块不访问文件、网络或时钟。
"""
from __future__ import annotations

import copy
import hashlib
import json
from dataclasses import dataclass
from typing import Mapping, Optional

from jsonschema import Draft202012Validator


def _sha(raw: bytes) -> str:
    if not isinstance(raw, bytes):
        raise ValueError('RR_SNAPSHOT_INVALID: 原件必须是bytes')
    return hashlib.sha256(raw).hexdigest()


def _canonical(value) -> bytes:
    try:
        return json.dumps(value, ensure_ascii=False, sort_keys=True,
                          separators=(',', ':'), allow_nan=False).encode('utf-8')
    except (ValueError, TypeError) as exc:
        raise ValueError('RR_INPUT_SHAPE: 非确定性JSON输入') from exc


def _decode(raw: bytes):
    _sha(raw)
    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise ValueError('RR_INPUT_SHAPE: JSON重复键 ' + key)
            result[key] = value
        return result
    def constant(value):
        raise ValueError('RR_INPUT_SHAPE: 禁止非有限数 ' + value)
    try:
        value = json.loads(raw.decode('utf-8'), object_pairs_hook=pairs,
                           parse_constant=constant)
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError('RR_INPUT_SHAPE: 非严格UTF-8 JSON') from exc
    if not isinstance(value, dict):
        raise ValueError('RR_INPUT_SHAPE: 根必须是object')
    return value


def _schema(raw: bytes, role: Optional[str] = None) -> dict:
    schema = _decode(raw)
    if schema.get('$schema') != 'https://json-schema.org/draft/2020-12/schema':
        raise ValueError('RR_INPUT_SHAPE: 未知schema dialect')
    def references(value):
        if isinstance(value, dict):
            for key, item in value.items():
                if key in ('$ref', '$dynamicRef') and (not isinstance(item, str) or not item.startswith('#')):
                    raise ValueError('RR_INPUT_SHAPE: 禁止非本地schema引用')
                references(item)
        elif isinstance(value, list):
            for item in value:
                references(item)
    references(schema)
    if role:
        schema = schema.get('$defs', {}).get(role, schema)
    expected = {'registry': 'kym_tco.relations_external_registry.v1',
                'projection': 'kym_tco.revision_relations_projection.v1'}.get(role, 'kym_tco.revision_relations_body.v1')
    if role != 'finding' and schema.get('properties', {}).get('schema', {}).get('const') != expected:
        raise ValueError('RR_INPUT_SHAPE: 未知schema身份或缺少冻结结构')
    try:
        Draft202012Validator.check_schema(schema)
    except Exception as exc:
        raise ValueError('RR_INPUT_SHAPE: schema无效') from exc
    return schema


def _validate(value, schema):
    errors = sorted(Draft202012Validator(schema).iter_errors(value),
                    key=lambda e: '/'.join(str(x) for x in e.absolute_path))
    if errors:
        first = errors[0]
        path = '/' + '/'.join(str(x) for x in first.absolute_path)
        raise ValueError('RR_INPUT_SHAPE: ' + path + ': ' + first.message)


@dataclass(frozen=True)
class AnalysisSnapshot:
    raw: bytes
    sha256: str
    schema_raw: bytes
    schema_sha256: str


@dataclass(frozen=True)
class ContextSnapshot:
    raw: bytes
    sha256: str
    input_raws: tuple
    registry_schema_raw: bytes
    registry_schema_sha256: str


@dataclass(frozen=True)
class AuditSnapshot:
    analysis_sha256: str
    context_sha256: str
    schema_sha256: str
    raw: bytes


@dataclass(frozen=True)
class ProjectionSnapshot:
    analysis_sha256: str
    context_sha256: str
    audit_sha256: str
    raw: bytes


def load_relations(raw: bytes, *, expected_sha256: str, schema_raw: bytes) -> AnalysisSnapshot:
    if _sha(raw) != expected_sha256:
        raise ValueError('RR_BINDING_DIGEST_MISMATCH: analysis')
    value = _decode(raw)
    _validate(value, _schema(schema_raw))
    return AnalysisSnapshot(raw, expected_sha256, schema_raw, _sha(schema_raw))


def freeze_relations_context(*, kym_raw: bytes, registry_raw: bytes,
                             registry_schema_raw: bytes,
                             base_raw: Optional[bytes] = None,
                             model_raw: Optional[bytes] = None,
                             evidence_raws: tuple = ()) -> ContextSnapshot:
    if not isinstance(evidence_raws, tuple):
        raise ValueError('RR_INPUT_SHAPE: evidence_raws必须是tuple')
    roles = {'kym': kym_raw, 'registry': registry_raw}
    if base_raw is not None:
        roles['base'] = base_raw
    if model_raw is not None:
        roles['model'] = model_raw
    for row in evidence_raws:
        if not isinstance(row, tuple) or len(row) != 2 or not isinstance(row[0], str) or not row[0]:
            raise ValueError('RR_INPUT_SHAPE: evidence role无效')
        role, raw = row
        key = 'evidence/' + role
        if key in roles or role in ('kym', 'registry', 'base', 'model'):
            raise ValueError('RR_DUPLICATE_ID: evidence role ' + role)
        _sha(raw)
        roles[key] = raw
    registry = _decode(registry_raw)
    _validate(registry, _schema(registry_schema_raw, 'registry'))
    values = {'kym': _decode(kym_raw), 'registry': registry,
              'base': _decode(base_raw) if base_raw is not None else None,
              'model': _decode(model_raw) if model_raw is not None else None,
              'input_bindings': [{'role': key, 'sha256': _sha(raw)} for key, raw in sorted(roles.items())],
              'registry_schema_sha256': _sha(registry_schema_raw)}
    raw = _canonical(values)
    return ContextSnapshot(raw, _sha(raw), tuple(sorted(roles.items())),
                           registry_schema_raw, _sha(registry_schema_raw))


def _checked(analysis, context):
    if not isinstance(analysis, AnalysisSnapshot) or not isinstance(context, ContextSnapshot):
        raise ValueError('RR_SNAPSHOT_INVALID: snapshot类型错误')
    if _sha(analysis.raw) != analysis.sha256 or _sha(analysis.schema_raw) != analysis.schema_sha256:
        raise ValueError('RR_SNAPSHOT_INVALID: analysis/schema摘要漂移')
    body = _decode(analysis.raw)
    _validate(body, _schema(analysis.schema_raw))
    if _sha(context.raw) != context.sha256 or _sha(context.registry_schema_raw) != context.registry_schema_sha256:
        raise ValueError('RR_SNAPSHOT_INVALID: context/schema摘要漂移')
    if not isinstance(context.input_raws, tuple) or any(not isinstance(row, tuple) or len(row) != 2 for row in context.input_raws):
        raise ValueError('RR_SNAPSHOT_INVALID: input_raws不是不可变role tuple')
    roles = {}
    for role, raw in context.input_raws:
        if not isinstance(role, str) or role in roles:
            raise ValueError('RR_DUPLICATE_ID: context role')
        _sha(raw)
        roles[role] = raw
    if set(roles) - {'kym', 'base', 'model', 'registry'} - {k for k in roles if k.startswith('evidence/')}:
        raise ValueError('RR_SNAPSHOT_INVALID: 未知输入role')
    if not {'kym', 'registry'} <= set(roles):
        raise ValueError('RR_SNAPSHOT_INVALID: 缺少原件')
    expected = freeze_relations_context(kym_raw=roles['kym'], registry_raw=roles['registry'],
        registry_schema_raw=context.registry_schema_raw, base_raw=roles.get('base'),
        model_raw=roles.get('model'), evidence_raws=tuple((k[len('evidence/'):], v) for k, v in sorted(roles.items()) if k.startswith('evidence/')))
    if expected != context:
        raise ValueError('RR_SNAPSHOT_INVALID: context衍生内容不符')
    return body, _decode(context.raw)


def _unknown(value):
    return value is None or (isinstance(value, str) and value.strip().casefold() in ('', 'unknown', 'null', '未知', 'not_reviewed'))


def _relation(old, new):
    if old is None or new is None:
        return 'unknown'
    a, b = set(old), set(new)
    if a == b:
        return 'same'
    if a < b:
        return 'old_subset'
    if b < a:
        return 'new_subset'
    return 'overlap' if a & b else 'disjoint'


def compare_contexts(old_context: Mapping, new_context: Mapping) -> dict:
    if not isinstance(old_context, Mapping) or not isinstance(new_context, Mapping):
        raise ValueError('RR_INPUT_SHAPE: context比较必须object')
    fields = {}
    for key in ('subject', 'version', 'run_id', 'authority', 'environment', 'claim_ceiling', 'input_ids', 'scope_ids'):
        a, b = old_context.get(key), new_context.get(key)
        fields[key] = 'unknown' if _unknown(a) or _unknown(b) else ('same' if a == b else 'different')
    return {'fields': fields, 'input_relation': _relation(old_context.get('input_ids'), new_context.get('input_ids')),
            'scope_relation': _relation(old_context.get('scope_ids'), new_context.get('scope_ids')),
            'run_relation': fields['run_id'],
            'declared_run_comparability': copy.deepcopy(new_context.get('run_comparability', {})),
            'observed_at': {'old': old_context.get('observed_at'), 'new': new_context.get('observed_at')}}


def _context_match(comparison, *, supersession=False):
    fields = comparison['fields']
    required = [fields[k] for k in ('subject', 'version', 'environment')]
    allowed_scopes = ('same', 'old_subset', 'unknown') if supersession else ('same', 'new_subset', 'unknown')
    if 'different' in required or comparison['input_relation'] not in ('same', 'unknown') or comparison['scope_relation'] not in allowed_scopes:
        return 'mismatch'
    if 'unknown' in required or fields['authority'] == 'unknown' or fields['claim_ceiling'] == 'unknown' or comparison['input_relation'] == 'unknown' or comparison['scope_relation'] == 'unknown':
        return 'unknown'
    if fields['run_id'] == 'unknown':
        return 'unknown'
    if fields['run_id'] == 'different':
        declared = comparison['declared_run_comparability']
        if declared.get('kind') == 'different_closure':
            return 'mismatch'
        if declared.get('kind') != 'same_closure' or not declared.get('basis_refs'):
            return 'unknown'
    return 'matches'


def _ref(value):
    return (value['namespace'], value['id'])


def _run_audit(body, data):
    findings = []
    def fail(code, path, ids=(), message='', evidence=None, severity='error'):
        findings.append({'code': code, 'severity': severity, 'path': path,
            'subject_ids': sorted(set(str(x) for x in ids)), 'message': message or code,
            'evidence': evidence or {}, 'confidence': 'high' if severity == 'error' else 'medium',
            'resolution_required': severity == 'error'})
    def index(rows, path, key='id'):
        result = {}
        if not isinstance(rows, list):
            fail('RR_INPUT_SHAPE', path); return result
        for i, row in enumerate(rows):
            if not isinstance(row, dict) or not isinstance(row.get(key), str):
                fail('RR_INPUT_SHAPE', path + '/' + str(i)); continue
            identity = row[key]
            if identity in result:
                fail('RR_DUPLICATE_ID', path + '/' + str(i), [identity])
            else:
                result[identity] = row
        return result
    kym, registry = data['kym'], data['registry']
    statements = index(kym.get('statements', []), '/kym/statements')
    profiles = index(kym.get('target_profiles', []), '/kym/target_profiles')
    nodes, capability_nodes = {}, set()
    def walk(node, under_rules=False):
        if not isinstance(node, dict) or not isinstance(node.get('id'), str):
            fail('RR_INPUT_SHAPE', '/kym/tree'); return set()
        key = node['id']
        if key in nodes:
            fail('RR_DUPLICATE_ID', '/kym/tree', [key]); return set()
        nodes[key] = node
        is_rules_root = key == 'business_rules' or str(node.get('title', '')).casefold() == 'business rules'
        here = under_rules or is_rules_root
        refs = set(node.get('statement_refs', []))
        for child in node.get('children', []):
            refs.update(walk(child, here))
        # M候选身份来自规则语义子树的真实陈述归属；local rule库存可为空。
        # 结构起点不是M，eligible语义组也不自动等于actual M分母。
        if here and not is_rules_root and any(s in statements for s in refs):
            capability_nodes.add(key)
        return refs
    walk(kym.get('tree', {}))
    caps = {('kym_node', key): nodes[key] for key in capability_nodes}
    model = data.get('model')
    model_nodes = {}
    if model:
        model_nodes = index(model.get('nodes', []), '/model/nodes')
        if model.get('product_id') != kym.get('product_id'):
            fail('RR_ANALYSIS_IDENTITY_MISMATCH', '/model/product_id')
        if model.get('source_kym_revision') != kym.get('revision'):
            fail('RR_ANALYSIS_IDENTITY_MISMATCH', '/model/source_kym_revision')
        caps = {('tco_m', key): n for key, n in model_nodes.items() if n.get('node_kind') == 'm1'}
    base = data.get('base')
    if base:
        base_statements = index(base.get('statements', []), '/base/statements')
        if base.get('product_id') != kym.get('product_id'):
            fail('RR_ANALYSIS_IDENTITY_MISMATCH', '/base/product_id')
        for key in sorted(set(base_statements) - set(statements)):
            fail('RR_SUPERSEDES_DANGLING', '/kym/statements', [key], '旧陈述必须保留历史身份')
    for key in ('product_id', 'analysis_set_id'):
        expected = kym.get('product_id') if key == 'product_id' else body[key]
        if body[key] != expected or registry[key] != expected:
            fail('RR_ANALYSIS_IDENTITY_MISMATCH', '/' + key)
    contexts = index(registry['contexts'], '/registry/contexts')
    entries = {('kym_node', k): {'ref': {'namespace': 'kym_node', 'id': k}, 'source_statement_refs': [{'namespace': 'kym_statement', 'id': r} for r in n.get('statement_refs', [])]} for k, n in nodes.items()}
    entries.update({('kym_statement', k): {'ref': {'namespace': 'kym_statement', 'id': k}, 'source_statement_refs': [{'namespace': 'kym_statement', 'id': k}]} for k in statements})
    for (namespace, identity), capability in sorted(caps.items()):
        if namespace == 'tco_m':
            source_ids = capability.get('source_statement_refs', [])
            if not isinstance(source_ids, list) or any(not isinstance(s, str) for s in source_ids):
                fail('RR_INPUT_SHAPE', '/model/nodes/source_statement_refs', [identity])
                source_ids = []
            entries[(namespace, identity)] = {'ref': {'namespace': namespace, 'id': identity},
                'source_statement_refs': [{'namespace': 'kym_statement', 'id': s} for s in source_ids]}
    for identity, profile in sorted(profiles.items()):
        for requirement_id in sorted(set(profile.get('requirement_refs', []))):
            display_id = 'tp-requirement/' + identity + '/' + requirement_id
            entries[('reader_explanation', display_id)] = {
                'ref': {'namespace': 'reader_explanation', 'id': display_id},
                'source_statement_refs': [{'namespace': 'kym_statement', 'id': requirement_id}]}
    external = {}
    def statement_refs(refs, path):
        for row in refs:
            if row.get('namespace') != 'kym_statement':
                fail('RR_NAMESPACE_INVALID', path, [row.get('id', '')])
            elif row.get('id') not in statements:
                fail('RR_REFERENCE_UNKNOWN', path, [row.get('id', '')])
    for key, entry in entries.items():
        if key[0] == 'tco_m':
            statement_refs(entry['source_statement_refs'], '/model/nodes/source_statement_refs')
    for i, row in enumerate(registry['contexts']):
        path = '/registry/contexts/' + str(i)
        if row['analysis_set_id'] != body['analysis_set_id'] or row['product_id'] != body['product_id']:
            fail('RR_ANALYSIS_IDENTITY_MISMATCH', path, [row['id']])
        statement_refs(row['basis_refs'], path + '/basis_refs')
        statement_refs(row['context']['run_comparability']['basis_refs'], path + '/context/run_comparability/basis_refs')
    for i, entry in enumerate(registry['entries']):
        key = _ref(entry['ref']); path = '/registry/entries/' + str(i)
        if key in external:
            fail('RR_DUPLICATE_ID', path, [key[1]]); continue
        external[key] = entry
        statement_refs(entry['source_statement_refs'] + entry['basis_refs'], path)
        if key[0] == 'kym_node' and key[1] not in nodes:
            fail('RR_REFERENCE_UNKNOWN', path + '/ref', [key[1]])
        elif key[0] == 'kym_statement' and key[1] not in statements:
            fail('RR_REFERENCE_UNKNOWN', path + '/ref', [key[1]])
        elif key[0] == 'tco_m' and key not in caps:
            code = 'RR_CAPABILITY_NOT_ELIGIBLE' if key[1] in model_nodes else 'RR_REFERENCE_UNKNOWN'
            fail(code, path + '/ref', [key[1]])
        if key in entries:
            # External metadata may enrich a canonical entry, never supply or replace its source identity.
            canonical_sources = entries[key].get('source_statement_refs', [])
            if {_ref(r) for r in canonical_sources} != {_ref(r) for r in entry['source_statement_refs']}:
                fail('RR_IMPACT_DECISION_CONFLICT', path, [key[1]])
            entry = {**entry, 'source_statement_refs': canonical_sources}
        entries[key] = entry
        if entry['analysis_set_id'] != body['analysis_set_id'] or entry['product_id'] != body['product_id']:
            fail('RR_ANALYSIS_IDENTITY_MISMATCH', path, [key[1]])
        if entry['capability_ref'] is not None and _ref(entry['capability_ref']) not in caps:
            fail('RR_CAPABILITY_NOT_ELIGIBLE', path + '/capability_ref', [key[1]])
        if entry['context_ref'] is not None and entry['context_ref'] not in contexts:
            fail('RR_REGISTRY_CONTEXT_UNKNOWN', path + '/context_ref', [key[1]])
    for key, entry in external.items():
        for cond in entry['condition_refs']:
            if _ref(cond) not in external:
                fail('RR_REFERENCE_UNKNOWN', '/registry/entries/condition_refs', [key[1], cond['id']])
    relations = index(body['relations'], '/relations')
    gaps = index(body['gaps'], '/gaps')
    reviews = index(body['conclusion_reviews'], '/conclusion_reviews', 'disposition_id')
    impacts = index(body['impact_dispositions'], '/impact_dispositions')
    direct, gap_keys, relation_keys = set(), set(), set()
    for i, row in enumerate(body['relations']):
        path = '/relations/' + str(i); key = row['id']; tp = profiles.get(row['target_profile_id'])
        if tp is None:
            fail('RR_REFERENCE_UNKNOWN', path + '/target_profile_id', [key])
        req = row['requirement_ref']
        statement_refs([req] + row['basis_refs'], path)
        if tp and req['id'] not in tp.get('requirement_refs', []):
            fail('RR_REQUIREMENT_NOT_IN_TARGET', path + '/requirement_ref', [key])
        if _ref(row['capability_ref']) not in caps:
            cap_ref = row['capability_ref']
            known = cap_ref['namespace'] == 'kym_node' and cap_ref['id'] in nodes
            if model and cap_ref['namespace'] == 'tco_m':
                known = cap_ref['id'] in model_nodes
            fail('RR_CAPABILITY_NOT_ELIGIBLE' if known else 'RR_REFERENCE_UNKNOWN', path + '/capability_ref', [key, cap_ref['id']])
        if not row['basis_refs']:
            fail('RR_RELATION_BASIS_MISSING', path + '/basis_refs', [key])
        if row['relation'] == 'support' and row['dependency_kind'] == 'none':
            fail('RR_SUPPORT_DEPENDENCY_MISSING', path + '/dependency_kind', [key])
        if row['relation'] == 'direct':
            direct.add((row['target_profile_id'], req['id']))
            if row['dependency_kind'] != 'none':
                fail('RR_DIRECT_DEPENDENCY_INVALID', path + '/dependency_kind', [key])
        identity = (row['target_profile_id'], _ref(req), _ref(row['capability_ref']), row['relation'], tuple(sorted(row['contribution_scope'])))
        if identity in relation_keys:
            fail('RR_RELATION_DUPLICATE', path, [key])
        relation_keys.add(identity)
    for i, row in enumerate(body['gaps']):
        path = '/gaps/' + str(i); tp = profiles.get(row['target_profile_id']); req = row['requirement_ref']
        statement_refs([req], path)
        if tp is None:
            fail('RR_REFERENCE_UNKNOWN', path, [row['id']])
        elif req['id'] not in tp.get('requirement_refs', []):
            fail('RR_REQUIREMENT_NOT_IN_TARGET', path, [row['id']])
        gap_keys.add((row['target_profile_id'], req['id']))
    for tp in profiles.values():
        statement_refs([{'namespace': 'kym_statement', 'id': key} for key in tp.get('requirement_refs', [])], '/kym/target_profiles')
        for req in tp.get('requirement_refs', []):
            if (tp['id'], req) not in direct | gap_keys:
                fail('RR_REQUIREMENT_UNMAPPED', '/relations', [tp['id'], req])
    graph = {key: row.get('supersedes', []) for key, row in statements.items()}
    for new, old_ids in graph.items():
        for old in old_ids:
            if old not in statements:
                fail('RR_SUPERSEDES_DANGLING', '/kym/statements/' + new, [new, old])
            elif statements[old].get('temporal_status') == 'current' and statements[old].get('support_status') != 'superseded':
                fail('RR_OLD_CURRENT_UNRECONCILED', '/kym/statements/' + old, [old, new])
    visiting, visited = set(), set()
    def cycle(key):
        if key in visiting:
            fail('RR_SUPERSEDES_CYCLE', '/kym/statements', [key]); return
        if key in visited:
            return
        visiting.add(key)
        for nxt in graph.get(key, []):
            if nxt in graph:
                cycle(nxt)
        visiting.remove(key); visited.add(key)
    for key in sorted(graph):
        cycle(key)
    measured = {row['role'][len('evidence/'):]: row['sha256'] for row in data['input_bindings'] if row['role'].startswith('evidence/')}
    dispositions = []
    for i, review in enumerate(body['conclusion_reviews']):
        path = '/conclusion_reviews/' + str(i); identity = review['disposition_id']
        old_refs, new_refs = review['old_statement_refs'], review['new_statement_refs']
        statement_refs(old_refs + new_refs + review['basis_refs'], path)
        statement_refs(review['new_context']['run_comparability']['basis_refs'], path + '/new_context/run_comparability/basis_refs')
        if review['old_context'] is not None:
            statement_refs(review['old_context']['run_comparability']['basis_refs'], path + '/old_context/run_comparability/basis_refs')
        if (not old_refs and (review['old_context'] is not None or review['decision'] in ('historical', 'superseded'))) or (old_refs and review['old_context'] is None):
            fail('RR_INITIAL_DISPOSITION_INVALID', path, [identity])
        if review['decision'] in ('historical', 'superseded'):
            for ref in old_refs:
                old = statements.get(ref['id'], {})
                if old.get('temporal_status') != 'past' and old.get('support_status') != 'superseded':
                    fail('RR_OLD_CURRENT_UNRECONCILED', path, [identity, ref['id']])
        if review['decision'] == 'superseded' and review['old_context'] is not None:
            match = _context_match(compare_contexts(review['old_context'], review['new_context']), supersession=True)
            if match != 'matches':
                fail('RR_CONCLUSION_CONTEXT_UNKNOWN' if match == 'unknown' else 'RR_CONCLUSION_CONTEXT_CONTRADICTION', path, [identity])
        supported = {_ref(x) for x in review['supported_condition_refs']}
        obs_context = contexts.get(review['observation_context_ref'])
        if supported and (not obs_context or not review['applicable_context_refs'] or not review['observation_refs']):
            fail('RR_REGISTRY_CONTEXT_UNKNOWN', path, [identity])
        if review['observation_context_ref'] != 'not_reviewed':
            if not obs_context:
                fail('RR_REGISTRY_CONTEXT_UNKNOWN', path + '/observation_context_ref', [identity])
            elif _context_match(compare_contexts(review['new_context'], obs_context['context']), supersession=True) != 'matches':
                fail('RR_DISPOSITION_SUPPORT_MISMATCH', path + '/observation_context_ref', [identity])
        for cid in review['applicable_context_refs']:
            target = contexts.get(cid)
            if not target:
                fail('RR_REGISTRY_CONTEXT_UNKNOWN', path + '/applicable_context_refs', [identity, cid])
            elif _context_match(compare_contexts(review['new_context'], target['context'])) != 'matches':
                fail('RR_DISPOSITION_SUPPORT_MISMATCH', path + '/applicable_context_refs', [identity, cid])
        for cond in supported:
            entry = external.get(cond)
            if not entry:
                fail('RR_REFERENCE_UNKNOWN', path + '/supported_condition_refs', [identity, cond[1]]); continue
            scope = entry['support_scope']; new_scope = review['new_context']['scope_ids']
            if scope is None or new_scope is None or not set(scope) <= set(new_scope) or entry['context_ref'] not in review['applicable_context_refs']:
                fail('RR_DISPOSITION_SUPPORT_MISMATCH', path + '/supported_condition_refs', [identity, cond[1]])
        covered_edges = set()
        for obs in review['observation_refs']:
            entry = external.get(_ref(obs))
            if not entry:
                fail('RR_REFERENCE_UNKNOWN', path + '/observation_refs', [identity, obs['id']]); continue
            source_ids = {x['id'] for x in entry['source_statement_refs']}
            if entry['context_ref'] != review['observation_context_ref'] or not source_ids or not source_ids & {x['id'] for x in new_refs + review['basis_refs']}:
                fail('RR_DISPOSITION_SUPPORT_MISMATCH', path + '/observation_refs', [identity, obs['id']])
            if not entry['evidence_bindings']:
                fail('RR_EVIDENCE_BINDING_MISSING', path + '/observation_refs', [identity, obs['id']])
            seen_roles = set()
            for binding in entry['evidence_bindings']:
                role = binding['role']
                if role in seen_roles:
                    fail('RR_DUPLICATE_ID', path + '/observation_refs/evidence_bindings', [identity, role])
                seen_roles.add(role)
                if role not in measured:
                    fail('RR_EVIDENCE_BINDING_MISSING', path + '/observation_refs', [identity, role])
                elif measured[role] != binding['sha256']:
                    fail('RR_BINDING_DIGEST_MISMATCH', path + '/observation_refs', [identity, role])
            for cond in entry['condition_refs']:
                cond_key = _ref(cond)
                if cond_key not in supported:
                    continue
                condition = external.get(cond_key)
                required_scope = condition.get('support_scope') if condition else None
                observation_scope = entry.get('support_scope')
                actual_context = contexts.get(entry.get('context_ref'), {}).get('context', {})
                actual_scope = actual_context.get('scope_ids')
                if (required_scope is None or observation_scope is None or actual_scope is None
                    or not set(required_scope) <= set(observation_scope)
                    or not set(required_scope) <= set(actual_scope)):
                    fail('RR_DISPOSITION_SUPPORT_MISMATCH', path + '/observation_refs',
                         [identity, obs['id'], cond['id']], '具体观察及其实际上下文不能覆盖条件支持范围')
                else:
                    covered_edges.add(cond_key)
        for cond in supported - covered_edges:
            fail('RR_DISPOSITION_SUPPORT_MISMATCH', path + '/observation_refs', [identity, cond[1]], '所列具体观察没有支持此条件')
        current_id = registry['current_context_ref']; current = contexts.get(current_id)
        if current_id == 'not_reviewed' or not current:
            state = 'unknown'
        elif current_id not in review['applicable_context_refs']:
            state = 'not_listed'
        else:
            state = _context_match(compare_contexts(review['new_context'], current['context']))
        dispositions.append({'disposition_id': identity, 'observation_refs': copy.deepcopy(review['observation_refs']),
            'covered_condition_refs': copy.deepcopy(review['supported_condition_refs']),
            'observation_context_ref': review['observation_context_ref'], 'applicable_context_refs': sorted(review['applicable_context_refs']),
            'current_scope_state': state, 'comparison_basis': ['适用集合成员与主体/版本/输入/环境/范围比较；matches不是pass或权威批准']})
        changed_ids = {x['id'] for x in old_refs + new_refs}
        required_entries = {('kym_node', key) for key, node in nodes.items() if changed_ids & set(node.get('statement_refs', []))}
        for ref in old_refs + new_refs:
            required_entries.update(('kym_node', key) for key in statements.get(ref['id'], {}).get('tree_node_ids', []))
        required_entries.update(key for key, entry in entries.items()
            if key[0] != 'reader_observation' and (key in external or key[0] in ('tco_m', 'reader_explanation'))
            and changed_ids & {x['id'] for x in entry.get('source_statement_refs', [])})
        actual = set()
        for impact in body['impact_dispositions']:
            if impact['disposition_id'] != identity:
                continue
            key = _ref(impact['entry_ref']); actual.add(key)
            required_refs = changed_ids & {ref['id'] for ref in entries.get(key, {}).get('source_statement_refs', [])}
            declared_refs = {ref['id'] for ref in impact['statement_refs']}
            if not required_refs <= declared_refs:
                fail('RR_IMPACT_DECISION_CONFLICT', '/impact_dispositions',
                     [impact['id'], identity], '处置未完整覆盖入口实际受本结论影响的陈述',
                     evidence={'missing_statement_ids': sorted(required_refs - declared_refs)})
            actual_sources = entries.get(key, {}).get('source_statement_refs', [])
            if impact['decision'] in ('historical', 'superseded') and not actual_sources:
                fail('RR_IMPACT_DECISION_CONFLICT', '/impact_dispositions',
                     [impact['id'], identity], '无可追canonical来源不能把未知入口标为历史')
            if impact['decision'] in ('historical', 'superseded') and any(
                statements.get(ref['id'], {}).get('temporal_status') == 'current'
                and statements.get(ref['id'], {}).get('support_status') != 'superseded'
                for ref in entries.get(key, {}).get('source_statement_refs', [])):
                fail('RR_IMPACT_DECISION_CONFLICT', '/impact_dispositions', [impact['id'], identity],
                     '入口标历史但引用的canonical陈述仍当前')
        for missing in required_entries - actual:
            fail('RR_IMPACT_MISSING', '/impact_dispositions', [identity, missing[1]], evidence={'namespace': missing[0]})
    seen_impacts = set()
    for i, impact in enumerate(body['impact_dispositions']):
        path = '/impact_dispositions/' + str(i); key = _ref(impact['entry_ref'])
        if impact['disposition_id'] not in reviews or key not in entries:
            fail('RR_REFERENCE_UNKNOWN', path, [impact['id']])
        statement_refs(impact['statement_refs'], path)
        if key in entries and ((entries[key].get('source_statement_refs') and not impact['statement_refs']) or not {ref['id'] for ref in impact['statement_refs']} <= {ref['id'] for ref in entries[key].get('source_statement_refs', [])}):
            fail('RR_IMPACT_DECISION_CONFLICT', path, [impact['id']], '入口处置引用不属于该入口的来源陈述')
        identity = (impact['disposition_id'], key)
        if identity in seen_impacts:
            fail('RR_IMPACT_DECISION_CONFLICT', path, [impact['id']])
        seen_impacts.add(identity)
    fail('RR_SEMANTIC_REVIEW_REQUIRED', '/', [], '结构核对不证明来源权威、必要支撑、自然语言scope或所有当前正文正确', severity='warning')
    findings.sort(key=lambda x: (x['path'], x['code'], x['subject_ids']))
    return findings, {'profiles': profiles, 'caps': caps, 'entries': entries, 'dispositions': dispositions}


def audit_relations(analysis: AnalysisSnapshot, *, context: ContextSnapshot) -> AuditSnapshot:
    body, data = _checked(analysis, context)
    findings, _ = _run_audit(body, data)
    return AuditSnapshot(analysis.sha256, context.sha256, analysis.schema_sha256, _canonical({'findings': findings}))


def project_relations(analysis: AnalysisSnapshot, *, context: ContextSnapshot,
                      audit: AuditSnapshot) -> ProjectionSnapshot:
    body, data = _checked(analysis, context)
    current = audit_relations(analysis, context=context)
    if not isinstance(audit, AuditSnapshot) or current != audit:
        raise ValueError('RR_AUDIT_BINDING_MISMATCH')
    if any(x['severity'] == 'error' for x in _decode(audit.raw)['findings']):
        raise ValueError('RR_PROJECTION_BLOCKED')
    _, indices = _run_audit(body, data)
    def ordered(rows, key='id'):
        return sorted(copy.deepcopy(rows), key=lambda row: row[key])
    targets = []
    for key, profile in sorted(indices['profiles'].items()):
        reqs = []
        for req in sorted(set(profile.get('requirement_refs', []))):
            rows = [r for r in body['relations'] if r['target_profile_id'] == key and r['requirement_ref']['id'] == req]
            reqs.append({'requirement_ref': {'namespace': 'kym_statement', 'id': req},
                'direct_relation_ids': sorted(r['id'] for r in rows if r['relation'] == 'direct'),
                'support_relation_ids': sorted(r['id'] for r in rows if r['relation'] == 'support'),
                'gap_ids': sorted(g['id'] for g in body['gaps'] if g['target_profile_id'] == key and g['requirement_ref']['id'] == req)})
        targets.append({'target_profile_id': key, 'requirements': reqs})
    capabilities, unassigned = [], []
    for key in sorted(indices['caps']):
        rows = [r for r in body['relations'] if _ref(r['capability_ref']) == key]
        ref = {'namespace': key[0], 'id': key[1]}
        if not rows:
            unassigned.append(ref)
        capabilities.append({'capability_ref': ref, 'relation_ids': sorted(r['id'] for r in rows),
            'target_profile_ids': sorted(set(r['target_profile_id'] for r in rows)),
            'requirement_refs': [{'namespace': ns, 'id': rid} for ns, rid in sorted({_ref(r['requirement_ref']) for r in rows})]})
    projection = {'schema': 'kym_tco.revision_relations_projection.v1', 'semantic_review': 'not_observed',
        'analysis_set_id': body['analysis_set_id'], 'product_id': body['product_id'],
        'targets': targets, 'capabilities': capabilities, 'unassigned_capabilities': unassigned,
        'relations': ordered(body['relations']), 'conclusion_reviews': ordered(body['conclusion_reviews'], 'disposition_id'),
        'impact_dispositions': ordered(body['impact_dispositions']), 'gaps': ordered(body['gaps']),
        'entry_registry': [{'entry_ref': {'namespace': ns, 'id': key}, 'anchor': 'a-' + _sha((ns + '\0' + key).encode('utf-8'))[:20]} for ns, key in sorted(indices['entries'])],
        'current_context_ref': data['registry']['current_context_ref'], 'disposition_registry': ordered(indices['dispositions'], 'disposition_id'),
        'boundaries': ['结构适用matches不代表观察pass、Coverage、Met或批准', '未登记间接入口与自然语言权威/范围/必要支撑仍需独立语义审查']}
    _validate(projection, _schema(analysis.schema_raw, 'projection'))
    raw = _canonical(projection)
    return ProjectionSnapshot(analysis.sha256, context.sha256, _sha(audit.raw), raw)


def lookup_conclusion(projection: ProjectionSnapshot, disposition_id: str,
                      observation_context: Optional[Mapping] = None) -> dict:
    if not isinstance(projection, ProjectionSnapshot):
        raise ValueError('RR_SNAPSHOT_INVALID: projection')
    value = _decode(projection.raw)
    if value.get('schema') != 'kym_tco.revision_relations_projection.v1' or value.get('semantic_review') != 'not_observed':
        raise ValueError('RR_SNAPSHOT_INVALID: projection形状')
    for review in value.get('conclusion_reviews', []):
        if review.get('disposition_id') == disposition_id:
            return {'review': copy.deepcopy(review),
                'compare_old': compare_contexts(review['old_context'], observation_context) if observation_context is not None and review['old_context'] is not None else None,
                'compare_new': compare_contexts(review['new_context'], observation_context) if observation_context is not None else None}
    raise ValueError('RR_CONCLUSION_UNKNOWN')
