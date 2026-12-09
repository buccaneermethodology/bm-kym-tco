#!/usr/bin/env python3
"""只读、离线、可搬移的 KYM/TCO 候选阅读伴随工具。"""
from __future__ import annotations
import argparse
import base64
import hashlib
import html
import json
import mimetypes
from pathlib import Path, PurePosixPath
import re
import sys
import types
from urllib.parse import quote, unquote, urlsplit

VERSION = 'reader-v1.1.0'
SKILL = Path(__file__).resolve().parents[1]
GAPS = {'implementation': '实现缺口', 'verification': '验证缺口', 'version_applicability': '版本适用性缺口', 'evidence_binding': '证据绑定缺口', 'business_question': '业务待确认', 'not_evaluated': '未评估', 'none': '未报告主要缺口（不是批准）'}


_FULL = types.ModuleType('_reader_full')
_FULL.__file__ = str(SKILL / 'scripts/reader_full.py')
exec(compile(Path(_FULL.__file__).read_bytes(), _FULL.__file__, 'exec'), _FULL.__dict__)

def digest(data):
    return hashlib.sha256(data).hexdigest()


def esc(value):
    return html.escape(str(value), quote=True)


def anchor(value):
    return 'a-' + digest(str(value).encode('utf-8'))[:20]


def read_json(path, payload=None):
    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise ValueError('JSON 包含重复字段：' + key)
            result[key] = value
        return result
    return json.loads((payload if payload is not None else path.read_bytes()).decode('utf-8'), object_pairs_hook=pairs)


def schema_errors(value, schema, path='$'):
    """校验冻结 schema 使用的关键字；拒绝静默忽略未来新增的关键字。"""
    supported = {'$schema', 'type', 'additionalProperties', 'properties', 'required', 'items', 'minLength', 'minItems', 'pattern', 'const', 'enum'}
    if set(schema) - supported:
        raise ValueError('reader schema 使用未支持关键字：' + ', '.join(sorted(set(schema) - supported)))
    types = {'object': dict, 'array': list, 'string': str}
    typ = schema.get('type')
    if typ and not isinstance(value, types[typ]):
        return [path + ' 类型应为 ' + typ]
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
        for index, item in enumerate(value):
            errors.extend(schema_errors(item, schema.get('items', {}), path + '/' + str(index)))
    if isinstance(value, dict):
        properties = schema.get('properties', {})
        errors.extend(path + '/' + k + ' 缺失' for k in schema.get('required', []) if k not in value)
        for key, item in value.items():
            if key in properties:
                errors.extend(schema_errors(item, properties[key], path + '/' + key))
            elif schema.get('additionalProperties') is False:
                errors.append(path + '/' + key + ' 未允许的字段')
            elif isinstance(schema.get('additionalProperties'), dict):
                errors.extend(schema_errors(item, schema['additionalProperties'], path + '/' + key))
    return errors


def local_path(workspace, value, must_exist=True):
    if not isinstance(value, str) or not value or value != unquote(value):
        raise ValueError('链接必须是未编码的工作区相对路径')
    parsed = urlsplit(value)
    if (parsed.scheme or parsed.netloc or parsed.query or parsed.fragment or PurePosixPath(value).is_absolute()
            or '\\' in value or any(p in ('..', '.') for p in value.split('/'))
            or any(ord(ch) < 32 for ch in value) or ':' in value):
        raise ValueError('不安全的相对路径：' + value)
    target = (workspace / value).resolve()
    try:
        target.relative_to(workspace)
    except ValueError:
        raise ValueError('路径越出工作区：' + value)
    if must_exist and not target.is_file():
        raise ValueError('来源文件不存在：' + value)
    return target


def tree_nodes(tree):
    result = {}
    def walk(node):
        if not isinstance(node, dict) or not isinstance(node.get('id'), str):
            raise ValueError('KYM 树节点缺少 id')
        if node['id'] in result:
            raise ValueError('KYM 树节点 id 重复：' + node['id'])
        result[node['id']] = node
        for child in node.get('children', []):
            walk(child)
    walk(tree)
    return result


