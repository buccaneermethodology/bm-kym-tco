"""完整阅读伴随的局部门禁与离线 SVG；不产生业务批准。"""
import html
import hashlib
import re
import textwrap
from collections import Counter
import xml.etree.ElementTree as ET
from urllib.parse import unquote

PROFILE = 'full_detail.v1'

def safe_id(value):
    return 'a-' + hashlib.sha256(str(value).encode()).hexdigest()[:20]

def text(value):
    if isinstance(value, dict):
        return '；'.join(str(k) + '：' + text(v) for k, v in value.items())
    if isinstance(value, list):
        return '；'.join(text(v) for v in value) or '未列条目'
    if value is None:
        return '未知'
    return str(value)

def known_bad(value, title=''):
    value = value.strip()
    return not value or value == title.strip() or value in {'同上', '详见', '待确认', '未知', 'N/A', '完成本步骤', '...', '…'} or bool(re.search(r'^(同上|详见)([。！!]|$)', value)) or value.endswith(('...', '…', '（略）'))

def audit(data, audited, require_full=False):
    detail = data['detail']
    full = detail.get('reading_profile') == PROFILE
    findings = audited[0]
    def fail(code, message, key=''):
        findings.append({'code': code, 'severity': 'error', 'subject_id': key, 'message': message})
    if require_full and not full:
        fail('READER_FULL_REQUIRED', '正式完整阅读必须声明 full_detail.v1，不能将旧稿重标完整。')
    if not full:
        return
    _, nodes, caps, _, _, tree, _ = audited
    def provenance(value, key, code):
        fields = ['source_refs', 'inference', 'unknowns']
        if any(not isinstance(value.get(f), list) for f in fields) or not any(value.get(f) for f in fields):
            fail(code, '来源、推断、具体未知必须完整，且不能三者全空。', key)
        for ref in value.get('source_refs', []):
            try:
                filename, sep, pointer = ref.partition('#')
                source = next(k for k, binding in detail['bindings'].items() if binding['path'] == filename)
                obj = data[source]
                if sep:
                    if not pointer.startswith('/'):
                        raise ValueError()
                    for token in pointer[1:].split('/'):
                        token = token.replace('~1', '/').replace('~0', '~')
                        obj = obj[int(token)] if isinstance(obj, list) else obj[token]
                else:
                    raise ValueError()
            except (ValueError, KeyError, StopIteration, IndexError, TypeError):
                # Existing statement/evidence identifiers are also valid sources.
                ids = {s['id'] for s in data['kym'].get('statements', [])}
                ids.update(r for c in detail['capabilities'].values() for a in c['assessment'] for r in a['evidence_refs'])
                if ref not in ids:
                    fail('READER_BINDING_DRIFT', '说明来源未绑定或 JSON Pointer 不存在：' + ref, key)
        for field in ('inference', 'unknowns'):
            for item in value.get(field, []):
                if known_bad(item):
                    fail(code, '推断或未知必须具体说明根据或确认动作。', key)
    reading = detail.get('node_reading', {})
    for namespace, source in [('kym', tree), ('model', nodes if 'model' in data else {})]:
        values = reading.get(namespace, {})
        for key in values.keys() - source.keys():
            fail('READER_TSP_INCOMPLETE', '说明指向不存在的来源节点：' + namespace, key)
        for key, node in source.items():
            required = [field for field in ('topic', 'scope', 'purpose') if node.get(field)]
            if node.get('node_kind') == 'm1' or ('model' not in data and key in caps):
                required = ['topic', 'scope', 'purpose']
            for field in required:
                value = values.get(key, {}).get(field)
                if not isinstance(value, dict) or known_bad(value.get('text', ''), node.get('title', '')):
                    fail('READER_TSP_INCOMPLETE', namespace + ' 缺少具体 ' + field + ' 解释。', key)
                    continue
                provenance(value, key, 'READER_TSP_INCOMPLETE')
                if not node.get(field) and not value.get('unknowns'):
                    fail('READER_TSP_INCOMPLETE', '源字段未提供，须列具体未知及确认动作：' + field, key)
    for key in caps:
        cap = detail['capabilities'].get(key)
        if not cap:
            fail('READER_FULL_REQUIRED', '缺少实际能力完整说明。', key)
            continue
        steps = cap['process']
        ids = {s['id'] for s in steps}
        entries = cap.get('entry_step_ids', [])
        if not entries or len(entries) != len(set(entries)) or not set(entries).issubset(ids):
            fail('READER_GRAPH_INVALID', '入口必须非空、唯一且全部指向真实步骤。', key)
        if known_bad(cap.get('entry_description', '')):
            fail('READER_PROCESS_INCOMPLETE', '缺少进入条件说明。', key)
        termination = cap.get('termination', {})
        if any(known_bad(termination.get(f, '')) for f in ('description', 'continuation')) or not isinstance(termination.get('unknowns'), list):
            fail('READER_PROCESS_INCOMPLETE', '缺少终止结果、持续/下一轮条件或具体未知。', key)
        reachable, pending = set(), list(entries)
        by_id = {s['id']: s for s in steps}
        while pending:
            sid = pending.pop()
            if sid in reachable or sid not in by_id:
                continue
            reachable.add(sid)
            pending.extend(e['to'] for e in by_id[sid]['transitions'])
        if reachable != ids:
            fail('READER_GRAPH_INVALID', '存在从显式入口不可达的步骤。', key)
        for step in steps:
            if step.get('kind') not in {'process', 'decision'} or not step.get('inputs') or any(known_bad(v) for v in step.get('inputs', [])) or known_bad(step.get('result', ''), step['label']) or known_bad(step['description'], step['label']):
                fail('READER_PROCESS_INCOMPLETE', '步骤缺少类型、输入、具体动作或结果：' + step['id'], key)
            provenance(step, key, 'READER_PROCESS_INCOMPLETE')
            edges = step['transitions']
            if step.get('kind') == 'decision' and (len(edges) < 2 or len({e['condition'] for e in edges}) != len(edges)):
                fail('READER_GRAPH_INVALID', '判断步骤须至少两条条件不同的出边。', key)
            if any(known_bad(e['condition']) or e['to'] not in ids for e in edges):
                fail('READER_GRAPH_INVALID', '转移条件空泛或目标不存在。', key)


