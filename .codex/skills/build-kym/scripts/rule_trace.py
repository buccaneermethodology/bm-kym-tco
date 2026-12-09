"""纯标准库、无 I/O 的候选规则条件分析；不是 Coverage 或独立验收。"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import html
import json
from pathlib import PurePosixPath
import re
from urllib.parse import unquote, urlsplit


@dataclass(frozen=True)
class TraceSnapshot:
    raw: bytes
    sha256: str
    schema_raw: bytes
    schema_sha256: str


@dataclass(frozen=True)
class ContextSnapshot:
    raw: bytes
    sha256: str


@dataclass(frozen=True)
class AuditSnapshot:
    trace_sha256: str
    context_sha256: str
    raw: bytes


@dataclass(frozen=True)
class ProjectionSnapshot:
    trace_sha256: str
    context_sha256: str
    audit_sha256: str
    raw: bytes


def _sha(raw):
    return hashlib.sha256(raw).hexdigest()


def _canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True,
                      separators=(',', ':'), allow_nan=False).encode('utf-8')


def _parse(raw):
    if not isinstance(raw, bytes):
        raise ValueError('TRACE_BYTES_REQUIRED：快照必须为 bytes')
    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise ValueError('TRACE_DUPLICATE_KEY：' + key)
            result[key] = value
        return result
    def constant(value):
        raise ValueError('TRACE_NONFINITE：' + value)
    try:
        return json.loads(raw.decode('utf-8'), object_pairs_hook=pairs,
                          parse_constant=constant)
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError('TRACE_JSON_INVALID：' + str(exc)) from exc


_KEYWORDS = {'$schema', 'type', 'properties', 'additionalProperties', 'required',
             'items', 'minLength', 'minItems', 'pattern', 'const', 'enum'}


def _check_schema(schema):
    if not isinstance(schema, dict) or set(schema) - _KEYWORDS:
        raise ValueError('TRACE_SCHEMA_KEYWORD：schema 含未支持关键字或非对象')
    if schema.get('type') not in {'object', 'array', 'string'}:
        raise ValueError('TRACE_SCHEMA_TYPE：只支持 object/array/string')
    for child in schema.get('properties', {}).values():
        _check_schema(child)
    if isinstance(schema.get('additionalProperties'), dict):
        _check_schema(schema['additionalProperties'])
    if 'items' in schema:
        _check_schema(schema['items'])


def _schema_errors(value, schema, path='$'):
    typ = {'object': dict, 'array': list, 'string': str}[schema['type']]
    if not isinstance(value, typ):
        return [path + ' 类型应为 ' + schema['type']]
    errors = []
    if 'const' in schema and value != schema['const']:
        errors.append(path + ' 常量不匹配')
    if 'enum' in schema and value not in schema['enum']:
        errors.append(path + ' 枚举不匹配')
    if isinstance(value, str):
        if len(value) < schema.get('minLength', 0) or (schema.get('minLength', 0) and not value.strip()):
            errors.append(path + ' 不得为空')
        if 'pattern' in schema and not re.search(schema['pattern'], value):
            errors.append(path + ' 格式不匹配')
    if isinstance(value, list):
        if len(value) < schema.get('minItems', 0):
            errors.append(path + ' 元素不足')
        for i, item in enumerate(value):
            errors.extend(_schema_errors(item, schema['items'], path + '/' + str(i)))
    if isinstance(value, dict):
        props = schema.get('properties', {})
        errors += [path + '/' + k + ' 缺失' for k in schema.get('required', []) if k not in value]
        for key, item in value.items():
            if key in props:
                errors.extend(_schema_errors(item, props[key], path + '/' + key))
            elif schema.get('additionalProperties') is False:
                errors.append(path + '/' + key + ' 未允许的字段')
            elif isinstance(schema.get('additionalProperties'), dict):
                errors.extend(_schema_errors(item, schema['additionalProperties'], path + '/' + key))
    return errors


def _safe_path(value):
    if not isinstance(value, str) or not value or value != unquote(value):
        return False
    parsed = urlsplit(value)
    return not (parsed.scheme or parsed.netloc or parsed.query or parsed.fragment
                or PurePosixPath(value).is_absolute() or '\\' in value or ':' in value
                or any(p in {'', '.', '..'} for p in value.split('/'))
                or any(ord(c) < 32 for c in value))


def _binding(item):
    return (item.get('kind'), item.get('path'), item.get('sha256'))


def _ref(value, namespace):
    if not isinstance(value, dict) or set(value) != {'namespace', 'id'} or value.get('namespace') != namespace:
        raise ValueError('TRACE_REFERENCE_NAMESPACE：要求 ' + namespace)
    return value['id']


def load_trace(raw: bytes, *, expected_sha256: str, schema_raw: bytes) -> TraceSnapshot:
    if not isinstance(raw, bytes) or _sha(raw) != expected_sha256:
        raise ValueError('TRACE_DIGEST_MISMATCH：trace 原字节摘要不匹配')
    schema = _parse(schema_raw)
    _check_schema(schema)
    trace = _parse(raw)
    errors = _schema_errors(trace, schema)
    if errors:
        raise ValueError('TRACE_SCHEMA_INVALID：' + '; '.join(errors))
    return TraceSnapshot(raw, expected_sha256, schema_raw, _sha(schema_raw))


def freeze_context(context: dict) -> ContextSnapshot:
    if not isinstance(context, dict):
        raise ValueError('TRACE_CONTEXT_INVALID：context 必须是对象')
    raw = _canonical(context)
    return ContextSnapshot(raw, _sha(raw))


def _snapshots(trace, context):
    if (not isinstance(trace, TraceSnapshot) or not isinstance(context, ContextSnapshot)
            or not isinstance(trace.raw, bytes) or not isinstance(trace.schema_raw, bytes)
            or not isinstance(context.raw, bytes)
            or any(not isinstance(x, str) for x in (trace.sha256, trace.schema_sha256, context.sha256))
            or _sha(trace.raw) != trace.sha256 or _sha(context.raw) != context.sha256
            or _sha(trace.schema_raw) != trace.schema_sha256):
        raise ValueError('TRACE_SNAPSHOT_MISMATCH：快照身份不符')
    schema = _parse(trace.schema_raw)
    _check_schema(schema)
    document = _parse(trace.raw)
    errors = _schema_errors(document, schema)
    if errors:
        raise ValueError('TRACE_SCHEMA_INVALID：' + '; '.join(errors))
    return document, _parse(context.raw)


_LABELS = {
    'not_mapped': '未建映射', 'not_run': '未执行', 'evidence_pending': '证据待核',
    'applicability_pending': '适用性待核', 'supported_within_scope': '仅指定范围有支持',
    'failed_within_scope': '指定范围失败', 'conflicting': '存在未决冲突',
}

_SHARED_PROTOCOL = 'kym_tco.rule_registry_context.v2'
_PHASE_PROTOCOL = 'kym_tco.rule_registry_context.v3'
_LEGACY_CONTEXT_FIELDS = {'kym', 'capabilities', 'input_bindings', 'resolved_evidence', 'relations',
                         'observation_contexts', 'current_context_ref', 'dispositions', 'legacy_assessments'}
_SHARED_CONTEXT_FIELDS = _LEGACY_CONTEXT_FIELDS | {'context_protocol', 'analysis_set_id', 'product_id',
    'evidence_roles', 'observation_entries', 'entry_registry'}


def _context_mode(context):
    if context.get('context_protocol') == _PHASE_PROTOCOL:
        return 'shared-v3' if set(context) == _SHARED_CONTEXT_FIELDS | {'phase_contract'} else 'invalid'
    if context.get('context_protocol') == _SHARED_PROTOCOL:
        return 'shared' if set(context) == _SHARED_CONTEXT_FIELDS else 'invalid'
    return 'legacy' if set(context) == _LEGACY_CONTEXT_FIELDS else 'invalid'


_NATIVE_FIELDS = {'subject', 'version', 'run_id', 'input_ids', 'scope_ids', 'environment',
                  'authority', 'observed_at', 'claim_ceiling', 'run_comparability'}
_SHARED_DISPOSITION_FIELDS = {'analysis_binding', 'decision', 'statement_refs', 'old_statement_refs',
    'new_statement_refs', 'old_context', 'new_context', 'covered_condition_refs', 'observation_context_ref',
    'applicable_context_refs', 'observation_refs', 'observation_condition_edges', 'current_scope_state',
    'comparison_basis', 'basis', 'claim_ceiling'}


def _nonblank_text(value):
    return isinstance(value, str) and bool(value.strip())


_READER_BINDINGS = {
    'normalized_kym': ('reader-kym', {'product_root'}),
    'detail': ('reader-detail', {'reader_input', 'product_root'}),
    'output_binding': ('output-binding', {'package_dir'}),
}


def _phase_shape_errors(ctx):
    """只核已捕获 context 的阶段形状与配对；实际文件和包验证属于 outer。"""
    errors = []
    contract = ctx['phase_contract']
    if (not isinstance(contract, dict)
            or set(contract) != {'phase', 'reader_binding', 'legacy_check_mode'}
            or contract.get('phase') not in ('input-draft', 'reader-input')):
        return [('TRACE_PHASE_CONTRACT', 'phase_contract', '阶段对象字段或阶段不符合共同第三版')]
    if contract['phase'] == 'input-draft':
        if (contract['reader_binding'] is not None
                or contract['legacy_check_mode'] != 'not_applicable_input_draft'):
            errors.append(('TRACE_PHASE_CONTRACT', 'input-draft', '输入阶段不得带当前 reader 绑定或声称执行 legacy'))
        if ctx['legacy_assessments'] != []:
            errors.append(('TRACE_PHASE_INPUT_LEGACY', 'legacy_assessments', '输入阶段不得携带尚未执行的 legacy 阅读审计'))
        if any(binding['kind'] in {value[0] for value in _READER_BINDINGS.values()}
               for binding in ctx['input_bindings']):
            errors.append(('TRACE_PHASE_READER_BINDING', 'input-draft', '输入阶段不得带当前 reader 三件绑定'))
        return errors
    reader = contract['reader_binding']
    if (contract['legacy_check_mode'] != 'required_reader_input'
            or not isinstance(reader, dict) or set(reader) != set(_READER_BINDINGS)):
        return [('TRACE_PHASE_CONTRACT', 'reader-input', '阅读阶段必须要求 legacy 并明确当前三件 FileRef')]
    for name, (kind, scopes) in _READER_BINDINGS.items():
        value = reader[name]
        if (not isinstance(value, dict) or set(value) != {'path_scope', 'path', 'byte_sha256'}
                or not isinstance(value.get('path_scope'), str) or value['path_scope'] not in scopes
                or not _safe_path(value.get('path'))
                or not isinstance(value.get('byte_sha256'), str)
                or not re.fullmatch('[0-9a-f]{64}', value['byte_sha256'])):
            errors.append(('TRACE_PHASE_READER_BINDING', name, '当前 FileRef 字段、专属 scope、路径或原字节摘要不合法'))
            continue
        actual = [binding for binding in ctx['input_bindings'] if binding['kind'] == kind]
        expected = dict(kind=kind, path=value['path'], sha256=value['byte_sha256'])
        if actual != [expected]:
            errors.append(('TRACE_PHASE_READER_BINDING', name, '当前 FileRef 与唯一外层捕获 kind/path/sha256 不符'))
    return errors


def _phase_audit_fields(ctx, *, executed):
    contract = ctx.get('phase_contract')
    phase = contract.get('phase') if isinstance(contract, dict) else None
    if phase not in ('input-draft', 'reader-input'):
        phase = None
    # 无效 context 没有进入完整分析，不把阶段标签当作已执行的证明。
    scope = dict(rule_condition_observation_audit='not_run_invalid_context',
                 legacy_assessment_audit='not_run_invalid_context')
    if executed:
        scope.update(rule_condition_observation_audit='performed',
                     legacy_assessment_audit='not_run_input_draft' if phase == 'input-draft' else 'performed')
    return dict(phase=phase, check_scope=scope)


def _shared_shape_errors(ctx):
    """只核纯消费者 shape；不能证明 context 来自真正的捕获 factory。"""
    errors = []
    if not isinstance(ctx.get('kym'), dict) or not isinstance(ctx.get('capabilities'), dict):
        return [('TRACE_SHARED_SHAPE', 'context', '共享 KYM 与能力必须是实际对象')]
    if (not isinstance(ctx['kym'].get('statements'), list) or any(not isinstance(s, dict)
            or not isinstance(s.get('id'), str) for s in ctx['kym']['statements'])):
        return [('TRACE_SHARED_SHAPE', 'kym', '共享 KYM 必须提供具名原陈述数组')]
    def shape(value, fields, subject):
        good = isinstance(value, dict) and set(value) == fields
        if not good:
            errors.append(('TRACE_SHARED_SHAPE', subject, '共享对象字段不符，不允许删除字段退旧模式'))
        return good
    known_statements = {s['id'] for s in ctx.get('kym', {}).get('statements', [])}
    def refs(values, namespace):
        good = isinstance(values, list) and all(isinstance(r, dict) and set(r) == {'namespace', 'id'}
            and r['namespace'] == namespace and isinstance(r['id'], str) and r['id']
            and (namespace != 'kym_statement' or r['id'] in known_statements) for r in values)
        return good and len({r['id'] for r in values}) == len(values)
    def roles(values):
        return isinstance(values, list) and all(isinstance(r, dict) and set(r) == {'role', 'sha256'}
            and isinstance(r['role'], str) and r['role'] and isinstance(r['sha256'], str)
            and re.fullmatch('[0-9a-f]{64}', r['sha256']) for r in values) and len({r['role'] for r in values}) == len(values)
    def native(value, subject):
        if not shape(value, _NATIVE_FIELDS, subject):
            return
        strings = _NATIVE_FIELDS - {'input_ids', 'scope_ids', 'run_comparability'}
        good = all(isinstance(value[k], str) and value[k].strip() for k in strings)
        for k in ('input_ids', 'scope_ids'):
            ids = value[k]
            good = good and (ids is None or isinstance(ids, list) and all(isinstance(i, str) and i for i in ids)
                            and len(set(ids)) == len(ids))
        run = value['run_comparability']
        good = good and shape(run, {'kind', 'rationale', 'basis_refs'}, subject + '/run_comparability')
        if good:
            good = (run['kind'] in {'same_closure', 'different_closure', 'unknown'}
                    and isinstance(run['rationale'], str) and bool(run['rationale'].strip())
                    and refs(run['basis_refs'], 'kym_statement'))
        if not good:
            errors.append(('TRACE_SHARED_NATIVE_CONTEXT', subject, '原生上下文字段/集合/可比状态不合法'))
    for k in ('analysis_set_id', 'product_id'):
        if not isinstance(ctx[k], str) or not ctx[k].strip():
            errors.append(('TRACE_SHARED_IDENTITY', k, '共享集合和产品身份必须明确'))
    if not isinstance(ctx['current_context_ref'], str) or not ctx['current_context_ref']:
        errors.append(('TRACE_SHARED_SHAPE', 'current_context_ref', '当前上下文必须为明确 ID 或 not_reviewed'))
    if not isinstance(ctx.get('kym'), dict) or ctx['kym'].get('product_id') != ctx['product_id']:
        errors.append(('TRACE_SHARED_PRODUCT_MISMATCH', 'kym', '共享产品与实际 KYM 不同'))
    for key in ('evidence_roles', 'observation_entries', 'observation_contexts', 'dispositions', 'relations'):
        if not isinstance(ctx.get(key), dict):
            errors.append(('TRACE_SHARED_SHAPE', key, '共享 registry 必须是 ID 字典'))
    if errors:
        return errors
    for key, value in ctx['observation_contexts'].items():
        native(value, key)
    for role, binding in ctx['evidence_roles'].items():
        if not isinstance(role, str) or not role:
            errors.append(('TRACE_SHARED_ROLE_BINDING', str(role), '证据 role 必须是非空稳定 ID'))
            continue
        if not shape(binding, {'path', 'sha256'}, role):
            continue
        if (not _safe_path(binding['path']) or not isinstance(binding['sha256'], str)
                or not re.fullmatch('[0-9a-f]{64}', binding['sha256'])):
            errors.append(('TRACE_SHARED_ROLE_BINDING', role, '证据 role 必须绑定原路径和捕获摘要'))
    relation_fields = {'analysis_binding', 'target_profile_id', 'target_entry_ref', 'requirement_ref',
        'capability_ref', 'relation', 'basis', 'source_refs', 'contribution_scope', 'uncovered'}
    for key, value in ctx['relations'].items():
        if not shape(value, relation_fields, key):
            continue
        if (not refs([value['requirement_ref']], 'kym_statement')
                or not refs([value['target_entry_ref']], 'reader_explanation')
                or not refs(value['source_refs'], 'kym_statement')
                or not isinstance(value['target_profile_id'], str)):
            errors.append(('TRACE_SHARED_RELATION_SHAPE', key, '目标关系的来源、TP及入口必须明确'))
    entry_fields = {'source_statement_refs', 'capability_ref', 'context_ref', 'support_scope',
                    'condition_refs', 'basis_refs', 'evidence_bindings'}
    for key, value in ctx['observation_entries'].items():
        if not shape(value, entry_fields, key):
            continue
        if (not refs(value['source_statement_refs'], 'kym_statement') or not refs(value['basis_refs'], 'kym_statement')
                or not refs(value['condition_refs'], 'rule_condition') or not roles(value['evidence_bindings'])
                or not isinstance(value['context_ref'], str) or not isinstance(value['support_scope'], list)
                or not all(isinstance(i, str) for i in value['support_scope'])):
            errors.append(('TRACE_SHARED_OBSERVATION_SHAPE', key, '观察必须保留明确来源/条件/role/原生上下文'))
        cap = value['capability_ref']
        if (not isinstance(cap, dict) or set(cap) != {'namespace', 'id'}
                or not isinstance(cap.get('id'), str) or cap['id'] not in ctx['capabilities']
                or cap.get('namespace') != ctx['capabilities'].get(cap['id'], {}).get('namespace')
                or not isinstance(value['context_ref'], str) or value['context_ref'] not in ctx['observation_contexts']):
            errors.append(('TRACE_SHARED_OBSERVATION_REFERENCE', key, '实际观察的能力或原生上下文引用不存在'))
    edge_fields = {'observation_ref', 'condition_ref', 'source_statement_refs', 'evidence_roles',
                   'observation_context_ref', 'conclusion_side'}
    for key, value in ctx['dispositions'].items():
        if not shape(value, _SHARED_DISPOSITION_FIELDS, key):
            continue
        for field in ('basis', 'claim_ceiling'):
            if not _nonblank_text(value[field]):
                errors.append(('TRACE_SHARED_DISPOSITION_TEXT', key + '/' + field,
                               '处置依据及声明上限必须为去空白后非空文本'))
        native(value['new_context'], key + '/new_context')
        if value['old_context'] is not None:
            native(value['old_context'], key + '/old_context')
        for f, ns in (('statement_refs', 'kym_statement'), ('old_statement_refs', 'kym_statement'),
                ('new_statement_refs', 'kym_statement'), ('covered_condition_refs', 'rule_condition'),
                ('observation_refs', 'reader_observation')):
            if not refs(value[f], ns):
                errors.append(('TRACE_SHARED_REFERENCE', key + '/' + f, '共享引用命名空间或集合错误'))
        if not isinstance(value['current_scope_state'], str) or value['current_scope_state'] not in {'matches', 'not_listed', 'mismatch', 'unknown'}:
            errors.append(('TRACE_SHARED_CURRENT_STATE', key, '不是生产方的当前适用枚举'))
        if not isinstance(value['decision'], str) or value['decision'] not in {'retain', 'historical', 'superseded', 'coexist', 'disputed'}:
            errors.append(('TRACE_SHARED_DISPOSITION_DECISION', key, '不是生产方的结论处置枚举'))
        if not isinstance(value['comparison_basis'], list) or not all(isinstance(x, str) for x in value['comparison_basis']):
            errors.append(('TRACE_SHARED_SHAPE', key, '比较依据必须保留文字数组'))
        if not isinstance(value['observation_condition_edges'], list):
            errors.append(('TRACE_SHARED_SHAPE', key, '逐观察条件边必须为数组'))
            continue
        seen = set()
        for edge in value['observation_condition_edges']:
            if not shape(edge, edge_fields, key + '/edge'):
                continue
            if (not refs([edge['observation_ref']], 'reader_observation')
                    or not refs([edge['condition_ref']], 'rule_condition')
                    or not refs(edge['source_statement_refs'], 'kym_statement') or not roles(edge['evidence_roles'])
                    or not isinstance(edge['conclusion_side'], str) or edge['conclusion_side'] not in {'old', 'new', 'unknown'}
                    or not isinstance(edge['observation_context_ref'], str)):
                errors.append(('TRACE_SHARED_EDGE_SHAPE', key, '具体观察/条件/来源/role/side 必须明确'))
                continue
            identity = (edge['observation_ref']['id'], edge['condition_ref']['id'])
            if identity in seen:
                errors.append(('TRACE_SHARED_DUPLICATE_EDGE', key, '同一处置的具体观察条件边重复或冲突'))
            seen.add(identity)
    return errors


def _public_anchor(namespace, identifier):
    return 'a-' + _sha((namespace + '\0' + identifier).encode('utf-8'))[:20]


def _shared_entry_errors(doc, ctx):
    errors, entries, anchors = [], {}, set()
    if not isinstance(ctx['entry_registry'], list):
        return [('TRACE_SHARED_ENTRY_REGISTRY', 'entry_registry', '公共入口必须为数组')]
    for entry in ctx['entry_registry']:
        ref = entry.get('entry_ref') if isinstance(entry, dict) else None
        if (not isinstance(entry, dict) or set(entry) != {'entry_ref', 'anchor'} or not isinstance(ref, dict)
                or set(ref) != {'namespace', 'id'} or not all(isinstance(v, str) and v for v in ref.values())
                or not isinstance(entry['anchor'], str)):
            errors.append(('TRACE_SHARED_ENTRY_SHAPE', 'entry_registry', '公共入口必须有明确 ref 和 anchor'))
            continue
        identity = (ref['namespace'], ref['id'])
        if entry['anchor'] != _public_anchor(*identity) or identity in entries or entry['anchor'] in anchors:
            errors.append(('TRACE_SHARED_ENTRY_CONFLICT', ref['id'], '公共 anchor 错误或 ref/anchor 重复'))
        entries[identity] = entry['anchor']
        anchors.add(entry['anchor'])
    required = {(row['capability_ref']['namespace'], row['capability_ref']['id']) for row in doc['capability_rules']}
    required |= {('rule', ref['id']) for row in doc['capability_rules'] for ref in row['local_rule_refs']}
    required |= {('rule_condition', row['id']) for row in doc['conditions']}
    required |= {('reader_scenario', row['id']) for row in doc['scenarios']}
    required |= {('reader_observation', row['id']) for row in doc['observations']}
    for key, relation in ctx['relations'].items():
        if not isinstance(relation, dict):
            continue
        tp = next((p for p in ctx['kym'].get('target_profiles', []) if p['id'] == relation.get('target_profile_id')), None)
        q = relation.get('requirement_ref', {}).get('id')
        target = {'namespace': 'reader_explanation', 'id': 'tp-requirement/' + str(relation.get('target_profile_id')) + '/' + str(q)}
        if not tp or q not in tp.get('requirement_refs', []) or relation.get('target_entry_ref') != target:
            errors.append(('TRACE_SHARED_TARGET_ENTRY', key, '目标必须属于具体 TP 且指向其唯一要求阅读位置'))
        required.add((target['namespace'], target['id']))
    for identity in sorted(required - set(entries)):
        errors.append(('TRACE_SHARED_ENTRY_MISSING', identity[1], '实际规则/条件/场景/观察/目标的公共入口缺失'))
    return errors


def _native_comparison(source, current):
    if not source or not current:
        return 'unknown'
    def unknown(value):
        return value is None or isinstance(value, str) and value.strip().casefold() in {'unknown', 'not_reviewed', '未知', ''}
    pending = False
    for field in ('subject', 'version', 'environment'):
        if unknown(source[field]) or unknown(current[field]):
            pending = True
        elif source[field] != current[field]:
            return 'mismatch'
    for field in ('input_ids', 'scope_ids'):
        if source[field] is None or current[field] is None:
            pending = True
            continue
        a, b = set(source[field]), set(current[field])
        if (field == 'input_ids' and a != b) or (field == 'scope_ids' and not b <= a):
            return 'mismatch'
    if any(unknown(source[k]) or unknown(current[k]) for k in ('run_id', 'authority', 'claim_ceiling')):
        pending = True
    if not unknown(source['run_id']) and not unknown(current['run_id']) and source['run_id'] != current['run_id']:
        run = current['run_comparability']
        if run['kind'] == 'different_closure':
            return 'mismatch'
        if run['kind'] != 'same_closure' or not run['basis_refs']:
            pending = True
    return 'unknown' if pending else 'matches'


def _shared_mapping(o, mapping, condition, ctx, available_analysis, add):
    """核查共享授权边；实际状态聚合仍由唯一 _analyze 路径计算。"""
    key = o['id']
    reasons = []
    disposition = ctx['dispositions'].get(mapping['conclusion_disposition_ref']['id'])
    entry = ctx['observation_entries'].get(key)
    current = ctx['observation_contexts'].get(ctx['current_context_ref'])
    observed = ctx['observation_contexts'].get(o['context_ref'])
    answer = dict(valid=False, applicable=False, side='unknown', reasons=reasons)
    if not disposition or not entry:
        reasons.append('缺少此观察身份的实际 registry entry 或结论处置，不能借同上下文观察')
        return answer
    edges = [e for e in disposition['observation_condition_edges'] if
             e['observation_ref'] == {'namespace': 'reader_observation', 'id': key}
             and e['condition_ref'] == mapping['condition_ref']]
    if len(edges) != 1:
        reasons.append('未提供此观察到此条件的唯一实际边，不能用两个集合的笛卡尔积补齐')
        return answer
    edge = edges[0]
    side = edge['conclusion_side']
    answer['side'] = side
    def refs(values):
        return {(r['namespace'], r['id']) for r in values}
    statement_ids = {s['id'] for s in ctx['kym'].get('statements', [])}
    sources = refs(entry['source_statement_refs'])
    basis = refs(entry['basis_refs'])
    side_sources = refs(disposition['new_statement_refs'] if side == 'new' else disposition['old_statement_refs'])
    side_context = disposition['new_context'] if side == 'new' else disposition['old_context']
    edge_roles = {(r['role'], r['sha256']) for r in edge['evidence_roles']}
    entry_roles = {(r['role'], r['sha256']) for r in entry['evidence_bindings']}
    captured = {(e['path'], e['sha256']) for e in ctx['resolved_evidence']}
    observed_files = {(e['path'], e['sha256']) for e in o['evidence_refs']}
    role_good = bool(edge_roles) and edge_roles == entry_roles
    for role, digest in edge_roles:
        actual = ctx['evidence_roles'].get(role)
        role_good = bool(role_good and actual and actual['sha256'] == digest
            and (actual['path'], digest) in captured and (actual['path'], digest) in observed_files)
    binding = disposition['analysis_binding']
    checks = [
        ((binding['path'], binding['sha256']) in available_analysis, '结论分析文件未与捕获绑定一致'),
        (condition['capability_ref'] == mapping['capability_ref'] == entry['capability_ref'], '观察条件能力归属不符'),
        (mapping['condition_ref'] in entry['condition_refs'] and mapping['condition_ref'] in disposition['covered_condition_refs'], '实际 entry 或处置未覆盖此条件'),
        (entry['context_ref'] == o['context_ref'] == edge['observation_context_ref'] and observed is not None, '边未连接实际原观察上下文'),
        (bool(sources) and sources == refs(edge['source_statement_refs']) and sources <= side_sources, '旧新侧来源不明确或与实际 entry 不同'),
        (all(ns == 'kym_statement' and sid in statement_ids for ns, sid in sources | basis)
            and (condition['rule_ref']['namespace'], condition['rule_ref']['id']) in basis, '观察来源或规则依据不存在'),
        (side in {'old', 'new'} and side_context == observed, '原观察与其声明旧新侧原生事实不同或side未知'),
        (role_good, '具体 role/path/摘要未同时匹配捕获、实际 entry 和本观察证据'),
        (_nonblank_text(disposition['basis']) and _nonblank_text(disposition['claim_ceiling']), '处置依据或声明上限不是明确非空白文本'),
        (refs(disposition['statement_refs']) == refs(disposition['old_statement_refs']) | refs(disposition['new_statement_refs']), '兼容来源并集与旧新来源不一致'),
    ]
    if side == 'new':
        checks.append(({'namespace': 'reader_observation', 'id': key} in disposition['observation_refs'], '此观察不在明确新侧观察名单'))
    else:
        checks.append(({'namespace': 'reader_observation', 'id': key} not in disposition['observation_refs'], '旧侧观察不能冒用新侧名单'))
    new_context = ctx['observation_contexts'].get(disposition['observation_context_ref'])
    checks.append((new_context == disposition['new_context'], '处置的新侧原观察上下文连接不符'))
    for good, reason in checks:
        if not good:
            reasons.append(reason)
    valid = all(bool(good) for good, _ in checks)
    comparison = _native_comparison(disposition['new_context'], current)
    state = disposition['current_scope_state']
    listed = ctx['current_context_ref'] in disposition['applicable_context_refs']
    if state == 'mismatch' or listed and comparison == 'mismatch':
        add('TRACE_SHARED_CURRENT_MISMATCH', key, '生产方当前范围显式矛盾，不能降级 legacy')
    current_good = state == 'matches' and listed and comparison == 'matches'
    if not current_good:
        reasons.append('当前范围为 ' + state + '，或原生身份/输入/范围/可比性尚未核实，原结果不能升级')
    answer.update(valid=valid, current_good=current_good,
        applicable=bool(valid and current_good and side == 'new'
            and disposition['decision'] in {'retain', 'coexist', 'superseded'}))
    return answer


def _analyze(doc, ctx):
    findings, evidence_bindings = [], {}
    def add(code, subject, message, severity='error'):
        findings.append(dict(code=code, severity=severity, subject_id=str(subject), message=message))
    mode = _context_mode(ctx)
    if mode == 'invalid':
        add('TRACE_CONTEXT_SHAPE', 'context', 'context 根字段必须符合冻结适配合同')
        return findings, {}, []
    shared = mode in ('shared', 'shared-v3')
    phase_v3 = mode == 'shared-v3'
    if shared:
        for code, subject, message in _shared_shape_errors(ctx):
            add(code, subject, message)
        if findings:
            return findings, {}, []
    for key in ('kym', 'capabilities', 'relations', 'observation_contexts', 'dispositions'):
        if not isinstance(ctx.get(key), dict):
            add('TRACE_CONTEXT_SHAPE', key, '适配字段必须为字典')
    for key in ('input_bindings', 'resolved_evidence', 'legacy_assessments'):
        if not isinstance(ctx.get(key), list):
            add('TRACE_CONTEXT_SHAPE', key, '适配字段必须为数组')
    if findings:
        return findings, {}, []
    kym, caps = ctx['kym'], ctx['capabilities']
    for key, cap in caps.items():
        if (not isinstance(cap, dict) or set(cap) != {'namespace', 'source_statement_ids', 'coverage_requirement_ids'}
                or cap.get('namespace') not in {'kym_node', 'tco_m'}
                or not isinstance(cap.get('source_statement_ids'), list)
                or not isinstance(cap.get('coverage_requirement_ids'), list)):
            add('TRACE_CONTEXT_CAPABILITY_SHAPE', key, '实际能力须为明确模式及原陈述/TCO要求数组')
    context_fields = _NATIVE_FIELDS if shared else {'subject', 'version_or_run', 'inputs_scope', 'environment', 'authority', 'observed_at', 'claim_ceiling'}
    for key, value in ctx['observation_contexts'].items():
        if (not isinstance(value, dict) or set(value) != context_fields
                or not shared and any(not isinstance(x, str) or not x.strip() for x in value.values())):
            add('TRACE_CONTEXT_OBSERVATION_SHAPE', key, '观察上下文的七个事实轴须完整明确')
    for key in ('input_bindings', 'resolved_evidence'):
        expected = {'kind', 'path', 'sha256'} if key == 'input_bindings' else {'path', 'sha256'}
        for value in ctx[key]:
            if (not isinstance(value, dict) or set(value) != expected
                    or not all(isinstance(x, str) for x in value.values())
                    or not _safe_path(value.get('path')) or not re.fullmatch('[0-9a-f]{64}', value.get('sha256', ''))):
                add('TRACE_CONTEXT_BINDING_SHAPE', key, '外层实测文件绑定必须明确且安全')
    registry_fields = {
        'relations': {'analysis_binding', 'requirement_ref', 'capability_ref', 'relation', 'basis',
                      'source_refs', 'contribution_scope', 'uncovered'},
        'dispositions': {'analysis_binding', 'decision', 'statement_refs', 'covered_condition_refs',
                         'observation_context_ref', 'applicable_context_refs', 'basis', 'claim_ceiling'},
    }
    if shared:
        registry_fields['relations'] |= {'target_profile_id', 'target_entry_ref'}
        registry_fields['dispositions'] = _SHARED_DISPOSITION_FIELDS
    for registry, fields in registry_fields.items():
        for key, value in ctx[registry].items():
            if not isinstance(value, dict) or set(value) != fields:
                add('TRACE_CONTEXT_REGISTRY_SHAPE', key, '关系/处置适配字段与冻结合同不符')
                continue
            binding = value['analysis_binding']
            if (not isinstance(binding, dict) or set(binding) != {'path', 'sha256'}
                    or not _safe_path(binding.get('path'))
                    or not isinstance(binding.get('sha256'), str)
                    or not re.fullmatch('[0-9a-f]{64}', binding['sha256'])):
                add('TRACE_CONTEXT_REGISTRY_BINDING', key, 'registry 必须绑定实际分析文件身份')
            lists = ('source_refs',) if registry == 'relations' else ('statement_refs', 'covered_condition_refs', 'applicable_context_refs')
            if any(not isinstance(value.get(field), list) for field in lists):
                add('TRACE_CONTEXT_REGISTRY_SHAPE', key, 'registry 引用集合必须为数组')
            if registry == 'dispositions' and value['decision'] not in {'retain', 'historical', 'superseded', 'coexist', 'disputed'}:
                add('TRACE_CONTEXT_DISPOSITION_DECISION', key, '不是 SP-044 的有效处置枚举')
    for legacy in ctx['legacy_assessments']:
        if (not isinstance(legacy, dict) or not isinstance(legacy.get('requirement_ids'), list)
                or not isinstance(legacy.get('capability_ref'), dict)):
            add('TRACE_CONTEXT_LEGACY_SHAPE', 'legacy', '旧 assessment 需原要求数组和明确能力引用')
    if findings:
        return findings, {}, []
    if phase_v3:
        for code, subject, message in _phase_shape_errors(ctx):
            add(code, subject, message)
        if findings:
            return findings, {}, []
    if shared:
        for code, subject, message in _shared_entry_errors(doc, ctx):
            add(code, subject, message)
    statements = {}
    for s in kym.get('statements', []):
        if s['id'] in statements:
            add('TRACE_DUPLICATE_STATEMENT', s['id'], 'KYM statement 身份重复')
        statements[s['id']] = s
    targets = {r for tp in kym.get('target_profiles', []) for r in tp.get('requirement_refs', [])}
    def rid(ref, namespace, subject):
        try:
            return _ref(ref, namespace)
        except (ValueError, KeyError):
            add('TRACE_REFERENCE_NAMESPACE', subject, '引用必须为 ' + namespace)
            return None
    def capid(ref, subject):
        if not isinstance(ref, dict):
            add('TRACE_CAPABILITY_REFERENCE', subject, '能力引用必须为对象')
            return None
        key = ref.get('id')
        if key not in caps or ref.get('namespace') != caps[key].get('namespace'):
            add('TRACE_CAPABILITY_REFERENCE', subject, '能力身份或命名空间不存在')
            return None
        return key
    actual_bindings = {_binding(i) for i in ctx['input_bindings']}
    binding_set = set()
    for item in doc['bindings']:
        identity = _binding(item)
        if identity in binding_set:
            add('TRACE_DUPLICATE_BINDING', item['path'], '输入绑定重复')
        binding_set.add(identity)
        if not _safe_path(item['path']):
            add('TRACE_UNSAFE_PATH', item['path'], '来源必须是安全未编码相对路径')
        if identity not in actual_bindings:
            add('TRACE_INPUT_BINDING_MISMATCH', item['path'], '输入绑定与外层实测摘要不符')
    for kind in (('kym', 'relations') if phase_v3 else ('kym', 'detail')):
        if sum(i['kind'] == kind for i in doc['bindings']) != 1:
            add('TRACE_REQUIRED_BINDING', kind, '必须恰有一个 ' + kind + ' 绑定')
    if phase_v3:
        for kind in ('detail', 'model'):
            if sum(i['kind'] == kind for i in doc['bindings']) > 1:
                add('TRACE_REQUIRED_BINDING', kind, '第三版原输入只允许零或一个 ' + kind + ' 绑定')
        for kind in ('kym', 'detail', 'relations', 'model'):
            if sorted(_binding(i) for i in ctx['input_bindings'] if i['kind'] == kind) != sorted(
                    _binding(i) for i in doc['bindings'] if i['kind'] == kind):
                add('TRACE_INPUT_BINDING_MISMATCH', kind, '第三版必须保留原 trace 的唯一真实输入绑定')
    if any(cap['namespace'] == 'tco_m' or cap['coverage_requirement_ids'] for cap in caps.values()) and not any(i['kind'] == 'model' for i in doc['bindings']):
        add('TRACE_TCO_MODEL_BINDING_MISSING', 'model', 'TCO M/要求必须伴随真实模型绑定')
    available_analysis = {(i['path'], i['sha256']) for i in doc['bindings'] if i['kind'] == 'relations'}
    resolved = {(i.get('path'), i.get('sha256')) for i in ctx['resolved_evidence']}
    def evidence(refs, subject):
        good = bool(refs)
        for e in refs:
            key = (e['path'], e['sha256'], e['locator'])
            evidence_bindings[key] = e
            if not _safe_path(e['path']):
                add('TRACE_UNSAFE_PATH', subject, '证据路径不安全')
                good = False
            if (e['path'], e['sha256']) not in resolved:
                add('TRACE_EVIDENCE_PENDING', subject, '证据未由外层读回或摘要不符', 'warning')
                good = False
        return good
    rows, rule_owner, target_relations = {}, {}, {}
    for row in doc['capability_rules']:
        key = capid(row['capability_ref'], 'capability_rules')
        if key is None:
            continue
        if key in rows:
            add('TRACE_DUPLICATE_CAPABILITY', key, '能力不得重复定义')
        rows[key] = row
        classified = []
        target_classified = set()
        for ref in row['local_rule_refs']:
            r = rid(ref, 'kym_statement', key)
            if r in rule_owner:
                add('TRACE_DUPLICATE_RULE', r, '同一规则只能有一个归属能力')
            rule_owner[r] = key
            classified.append(r)
            if (r not in statements or statements[r].get('statement_type') != 'rule'
                    or r not in caps[key].get('source_statement_ids', [])):
                add('TRACE_LOCAL_RULE_INVALID', r, '自身规则必须是真实且有本能力来源的 rule，不能是整体 requirement 或 proposal')
        links = []
        for relation_ref in row['target_relation_refs']:
            rel_id = rid(relation_ref, 'target_relation', key)
            relation = ctx['relations'].get(rel_id)
            if not relation:
                add('TRACE_RELATION_UNRESOLVED', rel_id, '目标关系未交付或引用不存在', 'warning')
                continue
            q = rid(relation.get('requirement_ref'), 'kym_statement', rel_id)
            rel_cap = capid(relation.get('capability_ref'), rel_id)
            binding = relation.get('analysis_binding', {})
            if (binding.get('path'), binding.get('sha256')) not in available_analysis:
                add('TRACE_ANALYSIS_BINDING', rel_id, '目标关系分析摘要未绑定')
            if rel_cap != key or q not in targets or relation.get('relation') not in {'direct', 'support'} or not relation.get('basis') or not relation.get('source_refs'):
                add('TRACE_RELATION_INVALID', rel_id, '目标关系的归属、来源或类型不正确')
            target_classified.add(q)
            links.append(dict(id=rel_id, requirement_ref=relation.get('requirement_ref'),
                              relation=relation.get('relation'), basis=relation.get('basis'),
                              contribution_scope=relation.get('contribution_scope'), uncovered=relation.get('uncovered')))
            if shared:
                links[-1].update(target_profile_id=relation['target_profile_id'], target_entry_ref=relation['target_entry_ref'])
        # TP 关联是边；回指已有本地 rule 不改变内容归属或制造重复类别。
        attached = set(caps[key].get('source_statement_ids', []))
        classified.extend(sorted((target_classified & attached) - set(classified)))
        for ref in row['unresolved_statement_refs']:
            r = rid(ref, 'kym_statement', key)
            if r not in statements:
                add('TRACE_STATEMENT_UNKNOWN', r, '未决陈述引用不存在')
            classified.append(r)
        if set(classified) != attached or len(classified) != len(set(classified)):
            add('TRACE_STATEMENT_CLASSIFICATION', key, '原挂靠陈述须完整且互斥地分为局部/目标/未决')
        target_relations[key] = links
    for key in set(caps) - set(rows):
        add('TRACE_CAPABILITY_MISSING', key, '全部实际能力都须盘点')
    inventories = {}
    for inv in doc['condition_inventory']:
        r = rid(inv['rule_ref'], 'kym_statement', 'condition_inventory')
        if r in inventories:
            add('TRACE_DUPLICATE_INVENTORY', r, '规则分解清单重复')
        inventories[r] = inv
        if r not in rule_owner:
            add('TRACE_RULE_UNKNOWN', r, '分解清单不属于局部规则')
        if not any(inv[f] for f in ('source_refs', 'inference', 'unknowns')):
            add('TRACE_PROVENANCE_MISSING', r, '分解须有来源/推断/具体未知')
    for r in set(rule_owner) - set(inventories):
        add('TRACE_INVENTORY_MISSING', r, '局部规则缺冻结条件清单')
    conditions = {}
    implementation_states, implementation_reasons = {}, {}
    own_conditions = {}
    for c in doc['conditions']:
        key = c['id']
        if key in conditions:
            add('TRACE_DUPLICATE_CONDITION', key, '条件身份重复')
        conditions[key] = c
        r = rid(c['rule_ref'], 'kym_statement', key)
        owner = capid(c['capability_ref'], key)
        own_conditions.setdefault(r, set()).add(key)
        if r not in rule_owner or rule_owner[r] != owner:
            add('TRACE_CONDITION_OWNER', key, '条件规则与能力归属不一致')
        if not any(c[f] for f in ('source_refs', 'inference', 'unknowns')):
            add('TRACE_PROVENANCE_MISSING', key, '条件须有来源/推断/具体未知')
        impl_good = evidence(c['implementation_evidence_refs'], key)
        implementation_states[key] = 'evidenced' if c['implementation_state'] == 'evidenced' and impl_good else 'unknown'
        implementation_reasons[key] = ('实现依据已由外层读回且摘要匹配；仅支持该依据实际范围'
            if implementation_states[key] == 'evidenced' else
            '独立缺实现依据的权威待核，保留作者声称' if c['implementation_state'] == 'confirmed_absent' else
            '作者声称有实现依据，但引用为空、未读回或摘要不匹配' if c['implementation_state'] == 'evidenced' else
            '实现依据未知，不能推断尚未实现')
        if c['implementation_state'] == 'evidenced' and not impl_good:
            add('TRACE_IMPLEMENTATION_PENDING', key, '实现依据未读回；仍须待核', 'warning')
        if c['implementation_state'] == 'confirmed_absent':
            add('TRACE_ABSENCE_AUTHORITY_PENDING', key, '独立缺实现依据需外层语义核验；纯模块不从缺证据推未实现', 'warning')
    children, direct = {}, {}
    for r, inv in inventories.items():
        expected = [rid(x, 'rule_condition', r) for x in inv['expected_condition_refs']]
        d = [rid(x, 'rule_condition', r) for x in inv['direct_condition_refs']]
        ch = [rid(x, 'kym_statement', r) for x in inv['required_child_rule_refs']]
        children[r], direct[r] = ch, set(d)
        if len(expected) != len(set(expected)) or len(d) != len(set(d)) or len(ch) != len(set(ch)):
            add('TRACE_DUPLICATE_OBLIGATION', r, '条件或子规则清单重复')
        if set(d) != own_conditions.get(r, set()):
            add('TRACE_DIRECT_CONDITION_MISMATCH', r, '父规则直接条件或定义缺失/多余')
        for c in set(d):
            if c not in conditions or conditions[c]['rule_ref']['id'] != r:
                add('TRACE_CONDITION_MISSING', c, '清单要求的直接条件缺失或归属错误')
        for child in ch:
            if child not in inventories:
                add('TRACE_CHILD_RULE_UNKNOWN', child, '必需子规则不存在')
            elif rule_owner.get(child) != rule_owner.get(r):
                deps = rows.get(rule_owner.get(r), {}).get('rule_dependencies', [])
                matches = [dep for dep in deps if dep['parent_rule_ref'] == inv['rule_ref'] and dep['child_rule_ref']['id'] == child]
                def valid_dependency(dep):
                    if not dep['basis'] or not dep['source_refs'] or not dep['relation_refs']:
                        return False
                    linked_caps = set()
                    for ref in dep['relation_refs']:
                        rel = ctx['relations'].get(ref['id'])
                        if ref['namespace'] != 'target_relation' or not rel:
                            return False
                        binding = rel.get('analysis_binding', {})
                        if ((binding.get('path'), binding.get('sha256')) not in available_analysis
                                or not rel.get('basis') or not rel.get('source_refs')):
                            return False
                        linked_caps.add(rel.get('capability_ref', {}).get('id'))
                    return rule_owner.get(child) in linked_caps
                if not matches or not any(valid_dependency(dep) for dep in matches):
                    add('TRACE_CROSS_M_DEPENDENCY', r, '跨 M 子规则缺明确源和贡献关系依据')
    expanded, visiting = {}, set()
    def expand(r):
        if r in visiting:
            add('TRACE_RULE_CYCLE', r, '父子规则循环')
            return set()
        if r in expanded:
            return expanded[r]
        visiting.add(r)
        result = set(direct.get(r, set()))
        for child in children.get(r, []):
            result.update(expand(child))
        visiting.remove(r)
        expanded[r] = result
        return result
    for r, inv in inventories.items():
        actual = expand(r)
        expected = {x['id'] for x in inv['expected_condition_refs']}
        if actual != expected:
            add('TRACE_CONDITION_INVENTORY_MISMATCH', r, '全部后代与直接条件并集不等于冻结预期条件')
    scenarios, observations = {}, {}
    intended_scenarios = {key: set() for key in conditions}
    for s in doc['scenarios']:
        key = s['id']
        if key in scenarios:
            add('TRACE_DUPLICATE_SCENARIO', key, '场景身份重复')
        scenarios[key] = s
        for ref in s['intended_condition_refs']:
            c = rid(ref, 'rule_condition', key)
            if c not in conditions:
                add('TRACE_CONDITION_UNKNOWN', key, '场景指向不存在条件：' + str(c))
            else:
                intended_scenarios[c].add(key)
    per_condition = {key: [] for key in conditions}
    current = ctx['observation_contexts'].get(ctx['current_context_ref'])
    if current is None:
        add('TRACE_CURRENT_CONTEXT_UNKNOWN', ctx['current_context_ref'], '当前观察上下文未核定',
            'warning' if shared and ctx['current_context_ref'] == 'not_reviewed' else 'error')
    evidence_context_keys = ('subject', 'version_or_run', 'inputs_scope', 'environment', 'authority', 'claim_ceiling')
    observation_details = {}
    for o in doc['observations']:
        key = o['id']
        if key in observations:
            add('TRACE_DUPLICATE_OBSERVATION', key, '观察身份重复')
        observations[key] = o
        sid = rid(o['scenario_ref'], 'reader_scenario', key)
        scenario = scenarios.get(sid)
        if not scenario:
            add('TRACE_SCENARIO_UNKNOWN', key, '观察场景不存在')
        ev_good = evidence(o['evidence_refs'], key)
        observed_context = ctx['observation_contexts'].get(o['context_ref'])
        observation_details[key] = dict(o, observation_context=observed_context,
            current_context_ref=ctx['current_context_ref'], current_context=current, mapping_details=[])
        if not observed_context:
            add('TRACE_OBSERVATION_CONTEXT_UNKNOWN', key, '观察上下文未提供', 'warning')
        seen_mappings = set()
        for mapping in o['mappings']:
            c = rid(mapping['condition_ref'], 'rule_condition', key)
            owner = capid(mapping['capability_ref'], key)
            identity = (c, owner)
            if identity in seen_mappings:
                add('TRACE_DUPLICATE_MAPPING', key, '同一观察到条件映射重复，贡献只计一次', 'warning')
                continue
            seen_mappings.add(identity)
            if c not in conditions:
                add('TRACE_CONDITION_UNKNOWN', key, '观察映射条件不存在')
                continue
            if owner != conditions[c]['capability_ref']['id']:
                add('TRACE_MAPPING_OWNER', key, '不能借用另一 M 的条件归属')
            if not scenario or mapping['condition_ref'] not in scenario['intended_condition_refs']:
                add('TRACE_SCENARIO_CONDITION_SCOPE', key, '观察条件不属于该场景预期范围')
            disp_id = rid(mapping['conclusion_disposition_ref'], 'conclusion_disposition', key)
            disposition = ctx['dispositions'].get(disp_id)
            applicable = False
            disposition_valid = False
            resolves_current_conflict = False
            applicability_reasons = []
            context_matches = (_native_comparison(observed_context, current) == 'matches' if shared else
                bool(observed_context and current and all(observed_context.get(k) and current.get(k)
                and observed_context[k] == current[k] for k in evidence_context_keys)))
            decision = disposition.get('decision') if disposition else None
            shared_authorization = None
            if shared:
                shared_authorization = _shared_mapping(o, mapping, conditions[c], ctx, available_analysis, add)
                disposition_valid = shared_authorization['valid']
                applicable = shared_authorization['applicable']
                applicability_reasons.extend(shared_authorization['reasons'])
                if not applicable:
                    add('TRACE_APPLICABILITY_PENDING', key, '具体共享观察条件边或当前范围未支持，保留原记录', 'warning')
            elif disp_id == 'not_reviewed' or not disposition:
                applicability_reasons.append('未提供已核验的结论处置，当前适用性待核')
                add('TRACE_DISPOSITION_PENDING', key, '证据已有、当前适用性待核', 'warning')
            else:
                binding = disposition.get('analysis_binding', {})
                binding_good = (binding.get('path'), binding.get('sha256')) in available_analysis
                condition_good = mapping['condition_ref'] in disposition.get('covered_condition_refs', [])
                statement_good = conditions[c]['rule_ref'] in disposition.get('statement_refs', [])
                observation_good = bool(observed_context and
                    disposition.get('observation_context_ref') == o['context_ref'])
                target_contexts = disposition.get('applicable_context_refs', [])
                target_contexts_good = all(ref in ctx['observation_contexts'] for ref in target_contexts)
                # 两个自然语言上限可以一宽一窄；不能用逐字相等代替语义审查。
                ceiling_good = bool(observed_context and disposition.get('claim_ceiling'))
                disposition_valid = bool(binding_good and condition_good and statement_good and observation_good
                    and target_contexts_good and disposition.get('basis') and ceiling_good)
                current_applicability = ctx['current_context_ref'] in target_contexts and context_matches
                applicable = bool(disposition_valid and current_applicability and decision in {'retain', 'coexist'})
                resolves_current_conflict = bool(disposition_valid and current_applicability
                    and decision in {'historical', 'superseded'})
                for ok, reason in ((binding_good, '处置分析文件未绑定实际摘要'),
                        (condition_good, '处置范围未覆盖本条件'), (statement_good, '处置未覆盖本规则'),
                        (observation_good, '处置未连接此实际观察上下文'),
                        (target_contexts_good, '处置适用上下文存在悬空引用'),
                        (ceiling_good, '处置或原观察声明上限缺失'),
                        (bool(disposition.get('basis')), '处置缺少依据'),
                        (ctx['current_context_ref'] in target_contexts, '处置未声明适用于当前上下文')):
                    if not ok:
                        applicability_reasons.append(reason)
                if decision not in {'retain', 'coexist'}:
                    applicability_reasons.append('原处置为 ' + str(decision) + '，不用于当前验证支持')
                if not binding_good:
                    add('TRACE_ANALYSIS_BINDING', key, '结论处置分析摘要未绑定')
                if not condition_good or not statement_good:
                    add('TRACE_DISPOSITION_SCOPE', key, '处置未覆盖此规则条件')
                if not applicable:
                    add('TRACE_APPLICABILITY_PENDING', key, '处置/上下文不支持当前条件，保留原记录', 'warning')
            if not observed_context:
                applicability_reasons.append('原观察上下文未提供')
            elif current and not shared:
                for axis in evidence_context_keys:
                    if observed_context[axis] != current[axis]:
                        applicability_reasons.append('观察与当前上下文的 ' + axis + ' 不同')
            if not ev_good:
                applicability_reasons.append('原始证据为空、未读回或摘要不匹配')
            if o['execution_kind'] == 'planned' or o['result'] == 'not_run':
                applicability_reasons.append('场景尚未执行，不产生验证支持')
            elif o['execution_kind'] == 'reported':
                applicability_reasons.append('仅为来源报告，不能作为本模块实际观察或独立验证')
            execution = o['execution_kind']
            if execution == 'planned' or o['result'] == 'not_run':
                state = 'not_run'
            elif not ev_good:
                state = 'evidence_pending'
            elif execution == 'reported':
                state = 'evidence_pending'
            elif not applicable:
                state = 'applicability_pending'
            elif o['result'] == 'pass':
                state = 'supported_within_scope'
            elif o['result'] == 'fail':
                state = 'failed_within_scope'
            else:
                state = 'evidence_pending'
            record = dict(observation_id=key, scenario_id=sid, execution_kind=execution,
                result=o['result'], actual_result=o['actual_result'], support_scope=mapping['support_scope'],
                context_ref=o['context_ref'], disposition_ref=mapping['conclusion_disposition_ref'],
                disposition_decision=decision, current_scope=context_matches, evidence_resolved=ev_good,
                disposition_valid=disposition_valid, resolves_current_conflict=resolves_current_conflict,
                observation_context=observed_context, current_context_ref=ctx['current_context_ref'],
                current_context=current, disposition=disposition,
                applicability_reasons=applicability_reasons,
                evidence_refs=o['evidence_refs'], state=state)
            if shared:
                record.update(conclusion_side=shared_authorization['side'],
                    current_scope_state=disposition['current_scope_state'] if disposition else 'unknown',
                    shared_current_good=shared_authorization.get('current_good', False))
            per_condition[c].append(record)
            observation_details[key]['mapping_details'].append(dict(record,
                condition_ref=mapping['condition_ref'], capability_ref=mapping['capability_ref']))
    if shared:
        for condition_id, records in per_condition.items():
            for record in records:
                if (record['conclusion_side'] == 'old' and record['disposition_valid'] and record['shared_current_good']
                        and record['disposition_decision'] in {'historical', 'superseded'}):
                    record['resolves_current_conflict'] = any(new['conclusion_side'] == 'new'
                        and new['disposition_valid'] and new['shared_current_good']
                        and new['disposition_ref'] == record['disposition_ref']
                        and new['execution_kind'] in {'executed', 'independent_judgment'}
                        and new['evidence_resolved'] and new['result'] in {'pass', 'fail'}
                        for new in records)
            # 场景与条件使用同一已核记录，不另行计算处置/状态。
            for record in records:
                for item in observation_details[record['observation_id']]['mapping_details']:
                    if item['condition_ref']['id'] == condition_id:
                        item['resolves_current_conflict'] = record['resolves_current_conflict']
    condition_rows = {}
    for key, c in sorted(conditions.items()):
        records = sorted(per_condition[key], key=lambda x: (x['observation_id'], x['scenario_id']))
        states = {r['state'] for r in records}
        current_results = {r['result'] for r in records if r['current_scope'] and r['evidence_resolved']
                           and r['execution_kind'] in {'executed', 'independent_judgment'}
                           and not r['resolves_current_conflict']}
        if {'supported_within_scope', 'failed_within_scope'} <= states or {'pass', 'fail'} <= current_results:
            state = 'conflicting'
        elif 'failed_within_scope' in states:
            state = 'failed_within_scope'
        elif 'supported_within_scope' in states:
            state = 'supported_within_scope'
        elif 'applicability_pending' in states:
            state = 'applicability_pending'
        elif 'evidence_pending' in states:
            state = 'evidence_pending'
        elif 'not_run' in states:
            state = 'not_run'
        else:
            state = 'not_mapped'
        condition_rows[key] = dict(id=key, text=c['text'], rule_ref=c['rule_ref'],
            capability_ref=c['capability_ref'], obligation=c['obligation'],
            implementation_state=implementation_states[key], implementation_reason=implementation_reasons[key],
            implementation_claim=c['implementation_state'],
            implementation_evidence_refs=c['implementation_evidence_refs'],
            source_refs=c['source_refs'], inference=c['inference'], unknowns=c['unknowns'],
            intended_scenario_refs=[dict(namespace='reader_scenario', id=sid) for sid in sorted(intended_scenarios[key])],
            verification_state=state, verification_label=_LABELS[state], observations=records,
            gaps=[] if state == 'supported_within_scope' else [_LABELS[state]], next_action=c['next_action'])
    def decomposition(r, seen=None):
        seen = set() if seen is None else seen
        if r in seen:
            return []
        seen.add(r)
        inv = inventories.get(r, {})
        entries = [dict(rule_ref=dict(namespace='kym_statement', id=r),
            source_refs=inv.get('source_refs', []), inference=inv.get('inference', []), unknowns=inv.get('unknowns', []),
            missing_required_conditions=not any(conditions.get(c, {}).get('obligation') == 'required' for c in expanded.get(r, set())),
            condition_unknowns=[dict(condition_ref=dict(namespace='rule_condition', id=c),
                source_refs=conditions[c]['source_refs'], inference=conditions[c]['inference'], unknowns=conditions[c]['unknowns'],
                next_action=conditions[c]['next_action']) for c in sorted(direct.get(r, set())) if c in conditions and
                (conditions[c]['inference'] or conditions[c]['unknowns'])],
            next_action='核对规则 ' + str(r) + ' 的原始来源，澄清所列推断和未知，再确认必需条件分解清单')]
        for child in children.get(r, []):
            entries.extend(decomposition(child, seen))
        return entries
    cap_rows = []
    for key, row in sorted(rows.items()):
        rules = []
        for ref in row['local_rule_refs']:
            r = ref['id']
            required = sorted(c for c in expanded.get(r, set()) if conditions.get(c, {}).get('obligation') == 'required')
            gaps = [c for c in required if condition_rows[c]['verification_state'] != 'supported_within_scope']
            if not required:
                gaps.append('required_conditions_pending')
            source_decomposition = decomposition(r)
            incomplete = [entry for entry in source_decomposition if entry['unknowns'] or entry['inference'] or
                          entry['missing_required_conditions'] or entry['condition_unknowns']]
            if incomplete:
                gaps.append('source_decomposition_pending')
            gaps.extend('source_decomposition_pending:' + entry['rule_ref']['id'] for entry in incomplete
                        if entry['rule_ref']['id'] != r)
            child_states = {condition_rows[c]['verification_state'] for c in required}
            aggregate = ('conflicting' if 'conflicting' in child_states else
                         'failed_within_scope' if 'failed_within_scope' in child_states else
                         'supported_within_scope' if required and not gaps else 'evidence_pending')
            rules.append(dict(id=r, text=statements.get(r, {}).get('text', '来源未提供'),
                source_refs=statements.get(r, {}).get('source_refs', []), children=children.get(r, []),
                inventory_source_refs=inventories.get(r, {}).get('source_refs', []),
                inference=inventories.get(r, {}).get('inference', []), unknowns=inventories.get(r, {}).get('unknowns', []),
                source_decomposition=source_decomposition,
                direct_conditions=sorted(direct.get(r, set())), conditions=[condition_rows[c] for c in sorted(expanded.get(r, set())) if c in condition_rows],
                implementation_summary=sorted({condition_rows[c]['implementation_state'] for c in expanded.get(r, set()) if c in conditions}),
                verification_summary=aggregate,
                gaps=gaps, remaining_actions=sorted({conditions[c]['next_action'] for c in gaps if c in conditions}
                    | {entry['next_action'] for entry in incomplete}
                    | {item['next_action'] for entry in incomplete for item in entry['condition_unknowns']})))
        unresolved_details = [dict(statement_ref=ref, text=statements.get(ref['id'], {}).get('text', '原文未提供'),
            source_refs=statements.get(ref['id'], {}).get('source_refs', []),
            reason='陈述归属尚未核定；现有关系或来源不足，不能猜为局部规则或目标贡献',
            next_action='核对陈述 ' + ref['id'] + ' 的原始来源及目标责任关系，再完成分类')
            for ref in row['unresolved_statement_refs']]
        cap_rows.append(dict(id=key, namespace=caps[key]['namespace'], local_rules=sorted(rules, key=lambda r:r['id']),
            target_relations=sorted(target_relations.get(key, []), key=lambda r:r['id']),
            unresolved=row['unresolved_statement_refs'], unresolved_details=unresolved_details,
            gaps=[r['id'] for r in rules if r['gaps']] + ['unresolved_statement:' + ref['id'] for ref in row['unresolved_statement_refs']]))
    scenario_rows = []
    for sid, s in sorted(scenarios.items()):
        scenario_rows.append(dict(s, condition_links=[dict(condition_ref=ref,
            capability_ref=conditions.get(ref['id'], {}).get('capability_ref'))
                for ref in sorted({x['id']: x for x in s['intended_condition_refs']}.values(), key=lambda x:x['id'])],
            execution_summary='not_run' if not any(o['scenario_ref']['id'] == sid for o in observations.values()) else 'observations_provided',
            observations=[observation_details[key] for key, o in sorted(observations.items()) if o['scenario_ref']['id'] == sid]))
    unmapped = []
    for old in ctx['legacy_assessments']:
        capability = old.get('capability_ref', {})
        owner = capid(capability, old.get('id', 'legacy'))
        known = set(caps.get(owner, {}).get('coverage_requirement_ids', []))
        for req in old.get('requirement_ids', []):
            if req not in known:
                add('UNKNOWN_REQUIREMENT', old.get('id'), '旧 assessment requirement 必须是本 M 的真实 TCO requirement')
        if not old.get('requirement_ids'):
            unmapped.append(dict(old, message='历史证据主题尚未绑定规则；保留原证据，不猜映射'))
    summary = dict(capability_count=len(rows), rule_count=len(rule_owner), condition_count=len(conditions),
                   scenario_count=len(scenarios), observation_count=len(observations),
                   condition_gaps=[key for key, row in condition_rows.items() if row['verification_state'] != 'supported_within_scope'])
    projection = dict(candidate_only=True, capabilities=cap_rows, scenarios=scenario_rows,
                      unmapped_legacy=unmapped, summary=summary)
    if shared:
        projection.update(context_protocol=ctx['context_protocol'], analysis_set_id=ctx['analysis_set_id'],
                          product_id=ctx['product_id'], entry_registry=ctx['entry_registry'])
    if phase_v3:
        projection.update(_phase_audit_fields(ctx, executed=True))
    findings.sort(key=lambda f: (f['code'], f['subject_id'], f['message']))
    return findings, projection, [evidence_bindings[key] for key in sorted(evidence_bindings)]


def audit_trace(trace: TraceSnapshot, *, context: ContextSnapshot) -> AuditSnapshot:
    doc, ctx = _snapshots(trace, context)
    findings, projection, evidence = _analyze(doc, ctx)
    result = dict(trace_sha256=trace.sha256, context_sha256=context.sha256,
                  findings=findings, evidence_bindings=evidence, schema_sha256=trace.schema_sha256)
    if ctx.get('context_protocol') == _PHASE_PROTOCOL:
        result.update(_phase_audit_fields(ctx, executed=bool(projection)))
    raw = _canonical(result)
    return AuditSnapshot(trace.sha256, context.sha256, raw)


def project_trace(trace: TraceSnapshot, *, context: ContextSnapshot, audit: AuditSnapshot) -> ProjectionSnapshot:
    doc, ctx = _snapshots(trace, context)
    if (not isinstance(audit, AuditSnapshot) or not isinstance(audit.raw, bytes)
            or not isinstance(audit.trace_sha256, str) or not isinstance(audit.context_sha256, str)
            or audit.trace_sha256 != trace.sha256 or audit.context_sha256 != context.sha256):
        raise ValueError('TRACE_AUDIT_BINDING_MISMATCH：审计不是当前 trace/context')
    findings, projection, evidence = _analyze(doc, ctx)
    expected = audit_trace(trace, context=context).raw
    if audit.raw != expected:
        raise ValueError('TRACE_AUDIT_BINDING_MISMATCH：审计原字节不符')
    if any(f['severity'] == 'error' for f in findings):
        raise ValueError('TRACE_PROJECTION_BLOCKED：审计含错误，禁止成功投影')
    projection.update(trace_sha256=trace.sha256, context_sha256=context.sha256, audit_sha256=_sha(audit.raw))
    return ProjectionSnapshot(trace.sha256, context.sha256, _sha(audit.raw), _canonical(projection))


def _anchor(namespace, key):
    return 'trace-' + _sha(_canonical([namespace, key]))[:24]


def _render_projection(projection, *, markdown, source_links, view='full', capability_ref=None):
    if not isinstance(projection, ProjectionSnapshot):
        raise ValueError('TRACE_PROJECTION_INVALID：要求不可变投影快照')
    doc = _parse(projection.raw)
    expected_keys = {'candidate_only', 'trace_sha256', 'context_sha256', 'audit_sha256',
                     'capabilities', 'scenarios', 'unmapped_legacy', 'summary'}
    protocol = doc.get('context_protocol') if isinstance(doc, dict) else None
    shared = protocol in (_SHARED_PROTOCOL, _PHASE_PROTOCOL)
    phase_v3 = protocol == _PHASE_PROTOCOL
    if shared:
        expected_keys |= {'context_protocol', 'analysis_set_id', 'product_id', 'entry_registry'}
    if phase_v3:
        expected_keys |= {'phase', 'check_scope'}
    if (not isinstance(doc, dict) or set(doc) != expected_keys or doc.get('candidate_only') is not True
            or doc.get('trace_sha256') != projection.trace_sha256
            or doc.get('context_sha256') != projection.context_sha256
            or doc.get('audit_sha256') != projection.audit_sha256):
        raise ValueError('TRACE_PROJECTION_MISMATCH：投影身份不符')
    if phase_v3 and (doc['phase'] != 'reader-input' or doc['check_scope'] != {
            'rule_condition_observation_audit': 'performed', 'legacy_assessment_audit': 'performed'}):
        raise ValueError('TRACE_PHASE_READER_REQUIRED：阅读及两个视图只接受已执行 legacy 审计的 reader-input 投影')
    if (not isinstance(doc['summary'], dict) or any(not isinstance(doc[k], list)
            for k in ('capabilities', 'scenarios', 'unmapped_legacy'))
            or any(not isinstance(x, str) or not re.fullmatch('[0-9a-f]{64}', x)
                   for x in (projection.trace_sha256, projection.context_sha256, projection.audit_sha256))):
        raise ValueError('TRACE_PROJECTION_INVALID：投影结构或摘要格式不符')
    if doc['summary'].get('errors'):
        raise ValueError('TRACE_AUDIT_ERRORS：有错误诊断，禁止成功阅读')
    anchors = {}
    if shared:
        for entry in doc['entry_registry']:
            identity = (entry['entry_ref']['namespace'], entry['entry_ref']['id'])
            if identity in anchors or entry['anchor'] in anchors.values() or entry['anchor'] != _public_anchor(*identity):
                raise ValueError('TRACE_SHARED_ENTRY_CONFLICT：投影公共入口身份不符')
            anchors[identity] = entry['anchor']
    def anchor(namespace, key):
        if not shared:
            return _anchor(namespace, key)
        namespace = 'rule' if namespace == 'kym_statement' else namespace
        if (namespace, key) not in anchors:
            raise ValueError('TRACE_SHARED_ENTRY_MISSING：阅读引用缺公共入口')
        return anchors[namespace, key]
    def safe_link(url, target=False):
        if not isinstance(url, str) or not url or any(ord(c) < 32 or c in '<>"\'`' for c in url):
            return False
        parsed = urlsplit(url)
        if parsed.scheme or parsed.netloc or parsed.query:
            return False
        if parsed.fragment and not target:
            return False
        return (bool(parsed.fragment) if not parsed.path else _safe_path(unquote(parsed.path)))
    def safe_entry(key, url):
        if isinstance(key, str):
            return safe_link(url)
        if not shared and isinstance(key, tuple) and len(key) == 3 and key[:2] == ('target', 'kym_statement') and isinstance(key[2], str) and key[2]:
            return safe_link(url, target=True)
        if shared and isinstance(key, tuple) and len(key) == 4 and key[0] == 'target' and key[2] == 'kym_statement' and all(isinstance(i, str) and i for i in key):
            return safe_link(url, target=True)
        return False
    if not isinstance(source_links, dict) or any(not safe_entry(key, url) for key, url in source_links.items()):
        raise ValueError('TRACE_SOURCE_LINK_UNSAFE：只接外层已验证的相对来源页')
    esc = lambda value: html.escape(str(value), quote=True)
    md = lambda value: esc(value).replace('|', '&#124;').replace('[', '&#91;').replace(']', '&#93;').replace('\n', '<br>')
    out = []
    def section(title, namespace, key):
        identity = anchor(namespace, key)
        out.append(('<a id="' + identity + '"></a>\n### ' + md(title) + '\n') if markdown
                   else '<section id="' + identity + '"><h3>' + esc(title) + '</h3>')
    def end():
        if not markdown:
            out.append('</section>')
    def text(value):
        out.append(md(value) + '\n' if markdown else '<p>' + esc(value) + '</p>')
    def link(label, ns, key):
        target = '#' + anchor(ns, key)
        out.append('[' + md(label) + '](' + target + ')\n' if markdown else '<p><a href="' + target + '">' + esc(label) + '</a></p>')
    def sources(refs):
        for ref in refs:
            path = ref['path']
            url = source_links.get(path)
            label = path + ' · ' + ref['locator']
            if url:
                out.append('[' + md(label) + '](' + url.replace(' ', '%20').replace('(', '%28').replace(')', '%29') + ')\n' if markdown else '<p><a href="' + esc(url) + '">' + esc(label) + '</a></p>')
            else:
                text('来源未接入：' + label)
    def readable(value):
        if isinstance(value, dict):
            return '；'.join(str(k) + '：' + readable(v) for k, v in sorted(value.items()))
        if isinstance(value, list):
            return '、'.join(readable(v) for v in value)
        return str(value)
    def provenance(refs, inference, unknowns):
        for value in refs:
            text('来源定位：' + readable(value))
        for value in inference:
            text('推断及依据：' + value)
        for value in unknowns:
            text('具体未知：' + value)
    implementation_labels = {'unknown': '未知或待核', 'evidenced': '已定位到实现依据（不代表运行通过）',
        'confirmed_absent': '来源声称未实现（独立依据待核）'}
    execution_labels = {'planned': '计划，尚未执行', 'reported': '来源报告，非本模块实际观察',
        'executed': '来源记录的实际执行', 'independent_judgment': '来源记录的独立判断'}
    result_labels = {'pass': '原记录通过，仅限原观察范围', 'fail': '原记录失败',
        'inconclusive': '原记录不能确定', 'not_run': '尚未运行'}
    decision_labels = {'retain': '保留具名范围结论', 'historical': '仅保留历史记录',
        'superseded': 'superseded（旧侧接替关系；新侧仍按原结果逐条件判断）', 'coexist': '按各自范围并存', 'disputed': '存在未决争议'}
    def gap_label(gap):
        if gap.startswith('source_decomposition_pending:'):
            return '子规则 ' + gap.split(':', 1)[1] + ' 的来源条件尚未核清'
        if gap == 'source_decomposition_pending':
            return '本规则或必需后代的来源条件分解尚未核清'
        if gap == 'required_conditions_pending':
            return '尚无具名必需条件，不能确认分解完整'
        return '必需条件 ' + gap + ' 尚未得到充分支持，详见条件状态及证据'
    def details(title):
        out.append('#### ' + md(title) + '\n' if markdown else '<details><summary>' + esc(title) + '</summary>')
    def details_end():
        if not markdown:
            out.append('</details>')
    context_labels = (('subject', '主体'), ('version_or_run', '版本或运行身份'),
        ('inputs_scope', '输入范围'), ('environment', '环境'), ('authority', '权威来源'),
        ('observed_at', '观察时间'), ('claim_ceiling', '声明上限'))
    if shared:
        context_labels = (('subject', '主体'), ('version', '版本'), ('run_id', '运行身份'),
            ('input_ids', '原生输入集合'), ('scope_ids', '原生范围集合'), ('environment', '环境'),
            ('authority', '权威来源'), ('observed_at', '观察时间'), ('claim_ceiling', '声明上限'),
            ('run_comparability', '运行闭包可比声明及依据'))
    def context_facts(label, facts):
        text(label)
        if not facts:
            text('上下文未提供，适用性待核')
            return
        if markdown:
            out.append('| 事实轴 | 原始事实 |\n| --- | --- |')
            out.extend('| ' + md(title) + ' | ' + md(readable(facts[field]) if shared else facts[field]) + ' |' for field, title in context_labels)
        else:
            out.append('<table><thead><tr><th>事实轴</th><th>原始事实</th></tr></thead><tbody>')
            out.extend('<tr><th>' + esc(title) + '</th><td>' + esc(readable(facts[field]) if shared else facts[field]) + '</td></tr>' for field, title in context_labels)
            out.append('</tbody></table>')
    def disposition_facts(record):
        disposition = record.get('disposition')
        text('映射支持范围：' + record['support_scope'])
        text('本观察在该条件下的状态：' + _LABELS[record['state']])
        if disposition:
            text('原处置：' + decision_labels[disposition['decision']] + '；有效连接：' + ('已核' if record['disposition_valid'] else '未通过'))
            text('处置依据：' + disposition['basis'])
            text('处置声明上限：' + disposition['claim_ceiling'])
            text('处置覆盖规则：' + readable(disposition['statement_refs']))
            text('处置覆盖条件：' + readable(disposition['covered_condition_refs']))
            text('处置原观察上下文：' + disposition['observation_context_ref'])
            text('处置适用上下文：' + readable(disposition['applicable_context_refs']))
            text('处置分析来源：' + readable(disposition['analysis_binding']))
            if shared:
                text('结论侧：' + {'new': '新侧观察，仍按原结果逐条件判断', 'old': '旧侧观察，历史始终保留',
                    'unknown': '旧新侧未确定，不作为当前支持'}[record['conclusion_side']])
                text('生产方当前范围：' + disposition['current_scope_state'] + '（只表示范围可比性，不代表通过）')
                text('旧侧来源：' + readable(disposition['old_statement_refs']))
                text('新侧来源：' + readable(disposition['new_statement_refs']))
                context_facts('旧侧原生事实', disposition['old_context'])
                context_facts('新侧原生事实', disposition['new_context'])
                if disposition['decision'] == 'superseded':
                    text('接替仅处置旧侧；新侧失败仍是失败，不由接替状态变成通过')
        else:
            text('结论处置尚未核验，不猜当前适用')
        for reason in record.get('applicability_reasons', []):
            text('适用性说明：' + reason)
    def observation_facts(record, canonical=False):
        identifier = record.get('observation_id', record.get('id', ''))
        if shared and canonical:
            out.append('<a id="' + anchor('reader_observation', identifier) + '"></a>')
        elif shared:
            link('查看同一观察正文 ' + identifier, 'reader_observation', identifier)
        details('观察 ' + identifier + ' 的结果与适用事实')
        text('原执行种类：' + execution_labels[record['execution_kind']] + '；原结果：' + result_labels[record['result']])
        text('实际结果：' + record['actual_result'])
        context_facts('原观察上下文：' + record['context_ref'], record.get('observation_context'))
        context_facts('当前阅读上下文：' + record['current_context_ref'], record.get('current_context'))
        if 'state' in record:
            disposition_facts(record)
        else:
            for mapping in record['mapping_details']:
                details('条件 ' + mapping['condition_ref']['id'] + ' 的映射与处置')
                link('返回条件 ' + mapping['condition_ref']['id'], 'rule_condition', mapping['condition_ref']['id'])
                disposition_facts(mapping)
                details_end()
        sources(record['evidence_refs'])
        details_end()
    if view == 'full':
        text('候选规则阅读；仅指定证据范围，不代表 Coverage、Met 或独立验收。')
    selected_caps = doc['capabilities'] if view == 'full' else []
    if view == 'capability':
        selected_caps = [cap for cap in doc['capabilities'] if capability_ref == {'namespace': cap['namespace'], 'id': cap['id']}]
        if len(selected_caps) != 1:
            raise ValueError('TRACE_CAPABILITY_VIEW_UNKNOWN：必须选唯一实际能力')
    all_rules = {rule['id']: rule for capability in doc['capabilities'] for rule in capability['local_rules']}
    rule_parents = {}
    for parent in all_rules.values():
        for child in parent['children']:
            rule_parents.setdefault(child, set()).add(parent['id'])
    def rule_outline(capability):
        local = {rule['id']: rule for rule in capability['local_rules']}
        pending, depths, ordered = set(local), {}, []
        while pending:
            ready = sorted(key for key in pending if not (rule_parents.get(key, set()) & pending))
            if not ready:
                raise ValueError('TRACE_RENDER_HIERARCHY_CYCLE：本地规则层级存在环')
            for key in ready:
                parents = sorted(rule_parents.get(key, set()))
                depth = max((depths[parent] + 1 for parent in parents if parent in depths), default=0)
                depths[key] = depth
                ordered.append((local[key], depth, parents))
            pending.difference_update(ready)
        return ordered
    def hierarchy_links(rule, parents, local_ids):
        relations = [('父规则 ' + parent, parent) for parent in parents]
        relations += [(('必需子规则 ' if child in local_ids else '跨能力必需子规则 ') + child, child)
                      for child in rule['children']]
        return [('[' + md(label) + '](#' + anchor('kym_statement', key) + ')') if markdown else
                ('<a href="#' + anchor('kym_statement', key) + '">' + esc(label) + '</a>')
                for label, key in relations]
    for cap in selected_caps:
        outline = rule_outline(cap)
        local_ids = {rule['id'] for rule in cap['local_rules']}
        if view == 'full':
            section('能力 ' + cap['id'], cap['namespace'], cap['id'])
        if view == 'capability' and shared:
            if not cap['local_rules']:
                text('本能力尚无已归类的本地规则；规则库存待核，不推导已实现或验证通过。')
            for legacy in doc['unmapped_legacy']:
                if legacy.get('capability_ref') == capability_ref:
                    text('历史记录 ' + str(legacy.get('id', '')) + '按原报告主题归档。'
                         '请核对报告实际检查的行为，再判断它能证明哪条现行规则。')
            if cap['local_rules']:
                headers = ['本能力业务规则', '实现依据', '验证与范围', '剩余工作']
                if markdown:
                    out.append('| ' + ' | '.join(headers) + ' |\n| --- | --- | --- | --- |')
                else:
                    out.append('<div class="table-scroll"><table><thead><tr>' + ''.join('<th>' + esc(h) + '</th>' for h in headers) + '</tr></thead><tbody>')
                for rule, depth, parents in outline:
                    label = ('↳ ' * depth) + rule['text']
                    hierarchy = hierarchy_links(rule, parents, local_ids)
                    target = '#' + anchor('kym_statement', rule['id'])
                    cells = ['、'.join(implementation_labels[value] for value in rule['implementation_summary']),
                             _LABELS[rule['verification_summary']], '；'.join(rule['remaining_actions']) or '未列额外动作；仍按证据范围判断']
                    if markdown:
                        out.append('| [' + md(label) + '](' + target + ')' + ('<br>' + '；'.join(hierarchy) if hierarchy else '') + ' | ' + ' | '.join(md(c) for c in cells) + ' |')
                    else:
                        out.append('<tr><td><a href="' + target + '">' + esc(label) + '</a>' + ('<div class="muted">' + '；'.join(hierarchy) + '</div>' if hierarchy else '') + '</td>' + ''.join('<td>' + esc(c) + '</td>' for c in cells) + '</tr>')
                if not markdown:
                    out.append('</tbody></table></div>')
        for relation in cap['target_relations']:
            requirement = relation['requirement_ref']
            label = '关联目标：' + requirement['id'] + ' · ' + relation['relation'] + ' · ' + str(relation['contribution_scope'])
            target_key = (('target', relation['target_profile_id'], 'kym_statement', requirement['id']) if shared
                          else ('target', 'kym_statement', requirement['id']))
            target = source_links.get(target_key)
            if shared and (not target or urlsplit(target).fragment != anchor(
                    relation['target_entry_ref']['namespace'], relation['target_entry_ref']['id'])):
                raise ValueError('TRACE_SHARED_TARGET_LINK：目标缺失或片段不属于该 TP 的公共要求入口')
            if target:
                out.append('[' + md(label) + '](' + target.replace(' ', '%20').replace('(', '%28').replace(')', '%29') + ')\n'
                           if markdown else '<p><a href="' + esc(target) + '">' + esc(label) + '</a></p>')
            else:
                text(label + '；目标链接待公共接入')
        for unresolved in cap['unresolved_details']:
            details('未决归属陈述 ' + unresolved['statement_ref']['id'])
            text(unresolved['text'])
            provenance(unresolved['source_refs'], [], [])
            text('待核原因：' + unresolved['reason'])
            text('最小下一步：' + unresolved['next_action'])
            details_end()
        for rule, depth, parents in outline:
            section(rule['text'], 'kym_statement', rule['id'])
            if parents or rule['children']:
                text('规则层级：本能力内第 ' + str(depth + 1) + ' 层；父子关系不增加条件或贡献分母')
                for parent in parents:
                    link('父规则 ' + parent, 'kym_statement', parent)
                for child in rule['children']:
                    link(('必需子规则 ' if child in local_ids else '跨能力必需子规则 ') + child, 'kym_statement', child)
            if view == 'capability' and shared:
                link('返回本能力 ' + cap['id'], cap['namespace'], cap['id'])
            text('实现依据：' + '、'.join(implementation_labels[value] for value in rule['implementation_summary']))
            text('验证摘要：' + _LABELS[rule['verification_summary']])
            for gap in rule['gaps']:
                text('具名缺口：' + gap_label(gap))
            details('规则来源与必需后代的分解完整性')
            if rule['gaps']:
                text('缺口技术标识：' + '、'.join(rule['gaps']))
            provenance(rule['source_refs'], [], [])
            for entry in rule['source_decomposition']:
                text('分解规则：' + entry['rule_ref']['id'])
                provenance(entry['source_refs'], entry['inference'], entry['unknowns'])
                if entry['missing_required_conditions']:
                    text('具体未知：尚无具名必需条件，不能确认来源分解完整')
                for item in entry['condition_unknowns']:
                    text('条件来源待核：' + item['condition_ref']['id'])
                    provenance(item['source_refs'], item['inference'], item['unknowns'])
                    text('最小下一步：' + item['next_action'])
            for action in rule['remaining_actions']:
                text('最小下一步：' + action)
            details_end()
            for c in rule['conditions']:
                # 父规则汇总引用同一条件正文，不重复实体锚点。
                if c['rule_ref']['id'] != rule['id']:
                    link(c['text'], 'rule_condition', c['id'])
                    continue
                section(c['text'], 'rule_condition', c['id'])
                text('验证：' + c['verification_label'] + '；实现：' + implementation_labels[c['implementation_state']])
                text('作者实现声称：' + implementation_labels[c['implementation_claim']] + '；可消费依据：' + c['implementation_reason'])
                provenance(c['source_refs'], c['inference'], c['unknowns'])
                text('剩余动作：' + c['next_action'])
                sources(c['implementation_evidence_refs'])
                for scenario_ref in c['intended_scenario_refs']:
                    link('查看场景 ' + scenario_ref['id'], 'reader_scenario', scenario_ref['id'])
                for record in c['observations']:
                    observation_facts(record)
                end()
            end()
        if view == 'full':
            end()
    for scenario in doc['scenarios'] if view in {'full', 'scenarios'} else []:
        section('场景 ' + scenario['id'], 'reader_scenario', scenario['id'])
        for field in ('preconditions', 'inputs', 'action_or_entry', 'expected_result', 'expected_side_effects'):
            text(field + '：' + ('；'.join(scenario[field]) if isinstance(scenario[field], list) else scenario[field]))
        for item in scenario['condition_links']:
            link('返回条件 ' + item['condition_ref']['id'], 'rule_condition', item['condition_ref']['id'])
        if not scenario['observations']:
            text('未执行：仅保留场景计划与条件意图，没有实际观察、结果或证据')
        for observation in scenario['observations']:
            observation_facts(observation, canonical=True)
        end()
    for legacy in doc['unmapped_legacy'] if view == 'full' else []:
        text('历史记录 ' + str(legacy.get('id', '')) + '按原报告主题归档。'
                         '请核对报告实际检查的行为，再判断它能证明哪条现行规则。')
    return '\n'.join(out)


def render_trace(projection: ProjectionSnapshot, *, markdown: bool, source_links: dict) -> str:
    return _render_projection(projection, markdown=markdown, source_links=source_links)


def render_capability_trace(projection: ProjectionSnapshot, capability_ref: dict, *, markdown: bool, source_links: dict) -> str:
    return _render_projection(projection, markdown=markdown, source_links=source_links,
                              view='capability', capability_ref=capability_ref)


def render_scenarios_trace(projection: ProjectionSnapshot, *, markdown: bool, source_links: dict) -> str:
    return _render_projection(projection, markdown=markdown, source_links=source_links, view='scenarios')