def load_inputs(args):
    workspace = args.workspace.resolve()
    paths = {'detail': local_path(workspace, args.detail)}
    payloads = {'detail': paths['detail'].read_bytes()}
    data = {'detail': read_json(paths['detail'], payloads['detail']), '_input_bytes': payloads}
    detail = data['detail']
    errors = schema_errors(detail, read_json(SKILL / 'references/reader-detail.schema.json'))
    if errors:
        raise ValueError('detail schema 校验失败：' + '; '.join(errors))
    if args.coverage and not args.model:
        raise ValueError('Coverage 必须伴随 --model')
    for key, value in {'kym': args.kym, 'model': args.model, 'coverage': args.coverage}.items():
        binding = detail['bindings'].get(key)
        if not value:
            if binding:
                raise ValueError('存在未提供的输入绑定：' + key)
            continue
        path = local_path(workspace, value)
        if not binding or local_path(workspace, binding['path']) != path:
            raise ValueError('输入绑定路径不匹配：' + key)
        payloads[key] = path.read_bytes()
        if digest(payloads[key]) != binding['sha256']:
            raise ValueError('输入版本摘要漂移：' + key)
        paths[key], data[key] = path, read_json(path, payloads[key])
    if data['kym'].get('schema') != 'kym_tco.kym_model.v1':
        raise ValueError('仅支持 KYM v1 候选输入')
    if 'model' in data:
        model = data['model']
        if model.get('schema') not in {'kym_tco.tco_model.v2', 'kym_tco.tco_model.v3', 'kym_tco.tco_model.v4'}:
            raise ValueError('仅支持 TCO v2/v3/v4 候选输入')
        if model.get('product_id') != data['kym'].get('product_id') or model.get('source_kym_revision') != data['kym'].get('revision'):
            raise ValueError('TCO 与 KYM 的产品或版本不一致')
    if 'coverage' in data:
        coverage = data['coverage']
        if coverage.get('schema') not in {'kym_tco.tco_coverage_model.v2', 'kym_tco.tco_coverage_model.v3'}:
            raise ValueError('仅支持 Coverage v2/v3 候选输入')
        if coverage.get('product_id') != data['model'].get('product_id'):
            raise ValueError('Coverage 产品不一致')
        if coverage.get('source_tco_model_digest') != 'sha256:' + digest(json.dumps(data['model'], ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode('utf-8')):
            raise ValueError('Coverage 的模型摘要漂移')
    return workspace, paths, data


def load_ecq(workspace, paths, data, assessment):
    if 'model' not in data:
        raise ValueError('KYM-only 不接受 --ecq；E/C/Q 仅用于 TCO 能力阅读')
    assessment_path = local_path(workspace, assessment)
    engine_path = local_path(SKILL, 'scripts/ecq.py', must_exist=False)
    if not engine_path.is_file():
        raise ValueError('本 Skill 未携带 ECQ 引擎；请使用同包 build-tco-coverage 的 reader，不从全局 Skill 补载')
    module = types.ModuleType('_reader_ecq')
    module.__file__ = str(engine_path)
    try:
        exec(compile(engine_path.read_bytes(), str(engine_path), 'exec'), module.__dict__)
    except ImportError as exc:
        raise ValueError('可选 ECQ 路径缺少已声明依赖：' + exc.name) from exc
    projection = module.evaluate(workspace, assessment)
    if not isinstance(projection, dict) or projection.get('schema') != 'ecq.projection.v1' or projection.get('lifecycle') != 'candidate_not_approved':
        raise ValueError('ECQ 返回的投影 schema 或候选边界不匹配')
    if projection.get('product_id') != data['model']['product_id']:
        raise ValueError('ECQ 与 reader 产品不一致')
    consumed = {}
    for binding in projection['bindings']:
        base, value = binding.get('base'), binding.get('path')
        if base not in {'workspace', 'skill'}:
            raise ValueError('ECQ binding 必须显式声明 workspace 或 skill namespace')
        target = local_path(workspace if base == 'workspace' else SKILL, value)
        payload = target.read_bytes()
        if digest(payload) != binding.get('sha256'):
            raise ValueError('ECQ 消费来源摘要漂移：' + base + '/' + value)
        identity = (base, value)
        if identity in consumed and consumed[identity] != payload:
            raise ValueError('ECQ 重复来源绑定冲突：' + value)
        consumed[identity] = payload
    mandatory = [('skill', 'scripts/ecq.py'), ('skill', 'references/ecq-assessment.schema.json'), ('workspace', assessment)]
    if any(identity not in consumed for identity in mandatory):
        raise ValueError('ECQ 未绑定当前引擎、schema 或 assessment 原字节')
    if consumed[('workspace', assessment)] != assessment_path.read_bytes():
        raise ValueError('ECQ assessment 在计算后漂移')
    for context in projection.get('source_contexts', []):
        binding = context['assessment']
        if binding.get('base') != 'workspace' or ('workspace', binding.get('path')) not in consumed or digest(consumed[('workspace', binding['path'])]) != binding.get('sha256'):
            raise ValueError('ECQ 快照来源上下文没有绑定正确 assessment 原字节')
    sources = {source['id']: source for source in projection['sources']}
    for kind, field in [('model', 'current_model_source_id'), ('coverage', 'current_coverage_source_id')]:
        source_id = projection['scope'].get(field)
        source = sources.get(source_id, {})
        if kind not in data:
            disconnected = (kind == 'coverage' and source.get('kind') == 'coverage'
                            and source.get('availability') == 'not_connected' and source.get('binding') is None)
            if source_id is not None and not disconnected:
                raise ValueError('ECQ 绑定了 reader 未提供的当前 ' + kind)
            continue
        binding = source.get('binding') or {}
        identity = ('workspace', binding.get('path'))
        if source.get('kind') != kind or identity not in consumed or consumed[identity] != data['_input_bytes'][kind]:
            raise ValueError('ECQ 当前 ' + kind + ' 与 reader 实际输入原字节不一致')
    data['_ecq'] = projection
    data['_ecq_bytes'] = consumed
    data['_ecq_assessment'] = assessment


def has_rule_statements(node):
    return bool(node.get('statement_refs')) or any(has_rule_statements(child) for child in node.get('children', []))


def empty_rule_branches(kym):
    empty = []
    def collect(node):
        if not has_rule_statements(node):
            empty.append(node)
            return
        for child in node.get('children', []):
            collect(child)
    for node in tree_nodes(kym['tree']).values():
        if node['id'] == 'business_rules' or node.get('title', '').lower() == 'business rules':
            collect(node)
    return empty


def audit(workspace, paths, data):
    detail, kym = data['detail'], data['kym']
    tree = tree_nodes(kym['tree'])
    statements = {s['id']: s for s in kym.get('statements', [])}
    findings = []
    def finding(code, message, subject='', severity='error'):
        findings.append({'code': code, 'severity': severity, 'subject_id': subject, 'message': message})
    model = data.get('model')
    if model:
        all_nodes = model.get('nodes', [])
        nodes = {n['id']: n for n in all_nodes}
        if len(nodes) != len(all_nodes):
            raise ValueError('TCO 节点 id 重复')
        capabilities = {k: n for k, n in nodes.items() if n.get('node_kind') == 'm1'}
        def visit(key, stack):
            if key in stack:
                raise ValueError('TCO 分组图存在循环：' + key)
            for child in nodes[key].get('children', []):
                if child not in nodes:
                    finding('UNKNOWN_CHILD', '存在未知子节点：' + child, key)
                else:
                    visit(child, stack | {key})
        for key in nodes:
            visit(key, set())
    else:
        nodes, rule_ids = tree, set()
        def collect(node):
            if not has_rule_statements(node):
                return
            if node['id'] in detail['capabilities']:
                rule_ids.add(node['id'])
                return
            if not node.get('children'):
                rule_ids.add(node['id'])
            for child in node.get('children', []):
                collect(child)
        for node in tree.values():
            if node['id'] == 'business_rules' or node.get('title', '').lower() == 'business rules':
                collect(node)
        capabilities = {k: tree[k] for k in rule_ids}
    for key in detail['capabilities']:
        if key not in capabilities:
            finding('UNKNOWN_CAPABILITY', '详细能力必须是实际 M/Business Rules 节点；Mc 只分组', key)
    for key in capabilities:
        if key not in detail['capabilities']:
            finding('MISSING_DETAIL', '缺少详细阅读内容，保持未评估', key)
    rule_sources = {}
    def rule_support(node, fixed_root=False):
        refs = {ref for ref in node.get('statement_refs', []) if ref in statements}
        own = bool(refs)
        for child in node.get('children', []):
            refs.update(rule_support(child))
        if refs and (not fixed_root or own):
            rule_sources[node['id']] = refs
        return refs
    for branch in tree.values():
        if branch['id'] == 'business_rules' or branch.get('title', '').lower() == 'business rules':
            rule_support(branch, fixed_root=True)
    for projection in detail['projections']:
        source = projection['kym_node_id']
        if source not in tree:
            finding('UNKNOWN_KYM_MAPPING', '映射指向不存在的 KYM 节点', source)
        elif source not in rule_sources:
            finding('INVALID_KYM_RULE_SOURCE', '映射必须指向有来源陈述支撑的 Business Rules 语义分支，不能使用根节点/角色/空分支', source)
        for key in projection['tco_node_ids']:
            if not model or key not in capabilities:
                finding('UNKNOWN_M_MAPPING', '映射必须指向实际 M 而非 Mc', key)
    if model:
        mapped = {k for p in detail['projections'] for k in p['tco_node_ids']}
        for key in capabilities.keys() - mapped:
            finding('MISSING_PROJECTION', 'M 缺少 KYM 规则追溯映射', key)
    if model:
        profile_ids = set()
        target_ids = {p['id'] for p in kym.get('target_profiles', [])}
        for profile in model.get('target_profiles', []):
            if profile['id'] in profile_ids:
                finding('DUPLICATE_PROFILE', '目标 id 重复', profile['id'])
            profile_ids.add(profile['id'])
            if profile.get('source_target_id') not in target_ids:
                finding('UNKNOWN_TARGET_SOURCE', 'TP 未追溯至实际 KYM Profile', profile['id'])
            for requirement in profile.get('requirements', []):
                for key in requirement.get('node_ids', []):
                    if key not in nodes:
                        finding('UNKNOWN_PROFILE_NODE', 'TP 指向不存在的节点：' + key, profile['id'])
    evidence_paths, records = {}, {}
    for record in data.get('coverage', {}).get('records', []):
        key = record.get('tco_node_id')
        if key not in capabilities or key in records:
            finding('INVALID_COVERAGE_RECORD', 'Coverage 节点必须是唯一实际 M', str(key))
        records[key] = record
    for key, cap in detail['capabilities'].items():
        if key not in capabilities:
            continue
        steps = [s['id'] for s in cap['process']]
        if len(set(steps)) != len(steps):
            finding('DUPLICATE_STEP', '流程步骤 id 重复', key)
        for step in cap['process']:
            for edge in step['transitions']:
                if edge['to'] not in steps:
                    finding('UNKNOWN_TRANSITION', '条件转移目标不存在：' + edge['to'], key)
        node = capabilities[key]
        known = {r['id'] for r in node.get('coverage_requirements', [])}
        mandatory = set(node.get('mandatory_coverage_requirement_ids', [])) | {r['id'] for r in node.get('coverage_requirements', []) if r.get('mandatory')}
        mapped, row_ids = set(), set()
        for row in cap['assessment']:
            if row['id'] in row_ids:
                finding('DUPLICATE_BEHAVIOR', '行为 id 重复', key)
            row_ids.add(row['id'])
            mapped.update(row['requirement_ids'])
            if not row['requirement_ids'] and row['gap_kind'] not in {'not_evaluated', 'business_question'}:
                finding('UNMAPPED_BEHAVIOR', '无 requirement 映射只能保持未评估或业务待确认', key)
            for req in row['requirement_ids']:
                if not model or req not in known:
                    finding('UNKNOWN_REQUIREMENT', '行为映射不是本 M 的真实 coverage requirement：' + req, key)
            if row['gap_kind'] == 'none':
                record = records.get(key, {})
                requirement_records = {r.get('requirement_id'): r for r in record.get('requirement_coverage', [])}
                missing = set(record.get('missing_coverage_requirement_ids', []))
                unsupported = (not row['evidence_refs'] or not record or data.get('coverage', {}).get('coverage_mode') == 'not_evaluated'
                               or any(req not in requirement_records or requirement_records[req].get('coverage_state') == 'not_evaluated' or req in missing for req in row['requirement_ids']))
                if unsupported:
                    finding('UNSUPPORTED_NO_GAP', '缺少本行为的 Coverage/证据绑定，不能显示为已证明', key)
            for ref in row['evidence_refs']:
                try:
                    base, separator, fragment = ref.partition('#')
                    if separator and not re.fullmatch(r'L[1-9][0-9]{0,8}', fragment):
                        raise ValueError('证据锚点必须是 #L 加正整数行号：' + ref)
                    target = local_path(workspace, base, must_exist=False)
                    if target.is_file():
                        if separator:
                            text = source_text(target.read_bytes(), base)
                            if text is None or int(fragment[1:]) > len(text.splitlines()):
                                raise ValueError('证据行未找到或无法按 UTF-8 读取：' + ref)
                        evidence_paths[ref] = target
                    elif separator:
                        raise ValueError('带行号的证据文件不存在：' + ref)
                    else:
                        finding('UNRESOLVED_EVIDENCE', '证据未解析为本地文件，仅保留文本：' + ref, key, 'warning')
                except ValueError as exc:
                    finding('UNSAFE_LINK', str(exc), key)
        if key in records:
            record = records[key]
            record_req_ids = {r.get('requirement_id') for r in record.get('requirement_coverage', [])}
            for req in record_req_ids - known:
                finding('UNKNOWN_COVERAGE_REQUIREMENT', 'Coverage 含本 M 不存在的 requirement：' + str(req), key)
        if not cap['assessment']:
            finding('EMPTY_ASSESSMENT', '未提供逐行为判断，保持未评估', key)
        if not cap['inputs'] or not cap['outputs']:
            finding('INCOMPLETE_IPO', '输入或输出未明确', key)
        missing_mandatory = mandatory - mapped
        full_detail = detail.get('reading_profile') == _FULL.PROFILE
        coverage_evaluated = 'coverage' in data and data['coverage'].get('coverage_mode') != 'not_evaluated'
        if missing_mandatory and (full_detail or coverage_evaluated):
            finding('UNMAPPED_MANDATORY', 'mandatory requirement 未映射：' + ', '.join(sorted(missing_mandatory)), key)
    if detail['intake']['status'] != 'answered':
        finding('INTAKE_PENDING', '目的和范围含假设或待确认，阅读结果不等于人类回答', severity='warning')
    result = findings, nodes, capabilities, evidence_paths, records, tree, statements
    _FULL.audit(data, result, data.get('_require_full', False))
    return result


def items(values):
    return '<ul>' + ''.join('<li>' + esc(v) + '</li>' for v in values) + '</ul>' if values else '<p class="muted">未提供，待确认</p>'


def scope_sections(node):
    """仅投影来源版本的 Scope；旧字符串不是 v4 requirement 分母。"""
    scope = node.get('scope', {})
    if isinstance(scope, list):
        return [('旧版 Scope 原始条目（保留原义，不转换为 coverage requirement）', scope),
                ('旧版 mandatory_scope_items（原始必需范围）', node.get('mandatory_scope_items', [])),
                ('旧版 excluded_outputs（原始排除输出）', node.get('excluded_outputs', []))]
    boundary = scope.get('boundary', {})
    return [('包含', boundary.get('included', [])), ('不包含', boundary.get('excluded', []))]


def diagram_html(diagram):
    out = '<figure class="diagram ' + diagram['kind'] + '"><figcaption>' + esc(diagram['title']) + '</figcaption>'
    for line in diagram['content'].splitlines():
        if line.strip():
            chunks = line.split('->') if diagram['kind'] == 'modeling' else [line]
            out += '<div class="diagram-row">' + '<span class="diagram-arrow" aria-label="连接">→</span>'.join('<div class="diagram-box">' + esc(c.strip()) + '</div>' for c in chunks) + '</div>'
    return out + '</figure>'


def reader_structure(data, nodes, caps, panorama=None):
    kym, model = data['kym'], data.get('model')
    projection = data.get('_analysis_projection')
    profiles = (kym if projection is not None else (model or kym)).get('target_profiles', [])
    def members(profile):
        if projection is not None:
            namespace = 'tco_m' if model else 'kym_node'
            return sorted({row['capability_ref']['id'] for row in projection['relations']
                if row['target_profile_id'] == profile['id'] and row['capability_ref']['namespace'] == namespace} & caps.keys())
        if model:
            seen, pending = set(), [k for r in profile.get('requirements', []) for k in r.get('node_ids', [])]
            while pending:
                key = pending.pop()
                if key not in seen and key in nodes:
                    seen.add(key)
                    pending.extend(nodes[key].get('children', []))
            return sorted(seen & caps.keys())
        refs = set(profile.get('requirement_refs', []))
        def matches(node):
            return bool(refs & set(node.get('statement_refs', []))) or any(matches(c) for c in node.get('children', []))
        return sorted(k for k, n in caps.items() if matches(n))
    membership = {p['id']: members(p) for p in profiles}
    def group_for(key):
        if not model:
            group = panorama['groups'].get(key) if panorama is not None else None
            return group[1] if group else '尚未归入能力组'
        groups = [n['title'] + ' (' + n['id'] + ')' for n in nodes.values() if n.get('node_kind') == 'mc' and key in n.get('children', [])]
        return ' / '.join(groups) if groups else '未分组 M'
    return profiles, membership, group_for


def _analysis_anchor(data, namespace, identity):
    projection = data.get('_analysis_projection')
    if projection is None:
        return None
    rows = [r['anchor'] for r in projection['entry_registry'] if r['entry_ref'] == {'namespace': namespace, 'id': identity}]
    if len(rows) != 1:
        raise ValueError('ANALYSIS_ENTRY_ANCHOR_REQUIRED: ' + namespace + '/' + identity)
    return rows[0]


def panorama_requirement_anchor(data, tp, rid):
    identity = 'tp-requirement/' + tp + '/' + rid
    return _analysis_anchor(data, 'reader_explanation', identity) or anchor(identity)


def _analysis_alias(data, namespace, identity):
    value = _analysis_anchor(data, namespace, identity)
    return ('<span id="' + esc(value) + '" data-analysis-entry="' + esc(namespace + '/' + identity) + '"></span>') if value else ''


def _rule_reading(data, links, *, markdown=False, capability=None):
    state = data.get('_rule_reading')
    if state is None:
        return ''
    engine, projection = state
    source_links = {key: value for key, value in links.items() if isinstance(key, str)}
    for row in data['_analysis_projection']['relations']:
        tp, requirement = row['target_profile_id'], row['requirement_ref']['id']
        source_links[('target', tp, 'kym_statement', requirement)] = '#' + _analysis_anchor(
            data, 'reader_explanation', 'tp-requirement/' + tp + '/' + requirement)
    if capability is None:
        return engine.render_scenarios_trace(projection, markdown=markdown, source_links=source_links)
    return engine.render_capability_trace(projection, capability, markdown=markdown, source_links=source_links)


def _statement_reading(data, statement):
    text = statement.get('text', '未知来源声明')
    if '_analysis_projection' not in data and (data.get('model') or 'detail' not in data):
        return statement.get('id', '') + ' · ' + text + ' · ' + statement.get('support_status', '未提供')
    return ' · '.join(value for value in (statement_label(statement), statement.get('id', ''), text) if value)


def statement_label(statement):
    labels = []
    if statement.get('temporal_status') == 'past' or statement.get('support_status') == 'superseded':
        labels.append('历史记录，不作当前结论')
    if statement.get('support_status') in {'disputed', 'unresolved'}:
        labels.append('仍有争议／未解决')
    elif statement.get('support_status') == 'inferred':
        labels.append('根据资料推断，仍需确认')
    elif statement.get('support_status') == 'unsupported':
        labels.append('目前没有来源支持')
    if statement.get('temporal_status') == 'future':
        labels.append('交付时应做到的要求' if statement.get('statement_type') in {'rule', 'requirement'}
                      else '来源描述的是计划或预期')
    return ' · '.join(labels)


def statement_sources(statement, links, markdown=False):
    for location in statement.get('source_refs', []):
        source = links.get(('kym_source', location['source_id']))
        if source:
            href, title = source
            first, last = location['start_line'], location['end_line']
            label = f'{title}（第 {first} 行）' if first == last else f'{title}（第 {first}–{last} 行）'
            url = f'{href}#L{first}'
            yield '[' + md_text(label) + '](' + url + ')' if markdown else '<a href="' + esc(url) + '">' + esc(label) + '</a>'


def statement_anchor(data, sid):
    return _analysis_anchor(data, 'kym_statement', sid) or anchor('kym-statement/' + sid)


def _analysis_reading(data, caps, *, markdown=False, include_requirements=True):
    projection = data.get('_analysis_projection')
    if projection is None:
        return ''
    statements = {r['id']: r for r in data['kym'].get('statements', [])}
    profiles = {r['id']: r for r in data['kym'].get('target_profiles', [])}
    relations = {r['id']: r for r in projection['relations']}
    out = ['<section class="analysis-reading">']
    if include_requirements:
        out.append('<h2>目标完整要求、直接责任与支撑</h2><p>关联说明责任、支撑和未覆盖部分；不表示要求已履行、观察通过或业务批准。</p>')
    for target in projection['targets'] if include_requirements else ():
        tp = profiles[target['target_profile_id']]
        out.append('<h3>' + esc(tp['label']) + '</h3>')
        for requirement in target['requirements']:
            rid = requirement['requirement_ref']['id']
            key = 'tp-requirement/' + tp['id'] + '/' + rid
            out.append('<article data-target-profile="' + esc(tp['id']) + '" id="' + esc(_analysis_anchor(data, 'reader_explanation', key)) + '"><h4>' + esc(statements[rid]['text']) + '</h4><p>来源：<a href="#' + esc(_analysis_anchor(data, 'kym_statement', rid)) + '">' + esc(rid) + '</a></p><ul>')
            for relation_id in requirement['direct_relation_ids'] + requirement['support_relation_ids']:
                relation = relations[relation_id]
                cap = relation['capability_ref']
                label = '直接责任' if relation['relation'] == 'direct' else '必要前置支撑' if relation['dependency_kind'] == 'precondition' else '支撑'
                scope = '、'.join(relation['contribution_scope']) or '未明确范围'
                out.append('<li>' + label + '：<a class="analysis-capability-link" href="#' + esc(_analysis_anchor(data, cap['namespace'], cap['id'])) + '">' + esc(caps.get(cap['id'], {}).get('title', cap['id'])) + '</a>；' + esc(relation['behavior']) + '；贡献范围：' + esc(scope) + '；依据：' + esc(relation['rationale']) + '</li>')
                if relation['uncovered']:
                    out.append('<li>该关联未覆盖：' + esc('、'.join(relation['uncovered'])) + '</li>')
            for gap in projection['gaps']:
                if gap['id'] in requirement['gap_ids']:
                    out.append('<li>未覆盖〔' + esc(gap['id']) + '〕（目标 ' + esc(gap['target_profile_id']) + '；要求 ' + esc(gap['requirement_ref']['id']) + '）：' + esc(gap['reason']) + '<br>补齐动作：' + esc(gap['next_action']) + '</li>')
            out.append('</ul></article>')
    dispositions = {r['disposition_id']: r for r in projection['disposition_registry']}
    labels = {'retain':'保留', 'historical':'历史', 'superseded':'旧结论已接替', 'coexist':'范围并存', 'disputed':'仍有争议'}
    states = {'matches':'结构适用，仍须核观察与权威', 'not_listed':'未声明适用于当前', 'unknown':'适用性未知', 'mismatch':'适用条件矛盾'}
    out.append('<h2>结论复核与历史</h2>')
    if not projection['conclusion_reviews']:
        out.append('<p>未登记结论复核；不能据此推导任何当前观察通过。</p>')
    for review in projection['conclusion_reviews']:
        old = '、'.join(r['id'] for r in review['old_statement_refs']) or '无旧观察'
        new = '、'.join(r['id'] for r in review['new_statement_refs'])
        state = states[dispositions[review['disposition_id']]['current_scope_state']]
        out.append('<details><summary>' + esc(review['disposition_id'] + ' · ' + labels[review['decision']]) + '</summary><p>' + esc(old + ' → ' + new + '；' + state) + '</p></details>')
    for entry in data.get('_analysis_registry', {}).get('entries', []):
        ref = entry['ref']; namespace, key = ref['namespace'], ref['id']
        if namespace in {'kym_node','kym_statement','tco_m','rule','rule_condition','reader_scenario','reader_observation'} or (namespace == 'reader_explanation' and key.startswith('tp-requirement/')):
            continue
        out.append('<details id="' + esc(_analysis_anchor(data, namespace, key)) + '"><summary>受影响阅读入口：' + esc(namespace + '/' + key) + '</summary>')
        for source in entry['source_statement_refs']:
            statement = statements[source['id']]
            out.append('<p><a href="#' + esc(_analysis_anchor(data, 'kym_statement', source['id'])) + '">' + esc(_statement_reading(data, statement)) + '</a></p>')
        for impact in projection['impact_dispositions']:
            if impact['entry_ref'] == ref:
                out.append('<p>入口处置：' + esc(labels[impact['decision']]) + '；复核：' + esc(impact['disposition_id']) + '</p>')
        out.append('</details>')
    out.append('</section>')
    return '\n'.join(out) + ('\n' if markdown else '')


def source_tree_html(data, caps, statements, business_content='', links=None):
    """原 KYM 的唯一递归投影；导航作为阅读内容插入，不改变父子边。"""
    model = data.get('model')
    emitted_statements = set()
    links = links or {}
    def walk(node, parent=''):
        key = node['id']
        linked = ([key] if key in caps else []) if not model else sorted({m for row in data['detail']['projections'] if row['kym_node_id'] == key for m in row['tco_node_ids'] if m in caps})
        out = ['<details class="kym-node" data-kym-node-id="' + esc(key) + '" data-parent-id="' + esc(parent) + '" id="' + anchor('kym/' + key) + '" open><summary>' + esc(node.get('title', key)) + ' · ' + esc(key) + '</summary>']
        if data.get('_analysis_projection') is not None and (model or key not in caps):
            out.append(_analysis_alias(data, 'kym_node', key))
        out.append('<dl>' + ''.join('<dt>' + esc(field) + '</dt><dd>' + esc(_FULL.text(value)) + '</dd>' for field, value in node.items() if field not in {'id', 'title', 'children', 'statement_refs'}) + '</dl>')
        for ref in node.get('statement_refs', []):
            statement = statements.get(ref, {})
            if ref not in emitted_statements and (data.get('_analysis_projection') is not None or not model):
                out.append(_analysis_alias(data, 'kym_statement', ref) or
                           '<span id="' + esc(statement_anchor(data, ref)) + '"></span>')
                emitted_statements.add(ref)
            evidence = list(statement_sources(statement, links))
            out.append('<p data-statement-ref="' + esc(ref) + '">' + esc(_statement_reading(data, statement)) +
                       (' · ' + '；'.join(evidence) if evidence else '') + '</p>')
        for m in linked:
            out.append('<p><a class="capability-link" data-m="' + esc(m) + '" href="#' + anchor('shared/' + m) + '">阅读共享能力：' + esc(caps[m].get('title', m)) + '</a></p>')
        if node.get('kind') == 'branch' and not (node.get('children') or node.get('statement_refs')):
            out.append('<p class="muted">空分支，待确认；保持原树，不虚构条目。</p>')
        if key == 'business_rules' or node.get('title', '').lower() == 'business rules':
            out.append(business_content)
        out.extend(walk(child, key) for child in node.get('children', []))
        out.append('</details>')
        return ''.join(out)
    return walk(data['kym']['tree'])


def verify_reader_page(page, data, caps, markdown=False):
    """输出守恒 gate 独立比较原树、父边、声明、唯一 M 与页内链接。"""
    from html.parser import HTMLParser
    from collections import Counter
    class Projection(HTMLParser):
        def __init__(self):
            super().__init__(); self.nodes=[]; self.refs=[]; self.ms=[]; self.ids=[]; self.hrefs=[]; self.stack=[]
            self.requirements=[]; self.relationships=[]
        def handle_starttag(self, tag, attrs):
            a=dict(attrs)
            if tag == 'details':
                self.stack.append(a.get('data-kym-node-id'))
            if 'data-kym-node-id' in a:
                self.nodes.append((a['data-kym-node-id'], a.get('data-parent-id','')))
                actual_parent = next((key for key in reversed(self.stack[:-1]) if key), '')
                if a.get('data-parent-id','') != actual_parent:
                    raise ValueError('READER_TREE_INVALID：输出实际嵌套父节点不符。')
            if 'data-statement-ref' in a:
                self.refs.append((next((key for key in reversed(self.stack) if key), ''), a['data-statement-ref']))
            if a.get('class') == 'capability': self.ms.append(a.get('data-m'))
            if a.get('class') == 'capability-link' and (a.get('data-m') not in caps or a.get('href') != '#' + anchor('shared/' + a['data-m'])):
                raise ValueError('READER_SHARED_INVALID：导航未指向对应共享 M。')
            if 'data-requirement' in a and a.get('class') == 'panorama-requirement':
                self.requirements.append((a['data-target-profile'], a['data-requirement']))
            if 'data-panorama-edge' in a:
                self.relationships.append(a['data-panorama-edge'])
            if 'id' in a: self.ids.append(a['id'])
            if a.get('href','').startswith('#'): self.hrefs.append(a['href'][1:])
        def handle_endtag(self, tag):
            if tag == 'details': self.stack.pop()
    expected_nodes=[]; expected_refs=[]
    def walk(n, parent=''):
        expected_nodes.append((n['id'],parent)); expected_refs.extend((n['id'],r) for r in n.get('statement_refs',[]))
        for c in n.get('children',[]): walk(c,n['id'])
    walk(data['kym']['tree'])
    parsed=Projection(); parsed.feed(page)
    if markdown: parsed.hrefs.extend(re.findall(r'(?<!\\)\]\(#([^\n)]*)\)', page))
    if Counter(expected_nodes)!=Counter(parsed.nodes) or Counter(expected_refs)!=Counter(parsed.refs):
        raise ValueError('READER_TREE_INVALID：原树节点、父子关系或 statement_refs 未守恒。')
    if Counter(parsed.ms)!=Counter(caps.keys()) or len(parsed.ids)!=len(set(parsed.ids)) or any(ref not in parsed.ids for ref in parsed.hrefs):
        raise ValueError('READER_SHARED_INVALID：共享 M 重复/缺失、锚点重复或链接失效。')
    panorama = data.get('_panorama')
    if panorama is not None:
        expected_requirements = [(tp['id'], rid) for tp in data['kym'].get('target_profiles', []) for rid in tp['requirement_refs']]
        expected_edges = [row['id'] for rows in panorama['relations'].values() for row in rows]
        if Counter(expected_requirements) != Counter(parsed.requirements) or Counter(expected_edges) != Counter(parsed.relationships):
            raise ValueError('READER_PANORAMA_INVALID：目标要求或责任边在输出中缺失或重复。')
    return {'kym_node_count':len(parsed.nodes), 'kym_parent_edge_count':max(0,len(parsed.nodes)-1), 'statement_ref_count':len(parsed.refs), 'unique_capability_count':len(parsed.ms), 'internal_link_count':len(parsed.hrefs), 'output_conservation_checked':True}


def md_text(value):
    text = html.escape(str(value), quote=True)
    text = text.replace('\\', '\\\\')
    for char in '`*_[]()|#':
        text = text.replace(char, '\\' + char)
    return text.replace('\r', '').replace('\n', '<br>')


def mermaid_label(value):
    text = html.escape(str(value), quote=True).replace('[', '&#91;').replace(']', '&#93;')
    return ' '.join(text.split())


def capability_identity(data, nodes, records, key):
    payload = {'node': nodes[key], 'detail': data['detail']['capabilities'].get(key), 'coverage': records.get(key)}
    return digest(json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode('utf-8'))


def capability_gaps(detail, findings, key):
    gaps = [f['message'] for f in findings if f['subject_id'] == key and f['severity'] == 'error']
    gaps += [('尚未做覆盖评估' if r['gap_kind'] == 'not_evaluated' else GAPS[r['gap_kind']]) for r in detail['capabilities'].get(key, {}).get('assessment', []) if r['gap_kind'] != 'none']
    return '；'.join(dict.fromkeys(gaps)) or '未报告主要缺口（仍须核对证据适用性）'


def coverage_note(data, records, key):
    if 'model' not in data:
        return '本页只解释 KYM 业务规则，不评定 TCO 能力的覆盖状态。'
    coverage = data.get('coverage')
    if '_ecq' in data:
        if coverage is None:
            return '原 Coverage 文件未提供；E/C/Q 使用另行绑定的资料，不补写原 Coverage。'
        if coverage.get('coverage_mode') == 'not_evaluated':
            return '原 Coverage 文件标记为 not_evaluated（未评估）；这只说明原文件，E/C/Q 的独立已知资料仍保留。'
        if key not in records:
            return '原 Coverage 文件没有本 M 的记录；E/C/Q 另按其绑定资料呈现，不替原文件补造记录。'
        return ''
    if coverage is None:
        return '本次未提供 Coverage 文件，尚不能判断本 M 已实现、运行或验证到哪一步。'
    if coverage.get('coverage_mode') == 'not_evaluated':
        return '本次 Coverage 文件明确标记为 not_evaluated（未评估）；尚不能判断本 M 已实现、运行或验证到哪一步。'
    if key not in records:
        return '已提供 Coverage 文件，但缺少本 M 的评估记录；本 M 的当前进展未知，不能据此认定未实现或已覆盖。'
    return ''


def assessment_context(data, records, key, rows):
    """只提取同一 M 内逐字相同、出现多次的说明，不跨 M 合并。"""
    shared = {}
    for field in ('evidence_summary', 'applicability'):
        values = [row[field] for row in rows]
        label = '共用证据说明' if field == 'evidence_summary' else '共用适用边界'
        shared[field] = {value: label + str(index + 1) for index, value in enumerate(dict.fromkeys(value for value in values if values.count(value) > 1))}
    evaluated = 'coverage' in data and data['coverage'].get('coverage_mode') != 'not_evaluated'
    states = {r.get('requirement_id'): r.get('coverage_state', 'not_evaluated') for r in records.get(key, {}).get('requirement_coverage', [])}
    return shared, evaluated, states


def assessment_mapping(row, evaluated, states):
    if not row['requirement_ids']:
        return '缺少要求对应，不能视为已覆盖。' if evaluated else ''
    if not evaluated:
        return '要求对应（尚未评估）：' + '；'.join(req + ('（候选原值：' + str(states[req]) + '）' if req in states else '') for req in row['requirement_ids'])
    return '候选逐要求状态：' + '；'.join(req + ': ' + str(states.get(req, '缺少本要求的评估记录')) for req in row['requirement_ids'])


def rule_mapping(tree, projection):
    source = projection['kym_node_id']
    title = tree.get(source, {}).get('title', '来源业务规则待确认')
    relation = {'direct': '直接对应', 'split': '拆分对应', 'merge': '合并对应'}[projection['relation']]
    return '对应 KYM 业务规则：' + title + '（' + relation + '）'


def source_text(payload, name):
    if payload.startswith((b'%PDF-', b'%!PS', b'PK\x03\x04', b'GIF87a', b'GIF89a', b'\x89PNG', b'\xff\xd8\xff', b'RIFF', b'\x7fELF')):
        return None
    mime = mimetypes.guess_type(name)[0]
    if mime and not (mime.startswith('text/') or mime in {'application/json', 'application/xml', 'application/javascript', 'image/svg+xml'} or mime.endswith('+json') or mime.endswith('+xml')):
        return None
    try:
        text = payload.decode('utf-8-sig')
    except UnicodeDecodeError:
        return None
    if any(ord(ch) < 32 and ch not in '\r\n\t' for ch in text):
        return None
    return text


def kym_source_snapshots(data, workspace, captures):
    product_id = data['kym'].get('product_id', '')
    if not re.fullmatch(r'[a-z0-9][a-z0-9_-]*', product_id):
        return
    root = workspace / '.kym-tco' / product_id
    captured = captures is not None

    def source_bytes(value, prefix):
        if not isinstance(value, str) or not value.startswith(prefix):
            # Old reader inputs can name manifests outside the canonical inventory.
            return None
        if captured:
            # An analyzed candidate is replayable without live source files.
            return captures.get(value)
        location = local_path(root, value, must_exist=False)
        return location.read_bytes() if location.is_file() else None

    for value in data['kym'].get('source_manifest_refs', []):
        raw = source_bytes(value, 'sources/')
        if raw is None:
            continue
        manifest = read_json(Path(value), raw)
        if manifest.get('schema') not in {'kym_tco.source_manifest.v1', 'kym_tco.source_manifest.v2'}:
            raise ValueError('KYM 来源清单格式不符。')
        snapshot = manifest['snapshot_ref']
        payload = source_bytes(snapshot, 'sources/snapshots/')
        if payload is None:
            continue
        if 'sha256:' + digest(payload) != manifest['digest']:
            raise ValueError('KYM 来源快照字节与登记摘要不符：' + manifest['source_id'])
        yield manifest, payload


def source_page(name, text, raw_relative, payload):
    """固定风格的纯文本阅读页；源内容只进入转义后的 pre。"""
    css = (SKILL / 'assets/reader.css').read_text(encoding='utf-8')
    lines = ''.join(f'<span id="L{number}">{esc(line)}</span>' for number, line in enumerate(text.splitlines(keepends=True), 1))
    return ('<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; style-src \'unsafe-inline\'; base-uri \'none\'; form-action \'none\'">'
            '<title>' + esc(name) + ' · 来源阅读</title><style>' + css + '</style></head><body><header><h1>来源阅读</h1><p>' + esc(name) + '</p></header><main><section>'
            '<p>以下按纯文本展示，保留原内容；阅读页不执行来源中的代码。</p><p><a href="../reader.html">返回阅读入口</a>；使用浏览器返回可回到此前规则或场景位置。</p><p>原文件摘要：sha256:' + digest(payload) + '</p><p><a href="' + esc(raw_relative) + '" download>下载原文件（保留原始字节）</a></p>'
            '<pre style="white-space:pre-wrap;overflow-wrap:anywhere">' + lines + '</pre></section></main></body></html>')


ECQ_LABELS = {
    'acceptance_blocked': '有验收阻断', 'insufficient_evidence': '证据不足',
    'pending_verification': '待验证', 'no_blocker_observed': '本范围未发现阻断',
    'observed_pass': '实际观察通过', 'reported_pass': '仅报告通过', 'failed': '失败',
    'blocked': '受阻', 'not_run': '未运行', 'unknown': '未知',
    'not_evaluated': '未评估', 'met': '已达目标', 'gaps': '仍有缺口', 'stale': '原证据当前不适用',
    'design': '设计', 'implementation': '实现', 'verification': '验证', 'integration': '集成',
    'evidence': '补证据', 'done': '已完成', 'doing': '进行中',
    'completed': '已完成', 'forward': '推进', 'regression': '回归', 'rework': '返工',
    'design_only': '已有设计', 'code_bound': '已有代码绑定', 'test_bound': '已有测试绑定',
    'bounded_runtime': '有限范围真实运行', 'contract_defined': '合同已定义',
    'implemented': '已实现', 'maintained': '持续维护', 'producer_checked': '作者已检查',
    'independently_validated': '已经独立验证',
    'complete': '完整', 'partial': '部分', 'connected': '已接入', 'unavailable': '未接入',
}


def ecq_value(value):
    if value is None:
        return '未知'
    if value is True:
        return '是'
    if value is False:
        return '否'
    if isinstance(value, (dict, list)):
        return _FULL.text(value)
    return str(value)


def ecq_label(value):
    return ECQ_LABELS.get(value, value) if isinstance(value, str) else ecq_value(value)


def ecq_title(value, fallback):
    if isinstance(value, dict):
        return value.get('title') or value.get('text') or value.get('label') or fallback
    return value if isinstance(value, str) else fallback


def ecq_c_text(metric):
    return metric.get('display', {}).get('text', '未知')


def ecq_q_text(metric):
    observed = metric.get('observed')
    if observed is not None and observed[1] == 0:
        return '本范围尚无可计数的关键验收要求，不输出验证比例'
    return (' / '.join(str(v) for v in observed) + ' 条关键要求已获适用观察验证' if observed is not None else '关键要求验证情况未知')


def ecq_writer(markdown):
    """两种阅读输出使用同一业务投影与同一段落/表格顺序。"""
    out = []
    fmt = md_text if markdown else esc
    def p(value):
        out.append(fmt(value) + '\n' if markdown else '<p>' + fmt(value) + '</p>')
    def heading(value, level=4):
        out.append('#' * level + ' ' + fmt(value) + '\n' if markdown else '<h' + str(level) + '>' + fmt(value) + '</h' + str(level) + '>')
    def table(headers, rows, role=None, row_ids=None):
        if markdown:
            out.append('| ' + ' | '.join(fmt(v) for v in headers) + ' |\n| ' + ' | '.join('---' for _ in headers) + ' |')
            out.extend('| ' + ' | '.join(fmt(v) for v in row) + ' |' for row in rows)
            out.append('')
        else:
            out.append('<div class="table-scroll"><table' + (' data-ecq-table="' + esc(role) + '"' if role else '') + '><thead><tr>' + ''.join('<th>' + fmt(v) + '</th>' for v in headers) + '</tr></thead><tbody>' + ''.join('<tr' + (' data-requirement-id="' + esc(row_ids[index]) + '"' if row_ids is not None else '') + '>' + ''.join('<td>' + fmt(v) + '</td>' for v in row) + '</tr>' for index, row in enumerate(rows)) + '</tbody></table></div>')
    def details(title, value):
        out.append('<details><summary>' + esc(title) + '</summary>')
        def rows(item, prefix=''):
            if isinstance(item, dict):
                return [row for k, v in item.items() for row in rows(v, prefix + (' / ' if prefix else '') + str(k))]
            if isinstance(item, list):
                return [row for i, v in enumerate(item) for row in rows(v, prefix + ' · ' + str(i + 1))] or [[prefix, '未列条目']]
            return [[prefix, ecq_value(item)]]
        table(['字段', '来源值'], rows(value))
        out.append('</details>\n')
    def link(label, href):
        out.append('[' + fmt(label) + '](' + href + ')\n' if markdown else '<p><a href="' + esc(href) + '">' + esc(label) + '</a></p>')
    return out, p, heading, table, details, link


def ecq_reference(projection, ref, link, links, label='查看来源', snapshot_id=None):
    if not isinstance(ref, dict) or not ref.get('source_id'):
        return
    snapshot_id = snapshot_id or projection['snapshot_id']
    context = next((c for c in projection.get('source_contexts', []) if c['snapshot_id'] == snapshot_id), None)
    sources = context['sources'] if context else (projection['sources'] if snapshot_id == projection['snapshot_id'] else [])
    source = next((s for s in sources if s['id'] == ref['source_id']), None)
    binding = (source or {}).get('binding') or {}
    href = links.get(('ecq', 'workspace', binding.get('path')))
    if href:
        link(label + ' · ' + ref['source_id'] + ' ' + ref.get('pointer', ''), href)


def ecq_capability(data, key, links, markdown=False, tps=(), historical=False):
    out, p, heading, table, details, link = ecq_writer(markdown)
    projection = data.get('_ecq')
    cap = next((c for c in (projection or {}).get('capabilities', []) if c['m1_id'] == key), None)
    if projection:
        scope = projection['scope']
        p('E/C/Q 统计范围：' + '、'.join(scope['tp_ids']) + '；截止：' + projection['cutoff'] + '。切换目标筛选不会重新计算。')
        if tps and not set(tps).issubset(scope['tp_ids']):
            p('当前展示目标未纳入这份 E/C/Q 统计范围；以下仅供查看原统计范围资料，不能作为当前目标达成结论。')
    if not markdown:
        out.append('<div class="ecq-cards">')
    for axis, title in [('E', 'E · 已做工作'), ('C', 'C · 功能实现覆盖'), ('Q', 'Q · 验证与问题')]:
        if not markdown:
            out.append('<article class="ecq-card" data-ecq-axis="' + axis + '">')
        heading(title)
        if not cap:
            p({'E': '真实 Session 与贡献尚未整理，数量未知。', 'C': '功能实现程度未知，尚无本范围的可信估算。', 'Q': '关键要求验证及问题资料尚未整理。'}[axis])
        elif axis == 'E':
            metric = cap['E']
            p(('实际参与的 Session 数：' + str(metric['count'])) if metric['count'] is not None else '真实 Session 历史未完整接入，数量未知；不把计划当成执行。')
            p('Session 历史完整性：' + ecq_label(metric.get('history_completeness', 'unknown')) + '；部分或未知时，上述数量只代表已接入的已知贡献。')
            p('已完成：' + ecq_value(metric.get('completed_session_count')) + '；进行中：' + ecq_value(metric.get('doing_session_count')) + '；完成分类未知：' + ecq_value(metric.get('classification_unknown_count')))
            p('贡献事件：' + ecq_value(metric.get('event_count')) + '；同一 Session 的多项贡献不会增加 Session 数。')
            p('贡献结果：' + '；'.join(ecq_label(name) + ' ' + str(count) for name, count in metric['outcome_counts'].items()))
        elif axis == 'C':
            metric = cap['C']
            p('当前 C 不适用：本 M 已移出当前范围。' if historical else ecq_c_text(metric))
            p(metric['scope_label'] + '；原业务要求数：' + ecq_value(metric['requirement_count']) + '；权重分母：' + ecq_value(metric['denominator_weight']) + '；未知要求：' + ecq_value(metric['unknown_count']))
            core_text = metric['display'].get('core_text')
            if core_text and core_text != ecq_c_text(metric):
                p(core_text)
            elif not core_text:
                p('核心行为：' + {'available': '已具备', 'unavailable': '未具备', 'unknown': '待确认'}.get(metric['core_behavior'], '待确认'))
            if not metric['whole_M_claim_allowed']:
                p('只描述已整理范围，不能代表整个 M。')
            details('C 数值区间与完整口径', {'区间原显示': metric['display']['detail_text'], '原始指标': metric})
        else:
            metric = cap['Q']
            p(('历史质量资料，不作当前验收结论。' if historical else '') + ecq_q_text(metric))
            p(ecq_label(metric['status']) + '；问题数：' + ecq_value(metric.get('issue_count')) + '。这是逐要求判断，不是综合质量分。')
        if not markdown:
            out.append('</article>')
    if not markdown:
        out.append('</div>')
    if not cap:
        p('尚未接入本 M 的 E/C/Q 评估；不从原 Coverage 状态推算比例或质量。')
        return '\n'.join(out)
    heading('实际 Session 与贡献时间线')
    table(['Session', '工作类别', '当前分类', '原记录'], [[s['session_id'], ecq_label(s.get('category')), ecq_label(s.get('classification')), ecq_value(s.get('source_values'))] for s in cap['E']['sessions']])
    for session in cap['E']['sessions']:
        ecq_reference(projection, session.get('record_ref'), link, links, 'Session 原记录')
    table(['Session', '贡献时间', '发生了什么', '结果'], [[event['session_id'], event['event'].get('observed_at', '未提供'), event['event'].get('summary', '未提供'), ecq_label(event['event'].get('outcome', 'unknown'))] for event in cap['E']['events']])
    details('贡献事件、分类与技术来源详情', cap['E'])
    heading('质量问题与主要缺口')
    for issue in cap['Q'].get('issues', []):
        p(_FULL.text(issue))
    seen_gaps = set()
    for condition in cap['Q'].get('conditions', []):
        gap_text = _FULL.text(condition['gaps']) if condition.get('gaps') else ''
        if gap_text and gap_text not in seen_gaps:
            seen_gaps.add(gap_text)
            p('待补证据（相同缺口共用此说明）：' + gap_text)
    heading('推进前建议先做什么')
    if not cap['next_step_ids']:
        p('本次没有登记本 M 的候选动作；不自动创建或执行 Session。')
    for step_id in cap['next_step_ids']:
        step = next(step for step in projection['next_steps'] if step['id'] == step_id)
        link(('候选 Session：' if step['kind'] == 'session' else '最小动作：') + step['title'], '#' + anchor('ecq-step/' + step_id))
    return '\n'.join(out)


def ecq_overview(data, links, markdown=False):
    projection = data.get('_ecq')
    if not projection:
        return ''
    out, p, heading, table, details, link = ecq_writer(markdown)
    heading('E/C/Q 资料范围与历史', 2)
    p('这份评估是候选阅读资料，不创建业务批准。截止：' + projection['cutoff'] + '；统计目标：' + '、'.join(projection['scope']['tp_ids']))
    p('全范围实际 Session：' + ecq_value(projection['global']['E']['count']) + '；同一 Session 跨 M 只在全范围计一次。')
    heading('来源已有的未执行计划：不计入已做工作', 3)
    table(['计划 Session', '原工作类别', '原计划状态'], [[s['session_id'], ecq_label(s.get('category')), ecq_label(s['source_values'].get('status'))] for s in projection['global']['E'].get('planned_sessions', [])])
    for session in projection['global']['E'].get('planned_sessions', []):
        ecq_reference(projection, session.get('record_ref'), link, links, '未执行计划原记录')
    p('全范围 C：' + ecq_c_text(projection['global']['C']) + '；权重分母：' + ecq_value(projection['global']['C']['denominator_weight']))
    target = projection.get('tp_target', 'unknown')
    p('目标门槛是否达成：' + (ecq_label(target) if isinstance(target, str) else '见绑定目标报告原文') + '。应查看目标报告，不能从 C 功能份额推定目标达成。')
    table(['资料', '是否接入', '完整性', '抽取可信'], [[s['id'], ecq_label(s['availability']), ecq_label(s['completeness']), ecq_value(s.get('trusted'))] for s in projection['sources']])
    details('范围、版本与警告详情', {'scope': projection['scope'], 'warnings': projection['warnings']})
    for warning in projection['warnings']:
        p('来源提醒：' + warning['message'])
    table(['历史快照', '截止', '当时的 M', '全范围 C', '全范围实际 Session'], [[h['snapshot_id'], h['cutoff'], '、'.join(h['current_m1_ids']), ecq_c_text(h['global_C']), ecq_value(h['global_E']['count'])] for h in projection['history']])
    if isinstance(target, dict):
        table(['目标', '原报告状态'], [[pid, ecq_label(row.get('status', 'unknown'))] for pid, row in target.items()])
    for history in projection['history']:
        link('查看历史快照及其当时来源 · ' + history['snapshot_id'], '#' + anchor('ecq-context/' + history['snapshot_id']))
    for report in projection.get('source_validation_reports', []):
        heading('原工具检查报告：保留原结论', 3)
        original = report['report'] if isinstance(report['report'], dict) else {}
        summary = []
        for key, label in [('status', '检查状态'), ('result', '检查结果'), ('exit_code', '退出码')]:
            if key in original and not isinstance(original[key], (dict, list)):
                value = original[key]
                displayed = str(ecq_label(value))
                if isinstance(value, str) and displayed != value:
                    displayed += ' (' + value + ')'
                summary.append([label, displayed])
        if summary:
            table(['原报告项目', '原报告值'], summary)
        p('完整结论、逐项结果和技术字段保留在原报告中；本页只读展示，不创建新的运行或批准。')
        binding = report.get('binding') or {}
        href = links.get(('ecq', 'workspace', binding.get('path')))
        if href:
            link('查看原工具报告原文', href)
    historical = [c for c in projection['capabilities'] if not c['current']]
    if historical:
        heading('历史 M：不进入当前唯一能力与 C 分母', 2)
        for cap in historical:
            heading(ecq_title(cap.get('definition'), cap['m1_id']), 3)
            out.append(ecq_capability(data, cap['m1_id'], links, markdown, historical=True))
    heading('候选下一步：共享卡只保存一份', 2)
    p('先核对和复用已有证据；这些是建议，不触发执行、不进入 E，也不承诺 C 增长。')
    for step in projection['next_steps']:
        out.append('<a id="' + anchor('ecq-step/' + step['id']) + '"></a>')
        heading(('候选 Session：' if step['kind'] == 'session' else '最小动作：') + step['title'], 3)
        p('建议理由：' + step['reason'])
        for label, field in [('预期产出', 'expected_outputs'), ('怎样算完成', 'acceptance_criteria'), ('依赖候选', 'dependencies'), ('外部阻断', 'blockers')]:
            p(label + '：' + ('；'.join(step[field]) or '未登记'))
        p('投入估算：' + ecq_value(step['effort']))
        for ref in step['input_refs']:
            ecq_reference(projection, ref, link, links, '建议依据')
        details('共享候选的技术对应', {'id': step['id'], 'mapping_ids': step['mapping_ids']})
    heading('E/C/Q 来源、规则与核对材料', 2)
    for context in projection.get('source_contexts', []):
        out.append('<a id="' + anchor('ecq-context/' + context['snapshot_id']) + '"></a>')
        out.append('<details><summary>' + esc('来源快照 · ' + context['snapshot_id']) + '</summary>')
        binding = context['assessment']
        link('该快照的评估伴随原文', links[('ecq', binding['base'], binding['path'])])
        for source in context['sources']:
            binding = source.get('binding') or {}
            href = links.get(('ecq', 'workspace', binding.get('path')))
            if href:
                link('该快照来源 · ' + source['id'], href)
        out.append('</details>\n')
    for binding in projection['bindings']:
        href = links[('ecq', binding['base'], binding['path'])]
        link(binding['base'] + '/' + binding['path'], href)
        p('sha256:' + binding['sha256'])
    link('评估伴随原文', links[('ecq', 'workspace', data['_ecq_assessment'])])
    link('引擎投影原文', links[('generated', 'ecq')])
    return '\n'.join(out)


def target_contract(profile, markdown=False):
    out, p, heading, table, details, _ = ecq_writer(markdown)
    out.append('<details><summary>本目标的门槛与原字段详情</summary>')
    p('目标门槛与功能实现份额 C 分开；更严的运行目标不代表功能实现倒退，也不代表目标已达成。')
    goals = {'contract': '合同目标', 'implementation': '实现目标', 'runtime': '运行目标'}
    table(['目标', '覆盖门槛', '生命周期门槛', '验证门槛'], [[goals.get(g['id'], g['id']), ecq_label(g.get('minimum_coverage_state', '未设置')), ecq_label(g.get('minimum_lifecycle_state', '未设置')), ecq_label(g.get('required_validation_posture', '未设置'))] for g in profile.get('coverage_goals', [])])
    details('目标原始要求与适用范围', profile)
    out.append('</details>\n')
    return '\n'.join(out)


def panorama_data(data, caps, statements):
    kym = data['kym']
    detail = data['detail']
    reading = detail.get('panorama', {})
    scope = {(p['id'], rid) for p in kym.get('target_profiles', []) for rid in p['requirement_refs']}
    if any(rid not in statements for _, rid in scope):
        raise ValueError('目标引用了本版 KYM 中没有的要求。')
    explanations = {}
    overview = reading.get('overview', {})
    for sid in overview.get('source_statement_ids', []):
        if sid not in statements:
            raise ValueError('全景摘要引用了不存在的来源陈述：' + sid)
    for item in reading.get('requirements', []):
        key = (item['target_id'], item['statement_id'])
        if key in explanations or key not in scope:
            raise ValueError('全景要求重复或不属于指定目标：' + '/'.join(key))
        if not item['acceptance'] and not item['open_questions']:
            raise ValueError('全景要求必须给出判断标准或具名待确认事项：' + '/'.join(key))
        explanations[key] = item
    if reading and explanations.keys() != scope:
        raise ValueError('全景说明必须逐一对应实际目标要求，包括技术细项。')
    for (tp, rid), item in explanations.items():
        seen = {rid}
        parent = item.get('parent_statement_id')
        while parent:
            if parent in seen or (tp, parent) not in explanations:
                raise ValueError('全景要求的上层要求跨目标、缺失或形成循环：' + tp + '/' + rid)
            seen.add(parent)
            parent = explanations[tp, parent].get('parent_statement_id')

    projection = data.get('_analysis_projection', {})
    relationships = {}
    gaps = {}
    for row in projection.get('relations', []):
        capability = row['capability_ref']
        key = (row['target_profile_id'], row['requirement_ref']['id'])
        if key not in scope or capability['namespace'] != 'kym_node' or capability['id'] not in caps:
            raise ValueError('全景责任关系的目标、要求或能力与当前阅读不一致。')
        relationships.setdefault(key, []).append(row)
    for row in projection.get('gaps', []):
        key = (row['target_profile_id'], row['requirement_ref']['id'])
        if key not in scope:
            raise ValueError('全景责任缺口超出当前目标和要求。')
        gaps.setdefault(key, []).append(row)

    numbers = {}
    groups = {}
    def visit(node, business=False, group=None):
        key = node['id']
        if business and key in caps:
            numbers[key] = f'M{len(numbers) + 1:02d}'
            groups[key] = group
            return
        root = key == 'business_rules' or node['title'].lower() == 'business rules'
        if business and group is None and node.get('children'):
            group = (key, node['title'])
        for child in node.get('children', []):
            visit(child, business or root, group)
    visit(kym['tree'])
    for key in sorted(caps.keys() - numbers.keys()):
        numbers[key] = f'M{len(numbers) + 1:02d}'
        groups[key] = None
    return {'overview': overview, 'requirements': explanations, 'relations': relationships,
            'gaps': gaps, 'numbers': numbers, 'groups': groups}


def panorama_group_key(panorama, label, key):
    if panorama is None:
        return label, label
    return panorama['groups'].get(key) or ('', label)


def capability_label(caps, key, panorama=None):
    if panorama is not None:
        return panorama['numbers'][key] + ' ' + caps[key]['title']
    return caps[key].get('title', key) + ' · ' + key


def panorama_counts(profiles, panorama):
    pairs = [(p['id'], rid) for p in profiles for rid in p['requirement_refs']]
    unique = {rid for _, rid in pairs}
    children = sum(bool(panorama['requirements'].get(key, {}).get('parent_statement_id')) for key in pairs)
    groups = {group[0] for group in panorama['groups'].values() if group is not None}
    breakdown = f'（其中 {children} 项是下级细项）' if children else ''
    return (f'{len(profiles)} 个目标 · {len(unique)} 条唯一原要求 · '
            f'{len(pairs)} 项目标内归属{breakdown} · '
            f'{len(groups)} 个能力组 · {len(panorama["numbers"])} 项能力')


def panorama_intro(data, panorama, statements):
    kym, detail = data['kym'], data['detail']
    profiles = kym.get('target_profiles', [])
    overview = panorama['overview']
    out = ['<section id="product-overview"><h2>产品全景</h2><p>' +
           esc(overview.get('summary', detail['intake']['purpose'])) + '</p>']
    if overview.get('example'):
        out.append('<h3>从一个使用场景看全貌</h3><p>' + esc(overview['example']) + '</p>')
    out.append('<p>阅读对象：' + esc(detail['intake']['audience']) + '</p>')
    out.append('<p>' + panorama_counts(profiles, panorama) + '</p>')
    out.append('<dl><dt>TP · 产品目标</dt><dd>使用者最终要达到什么结果。</dd>'
               '<dt>Req · 目标要求</dt><dd>为达到结果，需要兑现哪些承诺。</dd>'
               '<dt>Mc · 能力分组</dt><dd>哪些能力放在一起阅读。</dd>'
               '<dt>M · 具体能力</dt><dd>哪项能力承担或支撑具体行为。</dd></dl>')
    if profiles:
        out.append('<ul>' + ''.join('<li><a href="#' + anchor('req-tp/' + p['id']) + '">' +
                   esc(p['label']) + '</a> · ' + esc(p.get('objective', p.get('description', '目标结果待确认'))) + '</li>' for p in profiles) + '</ul>')
    else:
        out.append('<p>当前资料还没有确认产品目标。可以先看<a href="#capability-details">能力详情</a>及<a href="#global-questions">待确认问题</a>。</p>')
    if overview.get('source_statement_ids'):
        out.append('<details><summary>摘要依据</summary>' +
                   '<ul>' + ''.join('<li>' + statement_link(data, statements[sid]) + '</li>' for sid in overview['source_statement_ids']) + '</ul>' + '</details>')
    out.append('</section>')
    return '\n'.join(out)


def relation_scope(row):
    behavior = row['behavior'].strip().rstrip('。')
    return [value for value in row['contribution_scope'] if value.strip().rstrip('。') != behavior]


def panorama_requirements(data, panorama, caps, statements, links):
    out = ['<section id="target-requirements"><h2>目标 → 要求 → 责任能力</h2>'
           '<p>直接责任说明哪一项行为有明确承担者。必要支撑提供完成它所需的输入、条件或检查。'
           '实际做到哪一步，见能力详情中的证据。</p>']
    for profile in data['kym'].get('target_profiles', []):
        tp = profile['id']
        out.append('<section id="' + anchor('req-tp/' + tp) + '"><h3>' + esc(profile['label']) + '</h3><p>' +
                   esc(profile.get('objective', profile.get('description', '目标结果待确认'))) + '</p>')
        if profile.get('exclusions'):
            out.append('<details><summary>目标的适用边界</summary>' + items(profile['exclusions']) + '</details>')
        if not profile['requirement_refs']:
            out.append('<p>本目标还没有登记具体要求。先与提出目标的人确认应交付的结果和判断标准。</p>')
        def requirement(rid):
            key = (tp, rid)
            item = panorama['requirements'].get(key, {})
            identity = panorama_requirement_anchor(data, tp, rid)
            title = statements[rid]['text']
            out.append('<article class="panorama-requirement" id="' + identity + '" data-target-profile="' +
                       esc(tp) + '" data-requirement="' + esc(rid) + '"><details><summary>' +
                       esc(item.get('title', title)) + '</summary>')
            if item:
                out.append('<p>范围：' + esc(item['scope']) + '</p><p>目的：' + esc(item['purpose']) + '</p>')
                if item['acceptance']:
                    out.append('<h4>怎样算达到要求</h4>' + items(item['acceptance']))
                if item['open_questions']:
                    out.append('<h4>还需确认什么</h4>' + items(item['open_questions']))
                if item['title'] != title:
                    out.append('<p>原要求：' + esc(title) + '</p>')
            if not item:
                out.append('<p>本版全景未单列判断标准。先查阅原要求和来源，仍不明确时请要求提出方确认达标结果与适用条件。</p>')
            status = statement_label(statements[rid])
            sources = list(statement_sources(statements[rid], links))
            out.append('<p>' + ' · '.join(([esc(status)] if status else []) + sources +
                       [read_link('查看 KYM 原要求', statement_anchor(data, rid))]) + '</p>')
            rows = panorama['relations'].get(key, [])
            if not any(row['relation'] == 'direct' for row in rows):
                out.append('<p>本目标下还没有登记直接承担这条要求的能力。需要核对哪项能力承担要求中的行为。</p>')
            for row in rows:
                capability = row['capability_ref']['id']
                label = relation_label(row)
                out.append('<p data-panorama-edge="' + esc(row['id']) + '">' + label +
                           ' <a class="analysis-capability-link" href="#' + anchor('shared/' + capability) + '">' +
                           esc(capability_label(caps, capability, panorama)) + '</a> · ' +
                           esc(row['behavior']) + '</p>' + (items(relation_scope(row)) if relation_scope(row) else ''))
                if row['uncovered']:
                    out.append('<p>这项能力还没有说明的范围</p>' + items(row['uncovered']))
                out.append('<details><summary>查看关联依据</summary><p>' + esc(row['rationale']) + '</p>')
                if row.get('inference'):
                    out.append('<p>这条关联含推断</p>' + items(row['inference']))
                out.append('<ul>' + ''.join('<li>' + statement_link(data, statements[ref['id']]) + '</li>'
                           for ref in row.get('basis_refs', [])) + '</ul></details>')
            for gap in panorama['gaps'].get(key, []):
                out.append('<p>' + esc(gap['reason']) + '</p><p>' + esc(gap['next_action']) + '</p>'
                           '<details><summary>缺口回查标识</summary><p>' + esc(gap['id']) + '</p></details>')
            for child in profile['requirement_refs']:
                if panorama['requirements'].get((tp, child), {}).get('parent_statement_id') == rid:
                    requirement(child)
            out.append('</details></article>')
        for rid in profile['requirement_refs']:
            if not panorama['requirements'].get((tp, rid), {}).get('parent_statement_id'):
                requirement(rid)
        out.append('</section>')
    out.append('</section>')
    return '\n'.join(out)


def panorama_relationships(data, panorama, caps, statements):
    profiles = data['kym'].get('target_profiles', [])
    if not profiles:
        return '<section id="relationship-check"><h2>关系检查</h2><p>确认目标和要求之后，可以在这里核对责任关系。</p></section>'
    out = ['<section id="relationship-check"><h2>关系检查</h2>'
           '<p>空白表示本版没有登记关联。可按目标查矩阵，也可按一项能力反查。</p>']
    for profile in profiles:
        tp = profile['id']
        numbers = panorama['numbers']
        out.append('<details class="responsibility-matrix" id="' + anchor('matrix/' + tp) + '"><summary>' + esc(profile['label']) + ' · 责任矩阵</summary>'
                   '<div class="table-scroll" tabindex="0" role="region" aria-label="' + esc(profile['label']) +
                   '的责任矩阵，可横向滚动"><table><thead><tr><th scope="col">要求</th>')
        for cap in numbers:
            href = anchor('shared/' + cap)
            out.append('<th scope="col"><a class="analysis-capability-link" href="#' + href + '">' + esc(numbers[cap]) + '</a></th>')
        out.append('</tr></thead><tbody>')
        for rid in profile['requirement_refs']:
            key = (tp, rid)
            identity = panorama_requirement_anchor(data, tp, rid)
            title = panorama['requirements'].get(key, {}).get('title', statements[rid]['text'])
            out.append('<tr><th scope="row"><a href="#' + identity + '">' + esc(title) + '</a></th>')
            kinds_by_cap = {}
            for row in panorama['relations'].get(key, []):
                kinds_by_cap.setdefault(row['capability_ref']['id'], []).append(
                    '直接' if row['relation'] == 'direct' else '支撑')
            out.extend('<td>' + '、'.join(dict.fromkeys(kinds_by_cap.get(cap, []))) + '</td>' for cap in numbers)
            out.append('</tr>')
        out.append('</tbody></table></div></details>')
    out.append('<section id="capability-requirements"><h3>按能力反查目标与要求</h3><ul>')
    for key in panorama['numbers']:
        out.append('<li><a class="analysis-capability-link" href="#' + anchor('shared/' + key) + '">' +
                   esc(capability_label(caps, key, panorama)) + '</a> · ' +
                   (', '.join(panorama_backlinks(data, panorama, key, statements)) or '尚无登记关系') + '</li>')
    out.append('</ul></section></section>')
    return '\n'.join(out)


def read_link(title, identity, markdown=False):
    if markdown:
        return '[' + md_text(title) + '](#' + identity + ')'
    return '<a href="#' + identity + '">' + esc(title) + '</a>'


def statement_link(data, statement, markdown=False):
    status = statement_label(statement)
    label = statement['text'] + ('（' + status + '）' if status else '')
    return read_link(label, statement_anchor(data, statement['id']), markdown)


def relation_label(row):
    if row['relation'] == 'direct':
        return '直接承担'
    return '必要前置支撑' if row.get('dependency_kind') == 'precondition' else '必要支撑'


def panorama_backlinks(data, panorama, key, statements, markdown=False):
    profiles = {p['id']: p['label'] for p in data['kym'].get('target_profiles', [])}
    links = []
    for (tp, rid), rows in panorama['relations'].items():
        labels = list(dict.fromkeys(relation_label(row) for row in rows if row['capability_ref']['id'] == key))
        if labels:
            identity = panorama_requirement_anchor(data, tp, rid)
            title = panorama['requirements'].get((tp, rid), {}).get('title', statements[rid]['text'])
            links.append(read_link(profiles[tp] + ' · ' + title + '（' + '、'.join(labels) + '）', identity, markdown))
    return links


def panorama_markdown(data, panorama, caps, statements, links):
    """Rich links and scope are projected from the same data as the HTML reader."""
    overview = panorama['overview']
    profiles = data['kym'].get('target_profiles', [])
    out = ['[产品全景](#product-overview) · [目标与要求](#target-requirements) · '
           '[能力分组](#business-navigation) · [能力详情](#capability-details) · '
           '[关系检查](#relationship-check) · [待确认问题](#global-questions) · [来源](#reading-sources)',
           '<a id="product-overview"></a>', '## 产品全景',
           md_text(overview.get('summary', data['detail']['intake']['purpose'])),
           '阅读对象 ' + md_text(data['detail']['intake']['audience']),
           '| 概念 | 回答的问题 |\n| --- | --- |\n'
           '| TP · 产品目标 | 使用者最终要达到什么结果 |\n'
           '| Req · 目标要求 | 为达到结果需要兑现什么 |\n'
           '| Mc · 能力分组 | 哪些能力放在一起阅读 |\n'
           '| M · 具体能力 | 哪项能力承担或支撑具体行为 |']
    details = panorama['requirements']
    out.append(panorama_counts(profiles, panorama))
    if overview.get('example'):
        out.append('### 从一个使用场景看全貌\n\n' + md_text(overview['example']))
    if overview.get('source_statement_ids'):
        out.append('摘要依据\n\n' + '\n'.join('- ' + statement_link(data, statements[sid], True)
                                             for sid in overview['source_statement_ids']))
    if profiles:
        out.append('\n'.join('- ' + read_link(p['label'], anchor('req-tp/' + p['id']), True) for p in profiles))
    else:
        out.append('当前资料还没有确认产品目标。可以先看[能力详情](#capability-details)及[待确认问题](#global-questions)。')
    out.extend(['<a id="target-requirements"></a>', '## 目标 → 要求 → 责任能力',
                '直接责任说明哪一项行为有明确承担者。必要支撑提供完成它所需的输入、条件或检查。实际做到哪一步，见能力详情中的证据。'])
    for profile in profiles:
        tp = profile['id']
        out.extend(['<a id="' + anchor('req-tp/' + tp) + '"></a>', '### ' + md_text(profile['label']),
                    md_text(profile.get('objective', profile.get('description', '目标结果待确认')))])
        if profile.get('exclusions'):
            out.append('目标的适用边界\n\n' + '\n'.join('- ' + md_text(value) for value in profile['exclusions']))
        if not profile['requirement_refs']:
            out.append('本目标还没有登记具体要求。先与提出目标的人确认应交付的结果和判断标准。')
        def requirement(rid, level=4):
            key = (tp, rid)
            item, statement = details.get(key, {}), statements[rid]
            out.append('<a class="panorama-requirement" id="' + panorama_requirement_anchor(data, tp, rid) +
                       '" data-target-profile="' + esc(tp) + '" data-requirement="' + esc(rid) + '"></a>')
            out.append('#' * min(level, 6) + ' ' + md_text(item.get('title', statement['text'])))
            status = statement_label(statement)
            out.append(' · '.join(([md_text(status)] if status else []) +
                                   [read_link('查看 KYM 原要求', statement_anchor(data, rid), True),
                                    *statement_sources(statement, links, markdown=True)]))
            if item and item['title'] != statement['text']:
                out.append('原要求 ' + md_text(statement['text']))
            if item:
                out.append('范围 ' + md_text(item['scope']) + ' · 目的 ' + md_text(item['purpose']))
                for label, field in [('怎样算达到要求', 'acceptance'), ('还需确认什么', 'open_questions')]:
                    if item[field]:
                        out.append(label + '\n\n' + '\n'.join('- ' + md_text(line) for line in item[field]))
            else:
                out.append('本版全景未单列判断标准。先查阅原要求和来源，仍不明确时请要求提出方确认达标结果与适用条件。')
            rows = panorama['relations'].get(key, [])
            if not any(row['relation'] == 'direct' for row in rows):
                out.append('本目标下还没有登记直接承担这条要求的能力。需要核对哪项能力承担要求中的行为。')
            for row in rows:
                cap = row['capability_ref']['id']
                out.append('<span data-panorama-edge="' + esc(row['id']) + '"></span>\n\n' +
                           relation_label(row) + ' ' + read_link(capability_label(caps, cap, panorama), anchor('shared/' + cap), True)
                           + ' · ' + md_text(row['behavior']))
                if relation_scope(row):
                    out.append('承担范围 ' + '、'.join(md_text(text) for text in relation_scope(row)))
                if row['uncovered']:
                    out.append('这项能力还没有说明的范围 ' + '、'.join(md_text(text) for text in row['uncovered']))
                out.append('关联依据 ' + md_text(row['rationale']) + '。' +
                           '、'.join(statement_link(data, statements[ref['id']], True) for ref in row.get('basis_refs', [])))
                if row.get('inference'):
                    out.append('这条关联含推断 ' + '、'.join(md_text(text) for text in row['inference']))
            for gap in panorama['gaps'].get(key, []):
                out.append(md_text(gap['reason']) + '\n\n' + md_text(gap['next_action']) + ' · ' + md_text(gap['id']))
            for child in profile['requirement_refs']:
                if details.get((tp, child), {}).get('parent_statement_id') == rid:
                    requirement(child, level + 1)
        for rid in profile['requirement_refs']:
            if not details.get((tp, rid), {}).get('parent_statement_id'):
                requirement(rid)
    return '\n\n'.join(out)


def panorama_markdown_relationships(data, panorama, caps, statements):
    out = ['<a id="relationship-check"></a>', '## 关系检查']
    profiles = data['kym'].get('target_profiles', [])
    if not profiles:
        return '\n\n'.join(out + ['确认目标和要求之后，可以在这里核对责任关系。'])
    out.append('空白表示本版没有登记关联。可按目标查矩阵，也可按一项能力反查。')
    nums = panorama['numbers']
    headers = ['要求'] + [read_link(nums[cap], anchor('shared/' + cap), True) for cap in nums]
    def row(values):
        return '| ' + ' | '.join(values) + ' |'
    for profile in profiles:
        tp = profile['id']
        out.append('### ' + md_text(profile['label']) + ' · 责任矩阵')
        table = [row(headers), row(['---'] * len(headers))]
        for rid in profile['requirement_refs']:
            key = (tp, rid)
            title = panorama['requirements'].get(key, {}).get('title', statements[rid]['text'])
            cells = [read_link(title, panorama_requirement_anchor(data, tp, rid), True)]
            indexed = {}
            for edge in panorama['relations'].get(key, []):
                indexed.setdefault(edge['capability_ref']['id'], []).append('直接' if edge['relation'] == 'direct' else '支撑')
            cells.extend('、'.join(dict.fromkeys(indexed.get(cap, []))) for cap in nums)
            table.append(row(cells))
        out.append('\n'.join(table))
    out.append('### 按能力反查目标与要求')
    for key in nums:
        out.append('- ' + read_link(capability_label(caps, key, panorama), anchor('shared/' + key), True) +
                   ' · ' + ('、'.join(panorama_backlinks(data, panorama, key, statements, True)) or '尚无登记关系'))
    return '\n\n'.join(out)


def markdown_page(data, report, audited, links):
    findings, nodes, caps, _, records, tree, statements = audited
    detail, kym, model = data['detail'], data['kym'], data.get('model')
    panorama = data.get('_panorama') if not model else None
    if not model and panorama is None:
        panorama = panorama_data(data, caps, statements)
    profiles, membership, group_for = reader_structure(data, nodes, caps, panorama)
    capability_order = panorama['numbers'] if panorama is not None else sorted(caps)
    out = ['# ' + md_text(kym.get('product_id', '候选')) + ' · ' + ('TCO' if model else 'KYM') + ' 详细阅读',
           '', '本文件为候选阅读伴随，不创建业务批准、覆盖接受态或运行保证。', '']
    if panorama is not None:
        out.extend([panorama_markdown(data, panorama, caps, statements, links), ''])
    out.extend(['## 阅读目的与范围', '',
           md_text(detail['intake']['purpose']), '', '读者：' + md_text(detail['intake']['audience']) + '；模式：' + md_text(detail['intake']['mode']) + '；回答状态：' + md_text(detail['intake']['status']) + '（answered=已回答；assumed=假设；pending=待确认）。', '', '### 假设', ''])
    add = out.append
    def bullets(values, empty='未提供，待确认。'):
        if values:
            out.extend('- ' + md_text(value) for value in values)
        else:
            add(empty)
        add('')
    bullets(detail['intake']['assumptions'], '未记录假设。')
    add('## 阅读质量与证据边界\n')
    add('错误 ' + str(report['error_count']) + '；提醒 ' + str(report['warning_count']) + '。伴随检查不替代候选包 schema/语义门禁。\n')
    bullets([f['code'] + ' · ' + f['subject_id'] + ' · ' + f['message'] for f in findings], '未发现伴随结构错误；业务语义仍须独立审查。')
    add(_FULL.readings(data, markdown=True, links=links).replace('](', '&#93;('))
    add(_analysis_reading(data, caps, markdown=True, include_requirements=panorama is None).replace('](', '&#93;('))
    add('## 完整原 KYM 树与来源规则\n')
    # Raw source Markdown in the HTML tree is literal text, not reader navigation.
    add(source_tree_html(data, caps, statements, links=links).replace('](', '&#93;('))
    add('<a id="business-navigation"></a>\n')
    add('## Product / Business Rules · 目标 → 能力分组 → 能力\n')
    if panorama is not None and '_analysis_projection' not in data and profiles:
        add('这里按原树中的要求出处提供导航。具体责任仍需逐条确认。\n')
    add('TP 数 ' + str(len(profiles)) + '；唯一 M/规则数 ' + str(len(caps)) + '。Mc 只分组，不作为覆盖分母；此处不计算覆盖率。\n')
    if not profiles:
        add('来源未提供 Target Profile；只展示能力与待确认项。\n')
    if not model:
        for branch in empty_rule_branches(kym):
            add('### ' + md_text(branch.get('title', branch['id'])) + '（空分支，待确认）\n')
            add('来源未提供业务规则条目；保持空分支，不虚构能力或详细内容。\n')
    def render_capability(key, namespace, level=5):
        node = caps[key]
        view_key = namespace + '/' + key
        add('<a class="capability" data-m="' + esc(key) + '" id="' + anchor(view_key) + '"></a>\n')
        add(_analysis_alias(data, 'tco_m' if model else 'kym_node', key))
        add(_rule_reading(data, links, markdown=True, capability={'namespace':'tco_m' if model else 'kym_node','id':key}))
        add('#' * level + ' ' + md_text(capability_label(caps, key, panorama)) + '\n')
        add('共享 M/规则：' + md_text(key) + '；定义摘要：' + capability_identity(data, nodes, records, key) + '\n')
        add('本 M：' + md_text(capability_gaps(detail, findings, key)) + '\n')
        add('分组：' + md_text(group_for(key)) + '\n')
        if panorama is not None:
            back = panorama_backlinks(data, panorama, key, statements, markdown=True)
            if back:
                add('所服务的目标与要求 ' + '、'.join(back) + '\n')
        add(_FULL.readings(data, markdown=True, links=links, select=('model' if model else 'kym', key)).replace('](', '&#93;('))
        if model:
            add(ecq_capability(data, key, links, markdown=True, tps=[namespace.split('/')[1]] if namespace.startswith('tp/') else []))
        if model:
            add('**Topic（主题）：** ' + md_text(_FULL.text(node.get('topic', '未提供'))) + '\n')
            add('**Scope（范围）：**\n')
            for label, values in scope_sections(node):
                add(label + '：\n')
                bullets(values)
            add('**Purpose（目的）：** ' + md_text(_FULL.text(node.get('purpose', '未提供'))) + '\n')
            for projection in detail['projections']:
                if key in projection['tco_node_ids']:
                    add(md_text(rule_mapping(tree, projection)) + '\n')
                    add('<details><summary>对应关系详情</summary>\n')
                    add('来源节点 ID：' + md_text(projection['kym_node_id']) + '；关系原值：' + md_text(projection['relation']) + '；说明：' + md_text(projection['rationale']) + '\n')
                    add('</details>\n')
        else:
            add('#' * (level + 1) + ' 来源业务规则、TSP 子树与支持状态\n')
            add('见完整原 KYM 树：[来源规则](#' + anchor('kym/' + key) + ')。\n')
        if model:
            add('<details><summary>原 Coverage 状态与字段详情</summary>\n')
        add('#' * (level + 1) + ' 候选 Coverage 原始状态\n')
        note = coverage_note(data, records, key)
        if note:
            add(md_text(note) + '\n')
        record = records.get(key)
        if record:
            add('| 独立状态轴 | 候选原始值 |\n| --- | --- |')
            for field in ['coverage_state', 'evidence_peak_state', 'effective_state', 'claim_state', 'capability_lifecycle_state', 'validation_posture', 'resolution_status', 'claim_ceiling']:
                if field in record:
                    add('| ' + md_text(field) + ' | ' + md_text(record[field]) + ' |')
            add('')
            if 'scope_coverage' in record or 'missing_scope_items' in record:
                add('旧版 Scope Coverage（原始候选记录，不转换为 v4 requirement 或迁移状态）：\n')
                add('| Scope 原文 | 候选覆盖状态 | 原始说明 |\n| --- | --- | --- |')
                for row in record.get('scope_coverage', []):
                    add('| ' + md_text(row['scope']) + ' | ' + md_text(row['coverage_state']) + ' | ' + md_text(row['notes']) + ' |')
                add('\n旧版 missing_scope_items（原始缺失范围）：\n')
                bullets(record.get('missing_scope_items', []), '来源记录未列缺失范围；不能据此批准覆盖。')
        if model:
            add('</details>\n')
        cap = detail['capabilities'].get(key)
        if not cap:
            add('详细内容缺失；未评估，不能推导已覆盖。\n')
            return
        add('#' * (level + 1) + ' 输入 Input\n')
        bullets(cap['inputs'])
        add('#' * (level + 1) + ' 流程图与详细步骤\n')
        add(_FULL.flow(cap, view_key, markdown=True).replace('](#', '&#93;(#'))
        add('#' * (level + 1) + ' 输出 Output\n')
        bullets(cap['outputs'])
        add('#' * (level + 1) + ' 代表例子\n')
        bullets(cap['examples'])
        for diagram in cap['diagrams']:
            add(('（模型图）' if diagram['kind'] == 'modeling' else '（界面区块图）') + diagram_html(diagram))
        add('#' * (level + 1) + ' 本 M 逐行为判断\n')
        add('下方建议先说明最优先的一步；其余待满足条件仍列在状态与证据中。怎样算完成，见每行验收条件。\n')
        shared, evaluated, states = assessment_context(data, records, key, cap['assessment'])
        if not evaluated:
            add('本次尚未进行逐要求覆盖评估，不能据此认定已覆盖。下表保留各行为的证据、建议与验收条件。\n')
        for field, values in shared.items():
            for value, label in values.items():
                add('**' + label + '：** ' + md_text(value) + '\n')
        add('| 应证明的行为 / requirement | 已有证据与适用边界 | 主要缺口 | 最小建议动作 / 验收判据 |\n| --- | --- | --- | --- |')
        for row in cap['assessment']:
            mapping = assessment_mapping(row, evaluated, states)
            refs = ['[' + md_text(ref) + '](' + links[ref] + ')' if ref in links else md_text(ref) for ref in row['evidence_refs']]
            evidence = shared['evidence_summary'].get(row['evidence_summary'])
            applicability = shared['applicability'].get(row['applicability'])
            add('| ' + md_text(row['behavior']) + ('<br>' + md_text(mapping) if mapping else '') + ' | ' + md_text('见' + evidence if evidence else row['evidence_summary']) + '<br>适用边界：' + md_text('见' + applicability if applicability else row['applicability']) + '<br>' + '<br>'.join(refs) + ' | ' + md_text(GAPS[row['gap_kind']]) + ' | ' + md_text(row['next_action']) + '<br>验收：' + md_text(row['acceptance']) + ' |')
        add('')
        add('#' * (level + 1) + ' 本 M 业务问题\n')
        bullets(cap['questions'], '本 M 未记录业务问题。')
    for profile in profiles:
        add('### ' + md_text(profile['label']) + '\n')
        add(md_text(profile.get('objective', profile.get('description', ''))) + '\n')
        add('声明上限：' + md_text(profile.get('claim_ceiling', '未提供')) + '\n')
        if model:
            original_profile = next((p for p in model.get('target_profiles', []) if p['id'] == profile['id']), profile)
            add(target_contract(original_profile, markdown=True))
        groups = {}
        for key in membership[profile['id']]:
            groups.setdefault(panorama_group_key(panorama, group_for(key), key), []).append(key)
        for (group_id, label), keys in groups.items():
            add('#### ' + md_text(label) + '\n')
            if panorama is not None and group_id:
                add('分组标识 ' + md_text(group_id) + '\n')
            for key in keys:
                add('- [' + md_text(capability_label(caps, key, panorama)) + '](#' + anchor('shared/' + key) + ')')
            add('')
        add('同目标其他 M 的缺口见各自条目；全局问题见独立区域。\n')
    add('<a id="capability-details"></a>\n')
    add('## Business Rules 共享能力详页\n')
    for key in capability_order:
        if not any(key in keys for keys in membership.values()):
            add('尚未归入目标的能力。\n')
        render_capability(key, 'shared', 3)
    if panorama is not None:
        add(panorama_markdown_relationships(data, panorama, caps, statements) + '\n')
    add('<a id="global-questions"></a>\n')
    add('## 全局问题（不归入任一 TP/M）\n')
    bullets(detail['global_questions'] + [q['summary'] for q in kym.get('unresolved_questions', []) if q.get('status') == 'open'], '未记录全局问题。')
    add(ecq_overview(data, links, markdown=True))
    add('## 建议目标切片（候选，未写入 canonical TP）\n')
    for profile in detail['intake']['proposed_profiles']:
        add('### ' + md_text(profile['label']) + '\n')
        add(md_text(profile['objective']) + '\n')
        add('推荐理由：' + md_text(profile['rationale']) + '\n')
    add('<a id="reading-sources"></a>\n')
    add('## 来源与模板摘要\n')
    add(md_text(VERSION) + '；模板摘要：' + report['template_sha256'] + '\n')
    for key, binding in detail['bindings'].items():
        add('- [' + md_text(key + ': ' + binding['path']) + '](' + links[binding['path']] + ') · sha256:' + binding['sha256'])
    add(_rule_reading(data, links, markdown=True))
    add('\n详细伴随：[reader-detail.json](' + links[('generated', 'detail')] + ')；检查：[reader-report.json](' + links[('generated', 'report')] + ')。\n')
    return '\n'.join(out)


def render_page(data, report, audited, links):
    findings, nodes, caps, _, records, tree, statements = audited
    detail, kym, model = data['detail'], data['kym'], data.get('model')
    panorama = data.get('_panorama') if not model else None
    if not model and panorama is None:
        panorama = panorama_data(data, caps, statements)
    profiles, membership, group_for = reader_structure(data, nodes, caps, panorama)
    capability_order = panorama['numbers'] if panorama is not None else sorted(caps)
    css = (SKILL / 'assets/reader.css').read_text(encoding='utf-8')
    js = (SKILL / 'assets/reader.js').read_text(encoding='utf-8')
    js_hash = base64.b64encode(hashlib.sha256(js.encode('utf-8')).digest()).decode('ascii')
    out = ['<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">',
           '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; style-src \'unsafe-inline\'; script-src \'sha256-' + js_hash + '\'; img-src \'none\'; base-uri \'none\'; form-action \'none\'">',
           '<title>' + esc(kym.get('product_id', '候选')) + ' · ' + ('TCO' if model else 'KYM') + ' 阅读</title><style>' + css + '</style></head><body>',
           '<header><p class="eyebrow">KYM / TCO · 候选阅读伴随</p><h1>' + esc(kym.get('product_id', '候选')) + ' · ' + ('TCO' if model else 'KYM') + '</h1><p>结构校验与阅读展示不创建业务批准、覆盖接受态或运行保证。</p></header><main>']
    add = out.append
    if panorama is not None:
        add('<nav class="reader-nav" aria-label="阅读导航"><a href="#product-overview">产品全景</a>'
            '<a href="#target-requirements">目标与要求</a><a href="#business-navigation">能力分组</a>'
            '<a href="#capability-details">能力详情</a><a href="#relationship-check">关系检查</a>'
            '<a href="#global-questions">待确认问题</a><a href="#reading-sources">来源</a></nav>')
        add(panorama_intro(data, panorama, statements))
        add(panorama_requirements(data, panorama, caps, statements, links))
    intake = detail['intake']
    add('<section><h2>阅读目的与范围</h2><p>' + esc(intake['purpose']) + '</p><p>读者：' + esc(intake['audience']) + '；模式：' + esc(intake['mode']) + '；回答状态：' + esc(intake['status']) + '（answered=已回答；assumed=假设；pending=待确认）。</p><h3>假设</h3>' + items(intake['assumptions']) + '</section>')
    add('<section><h2>阅读质量与证据边界</h2><p>错误 ' + str(report['error_count']) + '；提醒 ' + str(report['warning_count']) + '。伴随检查不替代候选包 schema/语义门禁。</p>' + (items([f['code'] + ' · ' + f['subject_id'] + ' · ' + f['message'] for f in findings]) if findings else '<p>未发现伴随结构错误；业务语义仍须独立审查。</p>') + '</section>')
    add(_FULL.readings(data, links=links))
    add(_analysis_reading(data, caps, include_requirements=panorama is None))
    add('<section><h2>查找与筛选</h2><label>全文搜索 <input id="search" type="search" placeholder="能力、行为、证据"></label><label>目标 TP <select id="tp-filter"><option value="">全部目标</option>' + ''.join('<option value="' + esc(p['id']) + '">' + esc(p['label']) + '</option>' for p in profiles) + '</select></label><label>能力 M <select id="m-filter"><option value="">全部能力</option>' + ''.join('<option value="' + esc(k) + '">' + esc(n.get('title', k)) + '</option>' for k, n in sorted(caps.items())) + '</select></label><button id="expand" type="button">展开当前能力</button><p id="filter-count" aria-live="polite"></p></section>')
    tree_insertion = len(out)
    add('<section id="business-navigation"><h2>目标 TP → 分组 Mc → 共享能力 M</h2><p>TP 数 ' + str(len(profiles)) + '；唯一 M/规则数 ' + str(len(caps)) + '。Mc 只分组，不作为覆盖分母；此处不计算覆盖率。</p>')
    if not profiles:
        add('<p class="notice">来源未提供 Target Profile；以下只展示能力与待确认项。</p>')
    elif panorama is not None and '_analysis_projection' not in data:
        add('<p>这里按原树中的要求出处提供导航。具体责任仍需逐条确认。</p>')
    if not model:
        for branch in empty_rule_branches(kym):
            add('<details class="empty-rule" open><summary>' + esc(branch.get('title', branch['id'])) + '（空分支，待确认）</summary><p>来源未提供业务规则条目；保持空分支，不虚构能力或详细内容。</p></details>')
    def render_capability(key, namespace, tps):
        node = caps[key]
        view_key = namespace + '/' + key
        cap = detail['capabilities'].get(key)
        add('<details class="capability" id="' + anchor(view_key) + '" data-m="' + esc(key) + '" data-tps="' + esc(json.dumps(tps, ensure_ascii=False)) + '" data-context="' + esc(namespace) + '" data-definition-sha256="' + capability_identity(data, nodes, records, key) + '"><summary>' + esc(capability_label(caps, key, panorama)) + '</summary><p>分组：' + esc(group_for(key)) + '</p>')
        add(_analysis_alias(data, 'tco_m' if model else 'kym_node', key))
        add(_rule_reading(data, links, capability={'namespace':'tco_m' if model else 'kym_node','id':key}))
        if panorama is not None or '_rule_reading' in data:
            add('<p><a class="return-target" hidden>返回此前入口</a></p>')
        if panorama is not None:
            back = panorama_backlinks(data, panorama, key, statements)
            if back:
                add('<p>所服务的目标与要求 ' + '、'.join(back) + '</p>')
        add(_FULL.readings(data, links=links, select=('model' if model else 'kym', key)))
        add('<p class="local-gaps">本 M：' + esc(capability_gaps(detail, findings, key)) + '</p>')
        if model:
            add(ecq_capability(data, key, links, tps=tps))
        if model:
            add('<dl><dt>Topic（主题）</dt><dd>' + esc(_FULL.text(node.get('topic', '未提供'))) + '</dd><dt>Scope（范围）</dt><dd>' + ''.join('<h4>' + esc(label) + '</h4>' + items(values) for label, values in scope_sections(node)) + '</dd><dt>Purpose（目的）</dt><dd>' + esc(_FULL.text(node.get('purpose', '未提供'))) + '</dd></dl>')
            for mapping in detail['projections']:
                if key in mapping['tco_node_ids']:
                    add('<p>' + esc(rule_mapping(tree, mapping)) + '</p><details><summary>对应关系详情</summary><p>来源节点 ID：' + esc(mapping['kym_node_id']) + '；关系原值：' + esc(mapping['relation']) + '；说明：' + esc(mapping['rationale']) + '</p></details>')
        else:
            add('<h3>来源业务规则、TSP 子树与支持状态</h3><p><a href="#' + anchor('kym/' + key) + '">查看完整原 KYM 树中的来源规则</a></p>')
        if model:
            add('<details><summary>原 Coverage 状态与字段详情</summary>')
        add('<h3>候选 Coverage 原始状态</h3>')
        note = coverage_note(data, records, key)
        if note:
            add('<p class="notice">' + esc(note) + '</p>')
        record = records.get(key)
        if record:
            fields = [f for f in ['coverage_state', 'evidence_peak_state', 'effective_state', 'claim_state', 'capability_lifecycle_state', 'validation_posture', 'resolution_status', 'claim_ceiling'] if f in record]
            add('<p>仅显示来源提供的状态字段，不补造缺失轴，不合并为单一通过标记。</p><dl>' + ''.join('<dt>' + esc(f) + '</dt><dd>' + esc(record[f]) + '</dd>' for f in fields) + '</dl>')
            if 'scope_coverage' in record or 'missing_scope_items' in record:
                add('<h4>旧版 Scope Coverage（原始候选记录，不转换为 v4 requirement 或迁移状态）</h4><div class="table-scroll"><table><thead><tr><th>Scope 原文</th><th>候选覆盖状态</th><th>原始说明</th></tr></thead><tbody>' + ''.join('<tr><td>' + esc(row['scope']) + '</td><td>' + esc(row['coverage_state']) + '</td><td>' + esc(row['notes']) + '</td></tr>' for row in record.get('scope_coverage', [])) + '</tbody></table></div>')
                add('<h4>旧版 missing_scope_items（原始缺失范围）</h4>' + (items(record['missing_scope_items']) if record.get('missing_scope_items') else '<p>来源记录未列缺失范围；不能据此批准覆盖。</p>'))
        if model:
            add('</details>')
        if not cap:
            add('<p class="notice">详细内容缺失；未评估，不能推导已覆盖。</p></details>')
            return
        add('<h3>输入 Input</h3>' + items(cap['inputs']) + '<h3>流程图与详细步骤</h3>')
        add(_FULL.flow(cap, view_key))
        add('<h3>输出 Output</h3>' + items(cap['outputs']) + '<h3>代表例子</h3>' + items(cap['examples']) + ''.join(diagram_html(d) for d in cap['diagrams']))
        add('<h3>本 M 逐行为判断</h3><p>下方建议先说明最优先的一步；其余待满足条件仍列在状态与证据中。怎样算完成，见每行验收条件。</p>')
        shared, evaluated, states = assessment_context(data, records, key, cap['assessment'])
        if not evaluated:
            add('<p>本次尚未进行逐要求覆盖评估，不能据此认定已覆盖。下表保留各行为的证据、建议与验收条件。</p>')
        for field, values in shared.items():
            for value, label in values.items():
                add('<p><strong>' + esc(label) + '：</strong>' + esc(value) + '</p>')
        add('<div class="table-scroll"><table><thead><tr><th>应证明的行为 / requirement</th><th>已有证据与适用边界</th><th>主要缺口</th><th>最小建议动作 / 验收判据</th></tr></thead><tbody>')
        for row in cap['assessment']:
            refs = ['<a href="' + esc(links[r]) + '">' + esc(r) + '</a>' if r in links else esc(r) for r in row['evidence_refs']]
            mapping = assessment_mapping(row, evaluated, states)
            evidence = shared['evidence_summary'].get(row['evidence_summary'])
            applicability = shared['applicability'].get(row['applicability'])
            add('<tr><td><strong>' + esc(row['behavior']) + '</strong>' + ('<p>' + esc(mapping) + '</p>' if mapping else '') + '</td><td>' + esc('见' + evidence if evidence else row['evidence_summary']) + '<p>适用边界：' + esc('见' + applicability if applicability else row['applicability']) + '</p>' + '<br>'.join(refs) + '</td><td>' + esc(GAPS[row['gap_kind']]) + '</td><td>' + esc(row['next_action']) + '<p>验收：' + esc(row['acceptance']) + '</p></td></tr>')
        add('</tbody></table></div><h3>本 M 业务问题</h3>' + items(cap['questions']) + '</details>')
    for profile in profiles:
        add('<details class="profile" id="' + anchor('tp/' + profile['id']) + '" data-profile="' + esc(profile['id']) + '" open><summary>' + esc(profile['label']) + '</summary><p>' + esc(profile.get('objective', profile.get('description', ''))) + '</p><p>声明上限：' + esc(profile.get('claim_ceiling', '未提供')) + '</p>')
        if model:
            original_profile = next((p for p in model.get('target_profiles', []) if p['id'] == profile['id']), profile)
            add(target_contract(original_profile))
        groups = {}
        for key in membership[profile['id']]:
            groups.setdefault(panorama_group_key(panorama, group_for(key), key), []).append(key)
        for (group_id, label), keys in groups.items():
            add('<details class="mc-group" open><summary>' + esc(label) + '</summary>')
            if panorama is not None and group_id:
                add('<p>分组标识 ' + esc(group_id) + '</p>')
            for key in keys:
                add('<p><a class="capability-link" data-m="' + esc(key) + '" href="#' + anchor('shared/' + key) + '">' + esc(capability_label(caps, key, panorama)) + '</a></p>')
            add('</details>')
        add('<p>同目标其他 M 的缺口见各自条目；全局问题见独立区域。</p></details>')
    add('</section><section id="capability-details"><h2>共享能力 M：唯一说明、流程与证据</h2>')
    for key in capability_order:
        tps = [p['id'] for p in profiles if key in membership[p['id']]]
        if not tps:
            add('<h3>尚未归入目标的能力</h3>')
        render_capability(key, 'shared', tps)
    add('</section>')
    business_content = ''.join(out[tree_insertion:])
    del out[tree_insertion:]
    full_tree = source_tree_html(data, caps, statements, business_content, links)
    # Malformed/legacy trees without Business Rules still expose all capabilities.
    if business_content not in full_tree:
        full_tree += business_content
    add('<section><h2>完整原 KYM 树与来源业务规则</h2>' + full_tree)
    add('</section><section id="global-questions"><h2>全局问题（不归入任一 TP/M）</h2>' + items(detail['global_questions'] + [q['summary'] for q in kym.get('unresolved_questions', []) if q.get('status') == 'open']) + '</section><section><h2>建议目标切片（候选，未写入 canonical TP）</h2>')
    for p in intake['proposed_profiles']:
        add('<article><h3>' + esc(p['label']) + '</h3><p>' + esc(p.get('objective', p.get('description', '目标结果待确认'))) + '</p><p>推荐理由：' + esc(p['rationale']) + '</p></article>')
    if '_ecq' in data:
        add('</section><section class="ecq-overview">' + ecq_overview(data, links))
    add('</section>')
    if panorama is not None:
        add(panorama_relationships(data, panorama, caps, statements))
    add(_rule_reading(data, links))
    add('<section id="reading-sources"><h2>来源与模板摘要</h2><p>' + esc(VERSION) + '；模板摘要：' + esc(report['template_sha256']) + '</p><ul>')
    for key, binding in detail['bindings'].items():
        add('<li><a href="' + esc(links[binding['path']]) + '">' + esc(key + ': ' + binding['path']) + '</a> · sha256:' + esc(binding['sha256']) + '</li>')
    add('</ul><p>详细伴随：<a href="' + esc(links[('generated', 'detail')]) + '">reader-detail.json</a>；检查：<a href="' + esc(links[('generated', 'report')]) + '">reader-report.json</a>。</p></section></main><script>' + js + '</script></body></html>')
    return ''.join(out)


def _analysis_engine():
    try:
        from kym_tco import analysis_transport as engine
        from kym_tco import revision_relations
        from importlib import resources
    except ImportError as exc:
        raise ValueError('ANALYSIS_ENGINE_REQUIRED: 需要匹配candidate工具环境，不使用旧正式引擎兜底') from exc
    copies = [
        (SKILL/'scripts/revision_relations.py', Path(revision_relations.__file__).read_bytes()),
        (SKILL/'references/revision-relations.schema.json', resources.files('kym_tco.schemas').joinpath('revision_relations_v1.schema.json').read_bytes()),
        (SKILL/'references/analysis-input-index.schema.json', resources.files('kym_tco.schemas').joinpath('analysis_input_index_v1.schema.json').read_bytes()),
        (SKILL/'references/analysis-output-binding.schema.json', resources.files('kym_tco.schemas').joinpath('analysis_output_binding_v1.schema.json').read_bytes()),
        (SKILL/'references/reader-analysis-index.schema.json', resources.files('kym_tco.schemas').joinpath('reader_analysis_index_v1.schema.json').read_bytes())]
    for path, original in copies:
        if not path.is_file() or path.read_bytes() != original:
            raise ValueError('ANALYSIS_ENGINE_IDENTITY: Skill与candidate源码/schema必须同字节：' + path.name)
    return engine


def _analysis_main(args):
    import tempfile
    import shutil
    import io
    import contextlib
    from dataclasses import replace
    import stat
    workspace = args.workspace.resolve()
    stage = None
    directory_identity = None
    published = False
    target = None
    def owned(path):
        if path is None or directory_identity is None:
            return False
        try:
            info = path.lstat()
        except OSError:
            return False
        return stat.S_ISDIR(info.st_mode) and (info.st_dev,info.st_ino)==directory_identity
    def require_owned(path):
        if not owned(path):
            raise ValueError('ANALYSIS_READER_STAGE_OWNERSHIP: 本次目录身份已变化，保全替代目录')
    try:
        engine = _analysis_engine()
        bundle = engine.load_reader_bundle(workspace, None, args.analysis_index)
        analyzed = engine.audit_bundle(bundle)
        if analyzed.report['error_count'] or analyzed.relations_projection is None:
            raise ValueError('ANALYSIS_READER_AUDIT_BLOCKED: 同源分析存在error')
        roles = {item.role: item for item in bundle.components}
        index_path = (workspace / args.analysis_index).resolve()
        index = read_json(index_path, bundle.index.raw)
        product_root = workspace / '.kym-tco' / bundle.product_id
        manifest = roles['package-manifest']
        package_manifest_path = ((workspace if manifest.path_scope == 'workspace' else product_root) / manifest.relative_path).resolve()
        package_root = package_manifest_path.parent
        def original_path(snapshot):
            roots = {'workspace':workspace, 'product_root':product_root,
                'reader_input':index_path.parent, 'package_dir':package_root}
            return (roots[snapshot.path_scope] / snapshot.relative_path).resolve()
        if local_path(workspace, args.kym) != original_path(roles['reader-kym']) or local_path(workspace,args.detail) != original_path(roles['reader-detail']):
            raise ValueError('ANALYSIS_READER_ARGUMENT_MISMATCH: kym/detail不是索引实际绑定')
        detail = read_json(Path('detail'), roles['reader-detail'].raw)
        explicit_payloads = {}
        for key in ('model','coverage','ecq'):
            value = getattr(args,key,None)
            if value:
                path = local_path(workspace,value)
                relative = path.relative_to(workspace).as_posix()
                lowered = [part.lower() for part in Path(relative).parts]
                if {'.git','approval','approvals','receipt','receipts','authorization','authorizations'} & set(lowered) or (lowered and lowered[0]=='dashboard') or lowered[:2]==['kb','data']:
                    raise ValueError('ANALYSIS_READ_FORBIDDEN: '+relative)
                explicit_payloads[relative] = path.read_bytes()
        if 'model' in roles:
            if not args.model or digest(explicit_payloads[Path(args.model).as_posix()]) != roles['model'].sha256:
                raise ValueError('ANALYSIS_READER_MODEL_BINDING')
        elif args.model:
            raise ValueError('ANALYSIS_MODEL_REQUIRED: 索引未提供model')
        if args.command == 'render':
            if args.output_dir is None:
                raise ValueError('render必须提供output-dir')
            target = (workspace / args.output_dir).resolve()
            lexical_target = workspace / args.output_dir
            if lexical_target.is_symlink() or lexical_target.exists() or target.exists():
                raise ValueError('ANALYSIS_READER_TARGET_EXISTS: 目标必须不存在，禁止覆盖空目录或链接')
            target.parent.mkdir(parents=True,exist_ok=True)
            stage = Path(tempfile.mkdtemp(prefix='.'+target.name+'.',suffix='.staging',dir=target.parent))
            directory_identity = (stage.stat().st_dev,stage.stat().st_ino)
        with tempfile.TemporaryDirectory(prefix='kym-analysis-reader-view-') as temporary:
            view = Path(temporary)
            def put(relative,payload):
                destination = view / relative
                destination.parent.mkdir(parents=True,exist_ok=True)
                if destination.exists() and destination.read_bytes()!=payload:
                    raise ValueError('ANALYSIS_CAPTURE_VIEW_CONFLICT: '+str(relative))
                destination.write_bytes(payload)
            metadata = read_json(Path('context'),bundle.audit_context_raw)
            for role,ref in metadata['role_refs'].items():
                relative = ref['path'] if ref['path_scope']=='workspace' else '.kym-tco/'+bundle.product_id+'/'+ref['path']
                put(relative,roles[role].raw)
            # 当前阅读输入与原分析原件分别落位，原件不被改写。
            put(args.kym,roles['reader-kym'].raw)
            put(args.detail,roles['reader-detail'].raw)
            for relative,payload in explicit_payloads.items():
                put(relative,payload)
            argv = [args.command,'--workspace',str(view),'--kym',args.kym,'--detail',args.detail,'--require-full']
            for key in ('model','coverage','ecq'):
                value=getattr(args,key,None)
                if value: argv.extend(['--'+key,value])
            if stage is not None: argv.extend(['--output-dir',str(stage)])
            captured = io.StringIO()
            state = {'bundle':bundle,'audit':analyzed}
            if stage is not None: require_owned(stage)
            with contextlib.redirect_stdout(captured):
                code = main(argv,_analysis_state=state)
            report = json.loads(captured.getvalue())
        if stage is not None: require_owned(stage)
        if code or report['error_count'] or not report.get('full_detail_checked'):
            if owned(stage): shutil.rmtree(stage)
            stage=None
            print(json.dumps(report,ensure_ascii=False,indent=2))
            return code or 1
        from kym_tco.kym_package import _publish_directory_no_replace
        outer = {'schema':'kym_tco.analysis_outer_validation.v1','phase':'reader-input','candidate_only':True,
            'detail_validation':{'performed':True,'error_count':report['error_count'],'full_detail_checked':report['full_detail_checked'],
                'normalized_kym_sha256':roles['reader-kym'].sha256,'detail_sha256':roles['reader-detail'].sha256,
                'authority':'reader.py '+args.command+' --analysis-index --require-full'},
            'output_binding_validation':{'performed':True,'output_binding_sha256':roles['output-binding'].sha256,
                'package_manifest_sha256':roles['package-manifest'].sha256,'authority':'analysis_transport.load_reader_bundle'},
            'pure_check_scope':analyzed.report['check_scope'],'semantic_review':'not_observed',
            'claim_ceiling':'实际结构/绑定检查，不创建语义或业务批准'}
        if stage is not None:
            require_owned(stage)
            required = ('reader.html','reader.md','reader-report.json','sources/reader-detail.json')
            for relative in required:
                path=stage/relative
                if path.is_symlink() or not path.is_file():
                    raise ValueError('ANALYSIS_READER_OUTPUT_MISSING: '+relative)
            if read_json(stage/'reader-report.json') != report or (stage/'sources/reader-detail.json').read_bytes()!=roles['reader-detail'].raw:
                raise ValueError('ANALYSIS_READER_OUTPUT_BINDING')
            if any(path.is_symlink() for path in stage.rglob('*')):
                raise ValueError('ANALYSIS_READER_OUTPUT_SYMLINK')
            require_owned(stage)
            payload=(json.dumps(outer,ensure_ascii=False,sort_keys=True,indent=2)+'\n').encode()
            (stage/'analysis-outer-validation.json').write_bytes(payload)
            manifest={'schema':'kym_tco.analysis_reader_manifest.v1','candidate_only':True,
                'analysis_set_id':bundle.analysis_set_id,'input_identity':engine.analysis_identity(bundle),
                'package_manifest_sha256':roles['package-manifest'].sha256,'detail_sha256':roles['reader-detail'].sha256,
                'files':[{'path':p.relative_to(stage).as_posix(),'byte_sha256':digest(p.read_bytes())} for p in sorted(stage.rglob('*')) if p.is_file()],
                'semantic_review':'not_observed'}
            encoded=(json.dumps(manifest,ensure_ascii=False,sort_keys=True,indent=2)+'\n').encode()
            require_owned(stage)
            (stage/'analysis-reader-manifest.json').write_bytes(encoded)
            (stage/'analysis-reader-manifest.sha256').write_text(digest(encoded)+'\n')
            for row in manifest['files']:
                if digest((stage/row['path']).read_bytes())!=row['byte_sha256']:
                    raise ValueError('ANALYSIS_READER_STAGING_READBACK')
            require_owned(stage)
            _publish_directory_no_replace(stage,target)
            published=True
            require_owned(target)
            if (target/'analysis-reader-manifest.json').read_bytes()!=encoded:
                raise ValueError('ANALYSIS_READER_PUBLISH_READBACK')
            for row in manifest['files']:
                require_owned(target)
                path=target/row['path']
                if path.is_symlink() or digest(path.read_bytes())!=row['byte_sha256']:
                    raise ValueError('ANALYSIS_READER_PUBLISH_READBACK')
            require_owned(target)
            stage=None
        print(json.dumps(report,ensure_ascii=False,indent=2))
        return 0
    except Exception as exc:
        if owned(stage):
            shutil.rmtree(stage)
        if published and owned(target):
            shutil.rmtree(target)
        message=str(exc).replace(str(workspace),'[workspace]').replace(str(SKILL),'[skill]')
        print(json.dumps({'candidate_only':True,'error_count':1,'findings':[{'code':'ANALYSIS_READER_INPUT_ERROR','severity':'error','message':message}],
            'authority_note':'新分析阅读失败关闭，不回退旧模式，不创建接受态。'},ensure_ascii=False,indent=2))
        return 2


def main(argv=None, *, _analysis_state=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=['validate', 'render'])
    parser.add_argument('--workspace', type=Path, required=True)
    parser.add_argument('--kym', required=True, help='工作区相对路径')
    parser.add_argument('--model', help='省略为仅 KYM；提供则为 TCO')
    parser.add_argument('--coverage')
    parser.add_argument('--ecq', help='可选 ECQ assessment；工作区相对路径，需当前 Skill 随包引擎')
    parser.add_argument('--detail', required=True)
    parser.add_argument('--analysis-index', type=Path, help='显式读取同源分析包，不自动发现')
    parser.add_argument('--output-dir', type=Path)
    parser.add_argument('--require-full', action='store_true', help='要求完整阅读 profile 和全量结构门禁')
    args = parser.parse_args(argv)
    if args.analysis_index is not None and _analysis_state is None:
        return _analysis_main(args)
    try:
        workspace, paths, data = load_inputs(args)
        if _analysis_state is not None:
            data['_analysis_projection'] = read_json(Path('projection'),_analysis_state['audit'].relations_projection.raw)
            data['_analysis_registry'] = read_json(Path('registry'),dict(_analysis_state['audit'].relations_context.input_raws)['registry'])
            bundle_audit = _analysis_state['audit']
            if _analysis_state['bundle'].mode == 'relations-and-rules':
                if bundle_audit.rule_projection is None:
                    raise ValueError('ANALYSIS_RULE_PROJECTION_REQUIRED')
                rule_engine = _analysis_engine()._rule_assets()[0]
                if not isinstance(bundle_audit.rule_projection, rule_engine.ProjectionSnapshot):
                    raise ValueError('ANALYSIS_RULE_ENGINE_IDENTITY')
                data['_rule_reading'] = (rule_engine, bundle_audit.rule_projection)
        if args.ecq:
            load_ecq(workspace, paths, data, args.ecq)
        data['_require_full'] = args.require_full
        audited = audit(workspace, paths, data)
        if 'model' not in data:
            data['_panorama'] = panorama_data(data, audited[2], audited[6])
        if '_rule_reading' in data:
            actual = {(row['namespace'], row['id']) for row in json.loads(data['_rule_reading'][1].raw)['capabilities']}
            expected = {('tco_m' if 'model' in data else 'kym_node', key) for key in audited[2]}
            if actual != expected:
                raise ValueError('ANALYSIS_ACTUAL_CAPABILITY_MISMATCH: trace与实际reader能力盘点不一致')
        findings = audited[0]
        evidence_bytes = {ref: path.read_bytes() for ref, path in audited[3].items()}
        assets = [SKILL / 'assets/reader.css', SKILL / 'assets/reader.js', Path(__file__).resolve(), SKILL / 'scripts/reader_full.py', SKILL / 'references/reader-detail.schema.json']
        rule_assets = b''
        if '_rule_reading' in data:
            _, rule_code, rule_schema = _analysis_engine()._rule_assets()
            rule_assets = rule_code + rule_schema
        report = {'schema': 'kym_tco.reader_report.v1', 'candidate_only': True, 'reader_version': VERSION,
                  'template_sha256': digest(b''.join(p.read_bytes() for p in assets) + rule_assets),
                  'error_count': sum(f['severity'] == 'error' for f in findings),
                  'warning_count': sum(f['severity'] == 'warning' for f in findings), 'findings': findings,
                  'input_sha256': {k: digest(payload) for k, payload in data['_input_bytes'].items()},
                  'evidence_sha256': {k: digest(payload) for k, payload in evidence_bytes.items()},
                  'authority_note': '伴随检查不替代候选包验证，不创建批准、覆盖接受态或运行保证。'}
        if '_ecq' in data:
            report['ecq'] = {'schema': data['_ecq']['schema'], 'snapshot_id': data['_ecq']['snapshot_id'], 'cutoff': data['_ecq']['cutoff'], 'scope': data['_ecq']['scope'], 'bindings': data['_ecq']['bindings']}
        report['reading_profile'] = data['detail'].get('reading_profile', 'legacy')
        report['full_detail_checked'] = data['detail'].get('reading_profile') == _FULL.PROFILE and not report['error_count']
        report['semantic_review'] = 'not_observed'
        if args.command == 'render':
            if report['error_count'] and (args.require_full or data['detail'].get('reading_profile') == _FULL.PROFILE):
                print(json.dumps(report, ensure_ascii=False, indent=2))
                return 1
            if args.output_dir is None:
                raise ValueError('render 必须提供 --output-dir')
            output = (workspace / args.output_dir).resolve()
            if output.exists() and (not output.is_dir() or any(output.iterdir())):
                raise ValueError('输出目录必须不存在或为空，避免覆盖既有内容')
            if any(p == output or output in p.parents for p in paths.values()):
                raise ValueError('输出目录不得包含输入来源')
            if any(f['code'] == 'UNSAFE_LINK' for f in findings):
                raise ValueError('发现不安全证据链接，拒绝渲染')
            links, copies, source_key_bytes = {}, {}, {}
            def add_source(key, rel, payload, name):
                if rel in copies and copies[rel] != payload:
                    raise ValueError('来源复制路径冲突：' + rel)
                copies[rel] = payload
                text = source_text(payload, name)
                if text is None:
                    link = quote(rel, safe='/')
                else:
                    reader_rel = 'readable/' + digest(rel.encode('utf-8')) + '.html'
                    copies[reader_rel] = source_page(name, text, '../' + quote(rel, safe='/'), payload).encode('utf-8-sig')
                    link = quote(reader_rel, safe='/')
                if '_rule_reading' in data and isinstance(key, str) and key in links:
                    if source_key_bytes[key] != payload:
                        raise ValueError('ANALYSIS_SOURCE_LINK_CONFLICT: 来源key不能覆盖不同原字节')
                    return
                source_key_bytes[key] = payload
                links[key] = link
            for key, binding in data['detail']['bindings'].items():
                rel = 'sources/inputs/' + binding['path']
                if paths[key].suffix.lower() in {'.html', '.htm', '.svg', '.js', '.xml', '.xhtml'}:
                    rel += '.txt'
                add_source(binding['path'], rel, data['_input_bytes'][key], binding['path'])
            for ref, path in audited[3].items():
                base, separator, fragment = ref.partition('#')
                rel = 'sources/evidence/' + base
                if path.suffix.lower() in {'.html', '.htm', '.svg', '.js', '.xml', '.xhtml'}:
                    rel += '.txt'
                add_source(base, rel, evidence_bytes[ref], base)
                if separator:
                    links[ref] = links[base] + '#' + fragment
            add_source(('generated', 'detail'), 'sources/reader-detail.json', data['_input_bytes']['detail'], 'reader-detail.json')
            source_captures = None
            if _analysis_state is not None:
                source_captures = {}
                bundle = _analysis_state['bundle']
                roles = {row.role: row for row in bundle.components}
                metadata = json.loads(bundle.audit_context_raw)
                for role, original in metadata['role_refs'].items():
                    snapshot = roles[role]
                    relative = original['path'] if original['path_scope'] == 'workspace' else '.kym-tco/' + bundle.product_id + '/' + original['path']
                    prefix = '.kym-tco/' + bundle.product_id + '/'
                    if relative.startswith(prefix) and relative[len(prefix):].startswith('sources/'):
                        source_captures[relative[len(prefix):]] = snapshot.raw
                    if '_rule_reading' not in data:
                        continue
                    # 路径已经由capture校验；用捕获原字节生成惰性文本页，绝不重读原路径。
                    rel = 'sources/analysis/' + digest(relative.encode()) + '.txt'
                    add_source(relative, rel, snapshot.raw, relative)
                    if snapshot.relative_path != relative:
                        add_source(snapshot.relative_path, rel, snapshot.raw, relative)
            if 'model' not in data:
                for manifest, snapshot in kym_source_snapshots(data, workspace, source_captures):
                    key = ('kym_source', manifest['source_id'])
                    rel = 'sources/kym/' + digest(manifest['source_id'].encode()) + '.txt'
                    label = manifest.get('original_name', manifest['source_id'])
                    add_source(key, rel, snapshot, label)
                    links[key] = (links[key], label)
            if '_ecq' in data:
                for (base, value), payload in data['_ecq_bytes'].items():
                    root = workspace if base == 'workspace' else SKILL
                    if local_path(root, value).read_bytes() != payload:
                        raise ValueError('ECQ 来源在复制前漂移：' + base + '/' + value)
                    rel = 'sources/ecq/' + base + '/' + value
                    if Path(value).suffix.lower() in {'.html', '.htm', '.svg', '.js', '.xml', '.xhtml'}:
                        rel += '.txt'
                    add_source(('ecq', base, value), rel, payload, base + '/' + value)
                projection_bytes = (json.dumps(data['_ecq'], ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False) + '\n').encode('utf-8')
                add_source(('generated', 'ecq'), 'sources/ecq-projection.json', projection_bytes, 'ecq-projection.json')
            report_bytes = (json.dumps(report, ensure_ascii=False, indent=2) + '\n').encode('utf-8')
            add_source(('generated', 'report'), 'reader-report.json', report_bytes, 'reader-report.json')
            page = render_page(data, report, audited, links)
            report.update(verify_reader_page(page, data, audited[2]))
            # Rebuild report after output conservation; it remains a structural gate only.
            markdown = markdown_page(data, report, audited, links)
            report['markdown_conservation'] = verify_reader_page(markdown, data, audited[2], markdown=True)
            copies.pop('reader-report.json')
            add_source(('generated', 'report'), 'reader-report.json', (json.dumps(report, ensure_ascii=False, indent=2) + '\n').encode('utf-8'), 'reader-report.json')
            views = [(key, 'shared') for key in sorted(audited[2])]
            for key, namespace in views:
                cap = data['detail']['capabilities'].get(key)
                if cap:
                    view = namespace + '/' + key
                    copies['diagrams/' + anchor(view) + '.svg'] = _FULL.graph(cap, view, '../reader.html').encode('utf-8')
            output.mkdir(parents=True, exist_ok=True)
            for rel, payload in copies.items():
                target = output / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(payload)
            (output / 'reader.html').write_text(page, encoding='utf-8-sig')
            (output / 'reader.md').write_text(markdown, encoding='utf-8')
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 1 if report['error_count'] else 0
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError) as exc:
        message = str(exc).replace(str(args.workspace.resolve()), '[workspace]').replace(str(SKILL), '[skill]')
        print(json.dumps({'candidate_only': True, 'error_count': 1, 'findings': [{'code': getattr(exc, 'code', 'READER_INPUT_ERROR'), 'severity': 'error', 'message': message}], 'authority_note': '输入错误不创建接受态。'}, ensure_ascii=False, indent=2))
        return 2


if __name__ == '__main__':
    sys.exit(main())