def graph(cap, view, page=''):
    """显式入口 DFS 主列、旁分支与外缘回路；完整保留业务边。"""
    esc = lambda v: html.escape(str(v), quote=True)
    steps = cap['process']; by_id = {s['id']: s for s in steps}
    edges = [(s['id'], e['condition'], e['to']) for s in steps for e in s['transitions']]
    entries = cap.get('entry_step_ids', [])
    terminals = [s for s in steps if not s['transitions']]
    lines = {s['id']: textwrap.wrap(s['label'], 18) or [''] for s in steps}
    heights = {s['id']: max(76, len(lines[s['id']])*24+32) * (2 if s.get('kind') == 'decision' else 1) for s in steps}
    positions = {}; occupied = set()
    def visit(sid, col, row):
        if sid in positions or sid not in by_id: return
        while (col, row) in occupied: row += 1
        positions[sid] = (col, row); occupied.add((col,row))
        pending = [e['to'] for e in by_id[sid]['transitions'] if e['to'] not in positions]
        for index, dst in enumerate(dict.fromkeys(pending)):
            visit(dst, col+index, row+1)
    for index, sid in enumerate(entries): visit(sid,index,0)
    # Legacy nodes remain visible; never invent an explicit entry.
    for step in steps:
        if step['id'] not in positions: visit(step['id'],0,max((r for c,r in positions.values()),default=-1)+1)
    max_col = max((c for c,r in positions.values()),default=0)
    backs = [(src,condition,dst) for src,condition,dst in edges if src in positions and dst in positions and positions[dst][1] <= positions[src][1]]
    left = 80 + 35*len(backs)
    # Each row reserves its own real node/decorative height. Conditions can
    # enlarge the following gap, without imposing the tallest node on all rows.
    row_top={}; row_bottom={}; row_gap={}; cursor=105
    for row in range(max((r for c,r in positions.values()),default=0)+1):
        members=[sid for sid,(col,r) in positions.items() if r==row]
        row_top[row]=cursor
        extent=max((heights[sid]+(80 if not by_id[sid]['transitions'] else 0) for sid in members),default=0)
        row_bottom[row]=cursor+extent
        label_lines=max((len(textwrap.wrap(condition,15)) for src,condition,dst in edges if positions.get(src,(-1,-1))[1]==row),default=1)
        row_gap[row]=max(64,label_lines*21+22)
        cursor=row_bottom[row]+row_gap[row]
    xy={sid:(left+160+col*440,row_top[row]+heights[sid]/2) for sid,(col,row) in positions.items()}
    width = left+360+max_col*440+120
    height = max(row_bottom.values(),default=300)+24
    # Last-row returns and self loops still need a lower safe channel.
    for src,condition,dst in backs:
        row=positions[src][1]
        height=max(height,row_bottom[row]+row_gap[row]/2+30)
    marker = safe_id(view+'/arrow')
    out = ['<svg xmlns="http://www.w3.org/2000/svg" role="img" aria-label="传统流程图" width="'+str(width)+'" height="'+str(height)+'" viewBox="0 0 '+str(width)+' '+str(height)+'"><defs><marker id="'+marker+'" markerWidth="10" markerHeight="8" refX="9" refY="4" orient="auto"><path d="M0 0 L10 4 L0 8 Z" fill="#183653"/></marker></defs><rect width="100%" height="100%" fill="#f5f7f9"/>']
    def label(x,y,value,small=False):
        chunks=textwrap.wrap(str(value), 15 if small else 18) or ['']
        return '<text x="'+str(x)+'" y="'+str(y)+'" text-anchor="middle" fill="#183653" font-family="sans-serif" font-size="'+('13' if small else '16')+'">'+''.join('<tspan x="'+str(x)+'" dy="'+('0' if i==0 else '21')+'">'+esc(chunk)+'</tspan>' for i,chunk in enumerate(chunks))+'</text>'
    back_index=0
    for src,condition,dst in edges:
        if src not in xy or dst not in xy: continue
        sx,sy=xy[src]; tx,ty=xy[dst]; sh=heights[src]/2; th=heights[dst]/2
        source_row=positions[src][1]; target_row=positions[dst][1]
        source_channel=row_bottom[source_row]+row_gap[source_row]/2
        target_channel=row_top[target_row]-(row_gap.get(target_row-1,64)/2)
        if target_row<=source_row:
            rail=40+back_index*35; back_index+=1
            # Leave via a clear channel below the complete source row, use the
            # outer rail, then enter above the target row. Never cross peers.
            path=f'M{sx} {sy+sh} V{source_channel} H{rail} V{target_channel} H{tx} V{ty-th}'
            lx=rail+85; ly=source_channel-10; kind='return'
        elif sx==tx and target_row==source_row+1:
            path=f'M{sx} {sy+sh} V{ty-th}'
            lx=sx-110 if positions[src][0] == 0 else sx+90; ly=(sy+sh+ty-th)/2; kind='forward'
        elif sx==tx:
            rail=sx+210
            path=f'M{sx} {sy+sh} V{source_channel} H{rail} V{target_channel} H{tx} V{ty-th}'
            lx=rail-75; ly=source_channel-10; kind='skip'
        elif target_row==source_row+1:
            path=f'M{sx} {sy+sh} V{source_channel} H{tx} V{ty-th}'
            lx=(sx+tx)/2; ly=source_channel-10; kind='branch'
        else:
            # For distant cross-column branches use a clear column gutter.
            rail=tx-200
            path=f'M{sx} {sy+sh} V{source_channel} H{rail} V{target_channel} H{tx} V{ty-th}'
            lx=(sx+rail)/2; ly=source_channel-10; kind='branch'
        out.append('<g data-edge-from="'+esc(src)+'" data-edge-to="'+esc(dst)+'" data-condition="'+esc(condition)+'" data-route="'+kind+'"><path d="'+path+'" fill="none" stroke="#183653" stroke-width="2" marker-end="url(#'+marker+')"/>'+label(lx,ly,condition,True)+'</g>')
    for index,sid in enumerate(entries):
        if sid not in xy: continue
        x,y=xy[sid]; start_y=y-heights[sid]/2-62
        out.append('<ellipse data-decoration="start" data-entry-step-id="'+esc(sid)+'" cx="'+str(x)+'" cy="'+str(start_y)+'" rx="105" ry="24" fill="white" stroke="#183653"/>'+label(x,start_y+5,'开始：显式入口',True)+'<path data-decoration="entry" data-entry-step-id="'+esc(sid)+'" d="M'+str(x)+' '+str(start_y+24)+' V'+str(y-heights[sid]/2)+'" fill="none" stroke="#183653" marker-end="url(#'+marker+')"/>')
    for step_index,step in enumerate(steps,1):
        sid=step['id']; x,y=xy[sid]; h=heights[sid]
        out.append('<a id="'+safe_id(view+'/graph/'+sid)+'" data-step-id="'+esc(sid)+'" data-column="'+str(positions[sid][0])+'" href="'+esc(page+'#'+safe_id(view+'/'+sid))+'">')
        if step.get('kind')=='decision':
            out.append('<polygon points="'+str(x)+','+str(y-h/2)+' '+str(x+160)+','+str(y)+' '+str(x)+','+str(y+h/2)+' '+str(x-160)+','+str(y)+'" fill="white" stroke="#183653" stroke-width="2"/>')
        else:
            out.append('<rect x="'+str(x-160)+'" y="'+str(y-h/2)+'" width="320" height="'+str(h)+'" rx="4" fill="white" stroke="#183653" stroke-width="2"/>')
        out.append(label(x,y-(len(lines[sid])-1)*10,step['label'])+'</a>')
        if step in terminals:
            end_y=y+h/2+58
            out.append('<path data-decoration="terminal" d="M'+str(x)+' '+str(y+h/2)+' V'+str(end_y-22)+'" stroke="#183653" marker-end="url(#'+marker+')"/><ellipse data-decoration="end" data-terminal-step-id="'+esc(sid)+'" cx="'+str(x)+'" cy="'+str(end_y)+'" rx="145" ry="22" fill="white" stroke="#183653"/>'+label(x,end_y+5,'本图结束 · 步骤 '+str(step_index),True))
    if not entries: out.append(label(width/2,45,'旧稿：入口和步骤类型未确认'))
    out.append('</svg>')
    return ''.join(out)


