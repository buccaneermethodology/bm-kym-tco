#!/usr/bin/env python3
"""便携内部宿主入口；普通冷CLI只检查能力，不从JSON自动采纳review。

trusted-host 调用前必须已经观察实际独立lane并采纳其精确交付摘要。
默认匹配 ~/.local/bin/kym 的真实解释器；显式 cli_path 仅供标明身份的
隔离候选测试。没有兼容模块时给出诊断，不安装或静默导入开发源码。
"""
from __future__ import annotations
import argparse
import json
from pathlib import Path
import subprocess
import sys


def installed_runtime(cli_path: Path | None = None):
    cli=cli_path or Path.home()/'.local/bin/kym'
    if not cli.is_file():raise RuntimeError('TARGET_CONTEXT_CLI_MISSING：实际CLI入口不存在')
    first=cli.read_text(encoding='utf-8').splitlines()[0]
    if not first.startswith('#!') or len(first[2:].split())!=1:
        raise RuntimeError('TARGET_CONTEXT_INTERPRETER_UNKNOWN：需明确CLI的实际Python解释器')
    interpreter=Path(first[2:]);probe='''import importlib.util,json,kym_tco
from importlib import metadata
try: version=metadata.version('bm-kym-tco')
except metadata.PackageNotFoundError:
 try: version=metadata.version('kym-tco')
 except metadata.PackageNotFoundError: version='unknown'
print(json.dumps({'package_path':kym_tco.__file__,'version':version,'context_capable':importlib.util.find_spec('kym_tco.target_source_interpretation') is not None}))'''
    result=subprocess.run([str(interpreter),'-I','-c',probe],capture_output=True,text=True)
    if result.returncode:raise RuntimeError('TARGET_CONTEXT_RUNTIME_UNAVAILABLE：'+result.stderr.strip())
    return {**json.loads(result.stdout),'cli_path':str(cli.resolve()),'interpreter':str(interpreter),'invocation_mode':'trusted_host_api_only'}


def package_from_host_review(workspace: Path, product_id: str, candidate_path: Path, interpretation_path: Path, review_path: Path, *, expected_review_sha256: str, host_evidence_ref: str, base_path: Path | None = None, package_dir: Path | None = None, cli_path: Path | None = None):
    """显式宿主API；expected digest来自已观察的独立lane，不是自认证字段。"""
    runtime=installed_runtime(cli_path)
    if not runtime['context_capable']:
        raise RuntimeError('TARGET_CONTEXT_CAPABILITY_MISMATCH：当前实际安装模块无受控来源context能力；请保留完整draft与blocker，禁止静默切源码或覆盖全局正式版')
    if Path(runtime['interpreter']).resolve()!=Path(sys.executable).resolve():
        raise RuntimeError('TARGET_CONTEXT_INTERPRETER_MISMATCH：请在上述实际CLI解释器中显式调用宿主API')
    import kym_tco
    if Path(kym_tco.__file__).resolve()!=Path(runtime['package_path']).resolve():
        raise RuntimeError('TARGET_CONTEXT_MODULE_MISMATCH：当前导入模块与实际安装入口不一致')
    from kym_tco.target_source_interpretation import adopt_host_review
    from kym_tco.kym_package import build_kym_candidate_package
    context=adopt_host_review(workspace,product_id,candidate_path,interpretation_path,review_path,expected_review_sha256=expected_review_sha256,host_evidence_ref=host_evidence_ref)
    return build_kym_candidate_package(workspace,product_id,candidate_path,base_path,package_dir,target_review_context=context)


def main():
    parser=argparse.ArgumentParser(description=__doc__,formatter_class=argparse.RawDescriptionHelpFormatter,epilog="""内部宿主 API：
  installed_runtime(cli_path: Path | None = None) -> dict
  package_from_host_review(workspace, product_id, candidate_path,
      interpretation_path, review_path, *, expected_review_sha256,
      host_evidence_ref, base_path=None, package_dir=None, cli_path=None)

调用前提：宿主已经实际观察独立 Source Review lane，并从该lane交付采纳
expected_review_sha256；actor 字符串、普通JSON或 reviewed=true 不认证独立性。
默认用 ~/.local/bin/kym 的 shebang 解释器，以 -I 探测真实安装模块，
不依赖当前 PYTHONPATH，不安装项目副本，也不静默导入开发源码。

显式调用示例（先把 python 替换为 installed_runtime 报告的实际解释器）：
  <实际CLI解释器> -I host_workflow.py
host_workflow.py 中通过 importlib.util.spec_from_file_location 显式导入本脚本，
在真实独立lane交付之后调用 package_from_host_review(...,
    expected_review_sha256=<宿主采纳的sha256:摘要>,
    host_evidence_ref=<reports内实际宿主证据的workspace相对路径>)。

不提供sidecar冷启动采纳参数；直接运行仅报告当前实际安装能力。
--help 不触发能力探测，也不建立ReviewContext。
""")
    parser.parse_args()
    try:report=installed_runtime()
    except (OSError,ValueError,RuntimeError) as exc:
        print(json.dumps({'context_capable':False,'diagnostic':str(exc)},ensure_ascii=False));return 2
    if not report['context_capable']:report['diagnostic']='TARGET_CONTEXT_CAPABILITY_MISMATCH：正式安装不具备候选context能力；未创建context或修改安装'
    print(json.dumps(report,ensure_ascii=False,indent=2));return 0 if report['context_capable'] else 2

if __name__=='__main__':raise SystemExit(main())
