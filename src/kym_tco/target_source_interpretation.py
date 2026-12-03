"""内部 Target 来源解释通道：确定性绑定，不认证 actor，不创建批准。

adopt_host_review 是 trusted-host API。调用宿主必须已经实际观察独立
review lane，并从其交付采纳 expected_review_sha256；本模块不由普通
JSON、actor 字符串或 CLI 自动建立这种前提，也不抵御控制 Python 的宿主。
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .common import ContractError, digest_bytes, digest_value, load_json, project_root, resolved_within
from .validation import validate_document

CONTROL_SCHEMAS = frozenset({'kym_tco.target_source_interpretation.v1', 'kym_tco.target_source_review.v1'})
_SEAL = object()


def is_control_source(text: str) -> bool:
    """Recognize decoded reserved types; retain raw checks for damaged JSON.

    Inspect every object pair before duplicate keys collapse, and also inspect
    nested JSON objects or JSON encoded inside strings. Encoding cannot turn
    recognizable control evidence into ordinary primary source text.
    """
    marker=re.compile(r'"schema"\s*:\s*"kym_tco\.target_source_(?:interpretation|review)\.v1(?:"|(?=\s|[,}]|$))')
    pending=[text];seen=set()
    while pending:
        raw=pending.pop()
        if raw in seen:continue
        seen.add(raw);reserved=False
        def pairs(items):
            nonlocal reserved
            for key,value in items:
                if key=='schema' and isinstance(value,str) and value in CONTROL_SCHEMAS:
                    reserved=True
            return dict(items)
        try:
            decoded=json.loads(raw.lstrip('\ufeff'),object_pairs_hook=pairs)
        except (ValueError,UnicodeError):
            if marker.search(raw):return True
            continue
        except RecursionError:
            # Unverifiably deep structured input cannot become raw authority.
            return True
        if reserved:return True
        values=[decoded]
        while values:
            value=values.pop()
            if isinstance(value,dict):values.extend(value.values())
            elif isinstance(value,list):values.extend(value)
            elif isinstance(value,str) and value.lstrip().startswith(('{','[','"')):
                pending.append(value)
    return False


def subject_digest(candidate: dict[str, Any]) -> str:
    return digest_value({'schema': 'kym_tco.target_source_subject.v1', 'candidate': {
        key: value for key, value in candidate.items() if key not in {'revision', 'created_at'}
    }})


def _allowed(path: Path, workspace: Path, *, reports: Path | None = None) -> Path:
    path = path.resolve(); workspace = workspace.resolve()
    try:
        relative = path.relative_to(workspace)
    except ValueError as exc:
        raise ContractError('Target context 输入必须位于 workspace 内') from exc
    lowered = [part.lower() for part in relative.parts]
    forbidden = {'approval','approvals','receipt','receipts','authorization','authorizations','.git'}
    if forbidden.intersection(lowered) or (lowered and lowered[0]=='dashboard') or lowered[:2]==['kb','data']:
        raise ContractError('Target context 禁止读取批准/receipt或治理真源')
    if reports is not None and reports.resolve() not in path.parents:
        raise ContractError('Target control sidecar/host evidence 必须位于本产品 reports/**')
    return path


def _input(path: Path, workspace: Path, *, reports: Path | None = None) -> Path:
    # Relative API inputs use the workspace, never the caller's cwd.
    if '..' in path.parts:
        raise ContractError('Target context 输入拒绝父目录路径')
    return _allowed(path if path.is_absolute() else workspace/path, workspace, reports=reports)


def _strict_json(raw: bytes) -> dict[str, Any]:
    def pairs(items):
        out={}
        for key,value in items:
            if key in out: raise ContractError('Target control JSON 存在重复字段：'+key)
            out[key]=value
        return out
    def constant(value): raise ContractError('Target control JSON 非有限值：'+value)
    try:
        result=json.loads(raw.decode('utf-8'), object_pairs_hook=pairs, parse_constant=constant)
    except (ValueError, UnicodeError) as exc:
        raise ContractError('Target control JSON 无效：'+str(exc)) from exc
    if not isinstance(result,dict): raise ContractError('Target control JSON 必须是对象')
    return result


def _inventory(workspace: Path, product_id: str, candidate: dict[str, Any]):
    from .kym_ops import _source_turns, source_closure_digest
    root=project_root(workspace,product_id)
    inventory={}
    for ref in candidate.get('source_manifest_refs',[]):
        manifest_path=_allowed(resolved_within(root,ref,'source manifest'),workspace)
        manifest_raw=manifest_path.read_bytes(); manifest=load_json(manifest_path)
        snapshot=_allowed(resolved_within(root,manifest['snapshot_ref'],'source snapshot'),workspace)
        for chunk in manifest.get('chunks',[]):
            _allowed(resolved_within(root,chunk['ref'],'source chunk'),workspace)
        raw=snapshot.read_bytes();text=raw.decode('utf-8');lines=text.splitlines()
        if manifest['digest']!=digest_bytes(raw): raise ContractError('Target source snapshot digest 漂移')
        if manifest['turns']!=_source_turns(lines): raise ContractError('Target source role/turn 与原文不符')
        sid=manifest['source_id']
        if sid in inventory: raise ContractError('Target context 重复 source_id')
        inventory[sid]=(manifest,lines,{'source_id':sid,'manifest_ref':ref,'manifest_digest':digest_bytes(manifest_raw),'snapshot_digest':digest_bytes(raw),'full_range':{'start_line':1,'end_line':len(lines)}},is_control_source(text))
    # Existing closure algorithm validates ALL original sources and chunks.
    closure=source_closure_digest(candidate,root)
    return inventory,closure


def source_context_bindings(workspace: Path, product_id: str, candidate_path: Path) -> dict[str, Any]:
    """只生成完整性输入，绝不生成解释、review 或 authority。"""
    workspace=workspace.resolve();path=_input(candidate_path,workspace)
    candidate=load_json(path);inventory,closure=_inventory(workspace,product_id,candidate)
    return {'subject_digest':subject_digest(candidate),'source_closure_digest':closure,
            'context_sources':[row[2] for row in inventory.values() if not row[3]]}


def _span(span: dict[str,Any], inventory, covered: set[str], *, whole_turn=False, role=None):
    sid=span['source_id']
    if sid not in covered or sid not in inventory or inventory[sid][3]:
        raise ContractError('Target span 不指向已核完整原始上下文')
    manifest,lines,_,_=inventory[sid]
    turn=next((t for t in manifest['turns'] if t['id']==span['turn_id']),None)
    start,end=span['start_line'],span['end_line']
    if turn is None or not (turn['start_line']<=start<=end<=turn['end_line']):
        raise ContractError('Target span/turn 范围错误')
    if whole_turn and (start,end)!=(turn['start_line'],turn['end_line']):
        raise ContractError('Target proposal/confirmation 必须覆盖完整 turn')
    if role and turn['speaker'] not in role: raise ContractError('Target proposal/confirmation 角色错误')
    if '\n'.join(lines[start-1:end])!=span['quote']: raise ContractError('Target span quote 与原文不符')


def _base_identity(workspace: Path, product_id: str, candidate: dict[str,Any]) -> str | None:
    revision=candidate.get('base_revision')
    if revision is None:return None
    root=project_root(workspace,product_id)
    path=_allowed(root/'kym/revisions'/f'kym-{revision}.json',workspace)
    base=load_json(path);validate_document('kym',base)
    if base['revision']!=revision or base['product_id']!=product_id:
        raise ContractError('Target context canonical base 身份错误')
    return digest_bytes(path.read_bytes())


def _records(workspace: Path, product_id: str, candidate: dict[str,Any], interpretation: dict[str,Any], review: dict[str,Any], interpretation_raw: bytes):
    validate_document('target_source_interpretation',interpretation)
    validate_document('target_source_review',review)
    inventory,closure=_inventory(workspace,product_id,candidate)
    subject=subject_digest(candidate)
    for record in [interpretation,review]:
        if (record['product_id'],record['subject_digest'],record['source_closure_digest'])!=(product_id,subject,closure):
            raise ContractError('Target context subject/product/source closure 漂移')
    if review['interpretation_digest']!=digest_bytes(interpretation_raw):
        raise ContractError('Target review 的 interpretation 原字节摘要不符')
    covered=set()
    for source in interpretation['context_sources']:
        sid=source['source_id']
        if sid in covered or sid not in inventory or inventory[sid][3] or source!=inventory[sid][2]:
            raise ContractError('Target context manifest/snapshot/full-range 绑定错误')
        covered.add(sid)
    expected_ranges=[{'source_id':sid,**inventory[sid][2]['full_range']} for sid in covered]
    if sorted(review['read_ranges'],key=lambda x:x['source_id'])!=sorted(expected_ranges,key=lambda x:x['source_id']):
        raise ContractError('Target review 未完整读取上下文原文或重复范围')
    proposal=interpretation['proposal'];confirmation=interpretation['confirmation']
    _span(proposal,inventory,covered,whole_turn=True,role={'assistant','chatgpt'})
    _span(confirmation,inventory,covered,whole_turn=True,role={'user'})
    if proposal['source_id']!=confirmation['source_id'] or proposal['end_line']>=confirmation['start_line']:
        raise ContractError('Target proposal/confirmation 必须同源且提案在确认前')
    profiles={p['id']:p for p in candidate.get('target_profiles',[])}
    targets={row['profile']['id']:row for row in interpretation['targets']}
    results={row['profile_id']:row for row in review['results']}
    if len(targets)!=len(interpretation['targets']) or len(results)!=len(review['results']) or set(targets)!=set(profiles) or set(results)!=set(profiles):
        raise ContractError('Target control 逐profile重复/遗漏或多余')
    statements={s['id']:s for s in candidate['statements']}
    for sid,row in targets.items():
        if row['profile']!=profiles[sid]:raise ContractError('Target control 完整六字段与candidate不符')
        for source_ref in row['source_refs']+results[sid]['source_refs']:_span(source_ref,inventory,covered)
        for requirement in profiles[sid]['requirement_refs']:
            statement=statements.get(requirement)
            if not statement or not statement.get('source_refs') or any(ref['source_id'] not in covered or inventory[ref['source_id']][3] for ref in statement['source_refs']):
                raise ContractError('Target requirement primary来源不在已核原文范围')
    for limit in interpretation['limits']:
        for ref in limit['source_refs']:_span(ref,inventory,covered)
    if review['open_blockers'] or any(row['disposition']=='unresolved' for row in interpretation['limits']):
        return frozenset()
    return frozenset(key for key in profiles if targets[key]['disposition']=='adopted' and results[key]['status']=='supported')


@dataclass(frozen=True,init=False)
class ReviewContext:
    """仅 trusted-host 采纳函数构造；内容不可变，后续每次消费重新核原字节。"""
    workspace: str
    product_id: str
    interpretation_path: str
    review_path: str
    host_evidence_ref: str
    interpretation_raw: bytes
    review_raw: bytes
    host_evidence_digest: str
    bound_subject: str
    bound_base: str | None
    _seal: object

    def __init__(self,*args,**kwargs):
        raise ContractError('ReviewContext 只能由显式 trusted-host adopt_host_review 建立')


def adopt_host_review(workspace: Path, product_id: str, candidate_path: Path, interpretation_path: Path, review_path: Path, *, expected_review_sha256: str, host_evidence_ref: str) -> ReviewContext:
    """Trusted caller 已观察真实独立lane，并从该交付采纳expected digest。

    expected digest 固定输入身份，不认证 actor、不授人类批准。普通调用者
    不应把自写 JSON/不同 actor 名字当成满足本函数的宿主前提。
    """
    workspace=workspace.resolve();root=project_root(workspace,product_id);reports=root/'reports'
    candidate=load_json(_input(candidate_path,workspace))
    ip=_input(interpretation_path,workspace,reports=reports);rp=_input(review_path,workspace,reports=reports)
    hp=_input(Path(host_evidence_ref),workspace,reports=reports)
    ir=ip.read_bytes();rr=rp.read_bytes();hr=hp.read_bytes()
    if ip==rp or hp in {ip,rp} or not hr.strip():raise ContractError('Target context 需要独立的非空host evidence引用')
    if expected_review_sha256!=digest_bytes(rr):raise ContractError('Target review 与宿主采纳的expected review sha256不符')
    interpretation=_strict_json(ir);review=_strict_json(rr)
    if review.get('host_evidence_ref')!=host_evidence_ref:raise ContractError('Target review host evidence引用不符')
    _records(workspace,product_id,candidate,interpretation,review,ir)
    context=object.__new__(ReviewContext)
    values={'workspace':str(workspace),'product_id':product_id,'interpretation_path':str(ip),'review_path':str(rp),'host_evidence_ref':host_evidence_ref,'interpretation_raw':ir,'review_raw':rr,'host_evidence_digest':digest_bytes(hr),'bound_subject':subject_digest(candidate),'bound_base':_base_identity(workspace,product_id,candidate),'_seal':_SEAL}
    for key,value in values.items():object.__setattr__(context,key,value)
    return context


def verified_profile_ids(context: ReviewContext, workspace: Path, product_id: str, candidate: dict[str,Any]) -> frozenset[str]:
    if not isinstance(context,ReviewContext) or getattr(context,'_seal',None) is not _SEAL:
        raise ContractError('Target context 必须是宿主显式采纳的内部ReviewContext，普通JSON无效')
    workspace=workspace.resolve();reports=project_root(workspace,product_id)/'reports'
    if context.workspace!=str(workspace) or context.product_id!=product_id or subject_digest(candidate)!=context.bound_subject:
        raise ContractError('Target context workspace/product/subject 漂移')
    if _base_identity(workspace,product_id,candidate)!=context.bound_base:raise ContractError('Target context canonical base 漂移')
    ir=_input(Path(context.interpretation_path),workspace,reports=reports).read_bytes()
    rr=_input(Path(context.review_path),workspace,reports=reports).read_bytes()
    hr=_input(Path(context.host_evidence_ref),workspace,reports=reports).read_bytes()
    if ir!=context.interpretation_raw or rr!=context.review_raw or digest_bytes(hr)!=context.host_evidence_digest:
        raise ContractError('Target context interpretation/review/host evidence 原字节漂移')
    return _records(workspace,product_id,candidate,_strict_json(ir),_strict_json(rr),ir)


def package_evidence(context: ReviewContext, workspace: Path, product_id: str, candidate: dict[str,Any]) -> dict[str,bytes]:
    verified_profile_ids(context,workspace,product_id,candidate)
    notice={'schema':'kym_tco.target_source_input_trust.v1','integrity_checked':True,
            'semantic_interpretation':'supplied_by_host_workflow','identity':'not_authenticated_by_cli',
            'expected_review_digest':digest_bytes(context.review_raw),'host_evidence_ref':context.host_evidence_ref,
            'host_evidence_digest':context.host_evidence_digest,'state_effect':'observation_only','claim_ceiling':'candidate_not_approved'}
    return {'target-source-interpretation.json':context.interpretation_raw,'target-source-review.json':context.review_raw,
            'target-source-input-trust.json':(json.dumps(notice,ensure_ascii=False,indent=2)+'\n').encode('utf-8')}