def orthogonal_segments(path):
    """Read the renderer's explicit M/H/V syntax; reject unverifiable geometry."""
    tokens=re.findall(r'([MHV])([^MHV]+)',path)
    if not tokens or ''.join(command+values for command,values in tokens)!=path:
        raise ValueError('READER_GRAPH_INVALID：业务边不是可核验的正交路径。')
    point=None; segments=[]
    for command,values in tokens:
        numbers=[float(v) for v in values.split()]
        if command=='M':
            if len(numbers)!=2 or point is not None: raise ValueError('READER_GRAPH_INVALID：路径起点错误。')
            point=tuple(numbers); continue
        if point is None or len(numbers)!=1: raise ValueError('READER_GRAPH_INVALID：路径坐标错误。')
        end=(numbers[0],point[1]) if command=='H' else (point[0],numbers[0])
        segments.append((point,end)); point=end
    return segments


def segment_intersects_box(segment,box):
    (x1,y1),(x2,y2)=segment; left,top,right,bottom=box
    if x1==x2:
        return left<x1<right and max(min(y1,y2),top)<min(max(y1,y2),bottom)
    return top<y1<bottom and max(min(x1,x2),left)<min(max(x1,x2),right)


def verify_geometry(root):
    """Reject any business edge crossing a non-endpoint node or end ellipse.

    Rectangles are exact; diamond and end-ellipse bounds are conservative.
    This checks the serialized path, independently of the layout route label.
    """
    boxes={}; ends=[]
    for element in root.iter():
        sid=element.attrib.get('data-step-id')
        if sid:
            shape=next((child for child in element if child.tag.rsplit('}',1)[-1] in {'rect','polygon'}),None)
            if shape is None: raise ValueError('READER_GRAPH_INVALID：步骤没有可核验节点形状。')
            if shape.tag.endswith('rect'):
                x,y,w,h=(float(shape.attrib[f]) for f in ['x','y','width','height']); box=(x,y,x+w,y+h)
            else:
                points=[tuple(map(float,pair.split(','))) for pair in shape.attrib['points'].split()]
                box=(min(x for x,y in points),min(y for x,y in points),max(x for x,y in points),max(y for x,y in points))
            boxes[sid]=box
        if element.attrib.get('data-decoration')=='end':
            x,y,rx,ry=(float(element.attrib[f]) for f in ['cx','cy','rx','ry']); ends.append((x-rx,y-ry,x+rx,y+ry))
    for edge in root.iter():
        if 'data-edge-from' not in edge.attrib: continue
        paths=[child for child in edge if child.tag.endswith('path')]
        if len(paths)!=1: raise ValueError('READER_GRAPH_INVALID：业务边缺少唯一可核验路径。')
        endpoints={edge.attrib['data-edge-from'],edge.attrib['data-edge-to']}
        obstacles=[box for sid,box in boxes.items() if sid not in endpoints]+ends
        for segment in orthogonal_segments(paths[0].attrib['d']):
            if any(segment_intersects_box(segment,box) for box in obstacles):
                raise ValueError('READER_GRAPH_INVALID：业务边横穿非端点节点或真实结束标记。')
    return True


def verify_graph(svg, cap):
    """逐节点/业务边守恒；装饰边不参与计数。"""
    root = ET.fromstring(svg)
    expected_nodes = Counter(s['id'] for s in cap['process'])
    actual_nodes = Counter(e.attrib['data-step-id'] for e in root.iter() if 'data-step-id' in e.attrib)
    expected_edges = Counter((s['id'], e['condition'], e['to']) for s in cap['process'] for e in s['transitions'])
    actual_edges = Counter((e.attrib['data-edge-from'], e.attrib['data-condition'], e.attrib['data-edge-to']) for e in root.iter() if 'data-edge-from' in e.attrib)
    expected_entries = Counter(cap.get('entry_step_ids', []))
    actual_entries = Counter(e.attrib.get('data-entry-step-id') for e in root.iter() if e.attrib.get('data-decoration') == 'entry')
    expected_terminals = Counter(s['id'] for s in cap['process'] if not s['transitions'])
    actual_terminals = Counter(e.attrib.get('data-terminal-step-id') for e in root.iter() if e.attrib.get('data-decoration') == 'end')
    if actual_nodes != expected_nodes or actual_edges != expected_edges or actual_entries != expected_entries or actual_terminals != expected_terminals:
        raise ValueError('READER_GRAPH_INVALID：SVG 节点或业务边未与同源流程守恒。')
    verify_geometry(root)
    return True


def flow(cap, view, markdown=False):
    esc = lambda v: html.escape(str(v), quote=True).replace('\n', '<br>')
    svg = graph(cap, view)
    verify_graph(svg, cap)
    filename = 'diagrams/' + safe_id(view) + '.svg'
    if markdown:
        out = ['![同源传统流程图](' + filename + ')\n']
    else:
        out = ['<div class="svg-scroll">' + svg + '</div><p><a href="' + filename + '">打开本地流程图</a></p>']
    out.append('<p>图例：椭圆表示本图入口或无后继的图末位置，矩形表示处理，菱形表示判断；图末不自动证明真实业务终止，须结合来源与未知说明判断。箭头文字是转移条件，回路线保留原方向。</p>')
    out.append('<p>' + esc('进入条件：' + cap.get('entry_description', '旧稿未提供，不猜入口。')) + '</p>')
    out.append('<h3>处理 Process</h3>')
    for step in cap['process']:
        out.append('<article id="' + safe_id(view + '/' + step['id']) + '"><h4>' + esc(step['label']) + '</h4><table><tr><th>输入</th><td>' + esc(text(step.get('inputs', ['旧稿未提供']))) + '</td></tr><tr><th>具体动作</th><td>' + esc(step['description']) + '</td></tr><tr><th>结果</th><td>' + esc(step.get('result', '旧稿未提供')) + '</td></tr><tr><th>后续条件</th><td>' + esc(text([e['condition'] + ' → ' + e['to'] for e in step['transitions']]) if step['transitions'] else '本图未声明后继转移；真实流程是否在此终止仍须按来源确认。') + '</td></tr><tr><th>来源 / 推断 / 未知</th><td>' + esc(text({f: step.get(f, []) for f in ('source_refs', 'inference', 'unknowns')})) + '</td></tr></table><a href="' + (filename if markdown else '') + '#' + safe_id(view + '/graph/' + step['id']) + '">返回本图步骤节点</a></article>')
    out.append('<p>' + esc('终止与继续：' + text(cap.get('termination', '旧稿未提供；不推定持续或结束条件。'))) + '</p>')
    return '\n'.join(out)


def readings(data, markdown=False, links=None, select=None):
    esc = lambda v: html.escape(str(v), quote=True)
    if data['detail'].get('reading_profile') != PROFILE:
        return '' if select else '<p class="notice">旧稿仅可读，未按新版完整阅读验收。</p>'
    sources = {'kym': {}, 'model': {n['id']: n for n in data.get('model', {}).get('nodes', [])}}
    def walk(n):
        sources['kym'][n['id']] = n
        for c in n.get('children', []): walk(c)
    walk(data['kym']['tree'])
    out = ['<section><h3>本能力的主题、范围与目的详解</h3>'] if select else ['<section><h2>其他实际节点的主题、范围与目的</h2><p>能力节点在各 M 树下详述；此处保留其他实际 TSP。阅读版本 full_detail.v1 的完整结构检查不等于语义批准。</p>']
    for namespace, values in data['detail'].get('node_reading', {}).items():
        for key, fields in values.items():
            if select and (namespace, key) != select:
                continue
            node = sources[namespace].get(key, {})
            if not select and ((namespace == 'model' and node.get('node_kind') == 'm1') or (namespace == 'kym' and 'model' not in data and key in data['detail']['capabilities'])):
                continue
            identity = esc(namespace + ' · ' + key + ' · ' + node.get('title', key))
            out.append('<details data-node-identity="' + identity + '"><summary>' + esc(node.get('title', key)) + ' · 主题、范围与目的</summary><dl>')
            evidence = {}
            for field, value in fields.items():
                heading = {'topic':'主题', 'scope':'范围', 'purpose':'目的'}[field]
                out.append('<dt>' + heading + '</dt><dd>' + esc(value['text']) + '</dd>')
                signature = tuple(tuple(value[name]) for name in ('source_refs', 'inference', 'unknowns'))
                evidence.setdefault(signature, []).append(heading)
            out.append('</dl><details><summary>核对说明的来源和待确认项</summary>')
            for (source_refs, inference, unknowns), headings in evidence.items():
                refs = []
                for ref in source_refs:
                    base = ref.partition('#')[0]
                    href = (links or {}).get(base)
                    refs.append('<a href="' + esc(href) + '">' + esc(ref) + '</a>' if href else esc(ref))
                lines = [*refs, *(esc(item) for item in inference), *(esc(item) for item in unknowns)]
                out.append('<p>' + '、'.join(headings) + ' · ' + '；'.join(lines) + '</p>')
            out.append('</details></details>')
    return ''.join(out) + '</section>'
