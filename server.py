#!/usr/bin/env python3
"""Independent local annotation workstation. Source bags are always read-only."""
import argparse,csv,hashlib,io,json,math,os,re,secrets,threading,time,uuid
from collections import OrderedDict
from prefetch import Prefetch,order_key
import reader
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse,parse_qs
from reader import Bag
from finger_mapping import MAPPING_VERSION
from analysis import EVENTS,LEFT_EVENTS,RIGHT_EVENTS,RESULTS,EVENT_NAMES,upgrade,analyze,times,apply_defaults
ROOT=Path(__file__).resolve().parent
LEGACY_EVENTS=['contact','pull','detach','slip']
TITLES=['bag路径','主相机话题','目标果描述','左拇指首次可见接触','开始牵拉','果梗脱离','滑脱/重抓','最终结果','备注']
LOCK=threading.RLock();BAGS=OrderedDict();LOADING={};LOAD_EVENTS={};ACTIVE=None;TOKEN=secrets.token_urlsafe(24)

def validate_event(value,duration):
    if value in ('?','无'):return value
    parts=value.split(';')
    if len(parts)>12:raise ValueError('同一事件最多记录12个时间区间')
    for part in parts:
        if not re.fullmatch(r'\d+(?:\.\d)?(?:–\d+(?:\.\d)?)?',part):raise ValueError('时间请填0.1秒精度的数值、区间、?或无；多次事件用英文分号分开')
        nums=list(map(float,part.split('–')))
        if not 0<=nums[0]<=nums[-1]<=duration+.05:raise ValueError('事件时间超出bag范围或区间倒置')
    return value

def validate(row,records,bag):
    row=apply_defaults(row,bag.duration)
    rid=row.get('bag_id')
    if rid not in records:raise ValueError('未识别的bag')
    if row.get('camera') not in bag.metadata()['cameras']:raise ValueError('请选择主相机话题')
    for f in EVENTS:row[f]=validate_event(str(row.get(f,'?')).strip().replace('—','–').replace('-','–').replace('；',';').replace(' ','') or '?',bag.duration)
    kind=row.get('annotation_kind','left_attempt')
    if kind not in ('left_attempt','right_cluster'):raise ValueError('标注类型无效')
    row['annotation_kind']=kind
    if kind=='right_cluster':
        spans=[span for k in RIGHT_EVENTS for span in times(row[k])]
        if not spans:raise ValueError('请至少标一段右手拎起或稳定拎持区间')
        if any(len(span)!=2 or span[0]>=span[1] for span in spans):raise ValueError('右手粗标请选择起止区间，例如 4.0–10.0')
        row['attempt_start']=min(span[0] for span in spans);row['attempt_end']=max(span[1] for span in spans)
        row['result']='右手果串粗标'
        for k in LEFT_EVENTS:row[k]='?'
    else:
        for k in RIGHT_EVENTS:row[k]='?'
    for f in ['attempt_start','attempt_end']:
        if row.get(f) is None:raise ValueError('请标出本次完整尝试的起点与终点')
        if type(row[f]) not in (int,float) or not math.isfinite(row[f]) or not 0<=row[f]<=bag.duration+.05:raise ValueError('尝试边界超出bag')
    if row['attempt_start']>=row['attempt_end']:raise ValueError('尝试终点须晚于起点')
    if kind=='left_attempt' and row.get('result') not in RESULTS:raise ValueError('请选择本次大任务结果')
    if type(row.get('holding_confirmed',False)) is not bool:raise ValueError('持稳确认无效')
    row['category']=row['result'];row['holding_confirmed']=row.get('holding_confirmed',False)
    row['path']=records[rid]['path'];row['hand']='right' if kind=='right_cluster' else 'left';row['notes']=str(row.get('notes',''))[:12000]
    row['target']=str(row.get('target',''))[:2000];row['id']=str(row.get('id') or uuid.uuid4().hex)
    if not re.fullmatch('[a-zA-Z0-9_-]{1,80}',row['id']):raise ValueError('记录编号无效')
    row['updated_at']=time.strftime('%Y-%m-%dT%H:%M:%S%z');row['schema_version']=3;row['force_unit']='N';row['force_scale']=1;row['force_unit_source']='用户确认：原始数值1=1N'
    row['finger_mapping_version']=MAPPING_VERSION
    row['analysis']=analyze(row,bag.curves())
    return row

def load_rows():
    p=ROOT/'data/annotations.json'
    return json.loads(p.read_text()) if p.exists() else []

def save_row(row):
    with LOCK:
        rows=load_rows();previous=next((r for r in rows if r['id']==row['id']),None)
        if previous and previous.get('annotation_origin')=='ai':
            row['annotation_origin']='ai';row['human_reviewed']=True
        else:row['annotation_origin']='human'
        rows=[r for r in rows if r['id']!=row['id']]+[row]
        p=ROOT/'data/annotations.json'
        if p.exists():
            history=ROOT/'data/history';history.mkdir(exist_ok=True)
            (history/(str(time.time_ns())+'.json')).write_bytes(p.read_bytes())
        temp=p.with_suffix('.tmp');temp.write_text(json.dumps(rows,ensure_ascii=False,indent=2));os.replace(temp,p)
        for origin,filename in [('human','annotations_human.json'),('ai','annotations_ai.json')]:
            dest=ROOT/'data'/filename
            part=[r for r in rows if r.get('annotation_origin')==origin]
            tmp=dest.with_suffix('.tmp');tmp.write_text(json.dumps(part,ensure_ascii=False,indent=2));os.replace(tmp,dest)
    return row

def get_bag(rid,background=False):
    with LOCK:
        if rid not in records:raise ValueError('未知bag')
        if rid in BAGS:
            BAGS.move_to_end(rid);return BAGS[rid]
        if rid not in LOADING:
            LOAD_EVENTS[rid]=threading.Event()
            LOADING[rid]={'state':'loading','message':'正在载入相机、左右手触觉与力数据；首次读取归档可能需要几分钟…'}
            def load():
                try:
                    reader.CONTEXT.background=background
                    b=Bag(records[rid],ROOT/'cache'/rid)
                    with LOCK:
                        BAGS[rid]=b;LOADING[rid]={'state':'ready'}
                        while len(BAGS)>5:
                            victim=next((k for k in BAGS if k not in (rid,ACTIVE)),None)
                            if victim is None:break
                            del BAGS[victim];LOADING.pop(victim,None)
                            if 'PREFETCH' in globals():PREFETCH.states.pop(victim,None)
                        update_pins()
                except Exception as e:
                    with LOCK:LOADING[rid]={'state':'error','message':str(e)}
                finally:LOAD_EVENTS[rid].set()
            threading.Thread(target=load,daemon=True).start()
    return None

def update_pins():
    ids=set(BAGS)|{k for k,v in LOADING.items() if v.get('state')=='loading'}
    if ACTIVE:ids.add(ACTIVE)
    if 'PREFETCH' in globals():ids.update(PREFETCH.queue)
    reader.PINNED_FILES=[f for k in ids if k in records for f in records[k]['files']]

def prepare_ahead(rid):
    with LOCK:
        if LOADING.get(rid,{}).get('state')=='error':LOADING.pop(rid,None)
    b=get_bag(rid,background=True)
    if b is None:
        if not LOAD_EVENTS[rid].wait(1200):raise TimeoutError('预加载超时')
        with LOCK:
            if LOADING.get(rid,{}).get('state')=='error':raise RuntimeError(LOADING[rid]['message'])
            b=BAGS.get(rid)
        if b is None:raise RuntimeError('预加载条目已被切换，请重试')
    reader.CONTEXT.background=True
    b.curves();b.images(0)
    (ROOT/'cache'/rid/'prepared.json').write_text(json.dumps({'id':rid,'prepared_at':time.time()}))


class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args):pass
    def send(self,data,kind='application/json; charset=utf-8',status=200,filename=None):
        payload=json.dumps(data,ensure_ascii=False,allow_nan=False).encode() if isinstance(data,(dict,list)) else data
        self.send_response(status);self.send_header('Content-Type',kind);self.send_header('Content-Length',str(len(payload)));self.send_header('Cache-Control','no-store')
        self.send_header('X-Content-Type-Options','nosniff')
        if filename:self.send_header('Content-Disposition',f'attachment; filename="{filename}"')
        self.end_headers();self.wfile.write(payload)
    def do_GET(self):
        try:self.get()
        except (BrokenPipeError,ConnectionResetError):pass
        except Exception as e:self.send({'error':str(e)},status=400)
    def get(self):
        parsed=urlparse(self.path);p=parsed.path;q=parse_qs(parsed.query)
        if p=='/api/records':return self.send({'records':[{k:r[k] for k in ['id','label','path']} for r in records.values()],'token':TOKEN})
        if p=='/api/prefetch':return self.send(PREFETCH.status())
        if p=='/api/annotations':return self.send([upgrade(r) for r in load_rows()])
        if p=='/api/export':
            rows=load_rows()
            if q.get('format',['txt'])[0]=='json':return self.send(json.dumps(rows,ensure_ascii=False,indent=2).encode(),filename='attempts.json')
            if q.get('format',[''])[0]=='analysis':
                headers=['记录ID','bag','大任务结果','阶段','开始秒','结束秒','手指','平均力N','峰值力N','有效时间覆盖率']
                table=[]
                for raw in rows:
                    row=upgrade(raw);b=get_bag(row['bag_id'])
                    if not b:raise ValueError('请先打开需要导出分析的bag，待力数据载入后再导出')
                    result=analyze(row,b.curves())
                    for phase in result['phases']:
                        for finger,force in phase['force'].items():
                            table.append([row['id'],row['bag_id'],row['result'],phase['name'],phase['start'],phase['end'],finger,force['mean_n'],force['peak_n'],force['coverage']])
                stream=io.StringIO();w=csv.writer(stream,delimiter='\t');w.writerow(headers);w.writerows(table)
                return self.send(('\ufeff'+stream.getvalue()).encode(),'text/tab-separated-values; charset=utf-8',filename='phase-forces.tsv')
            legacy=q.get('legacy',['0'])[0]=='1'
            headers=TITLES if legacy else ['bag路径','主相机话题','目标果描述（可选）',*[EVENT_NAMES[k] for k in EVENTS],'大任务结果','备注']
            table=[]
            for raw in rows:
                row=upgrade(raw)
                if legacy:
                    note=row.get('notes','')+'；右手拎起='+row['right_lift']+'；右手稳定拎持='+row['right_hold']+'；开始放盘='+row['place_start']+'；入盘完成='+row['place']+'；摘下后滑落='+row['drop']
                    table.append([row['path'],row['camera'],row.get('target',''),*[row[f] for f in LEGACY_EVENTS],row['result'],note])
                else:table.append([row['path'],row['camera'],row.get('target',''),*[row[f] for f in EVENTS],row['result'],row.get('notes','')])
            if q.get('format',['txt'])[0]=='tsv':
                stream=io.StringIO();w=csv.writer(stream,delimiter='\t');w.writerow(headers);w.writerows(table)
                return self.send(('\ufeff'+stream.getvalue()).encode(),'text/tab-separated-values; charset=utf-8',filename='attempts.tsv')
            clean=lambda s:str(s).replace('\n',' ').replace('\r',' ').replace('|','／')
            content=' | '.join(headers)+'\n'+'\n'.join(' | '.join(map(clean,r)) for r in table)
            return self.send(content.encode(),'text/plain; charset=utf-8',filename='attempts.txt')
        if p in ['/api/bag','/api/curves','/api/frame']:
            rid=q.get('id',[''])[0]
            if p=='/api/bag':
                global ACTIVE
                ACTIVE=rid
                with LOCK:update_pins()
            b=get_bag(rid)
            if b is None:return self.send(LOADING[rid],status=202)
            if p=='/api/bag':return self.send(dict(state='ready',**b.metadata()))
            if p=='/api/curves':return self.send(b.curves())
            t=float(q.get('t',['0'])[0])
            if not 0<=t<=b.duration:raise ValueError('播放时间超出bag')
            return self.send(b.images(t))
        files={'/':'index.html','/app.js':'app.js','/style.css':'style.css'}
        if p not in files:return self.send({'error':'未找到'},status=404)
        path=ROOT/'static'/files[p];kind={'html':'text/html','js':'text/javascript','css':'text/css'}[path.suffix[1:]]
        self.send(path.read_bytes(),kind+'; charset=utf-8')
    def do_POST(self):
        try:
            if self.path not in ('/api/annotations','/api/analyze','/api/prefetch'):return self.send({'error':'未找到'},status=404)
            if self.headers.get('X-Workbench-Token')!=TOKEN:raise ValueError('页面已过期，请刷新后保存')
            if self.headers.get('Origin') and self.headers['Origin']!='http://'+self.headers.get('Host',''):raise ValueError('请求来源不匹配')
            n=int(self.headers.get('Content-Length','0'))
            if not 0<n<100000:raise ValueError('请求大小无效')
            row=json.loads(self.rfile.read(n))
            if self.path=='/api/prefetch':
                if row.get('anchor') not in records:raise ValueError('未知bag')
                result=PREFETCH.configure(list(records.values()),row['anchor'],row.get('scope','AB'),row.get('count',2),bool(row.get('enabled',True)))
                with LOCK:update_pins()
                return self.send(result)
            b=get_bag(row.get('bag_id'))
            if not b:raise ValueError('请等bag加载完成')
            if self.path=='/api/analyze':
                row=apply_defaults(row,b.duration)
                for key in EVENTS:row[key]=validate_event(str(row.get(key,'?')).strip() or '?',b.duration)
                if row.get('annotation_kind')=='right_cluster':
                    spans=[span for k in RIGHT_EVENTS for span in times(row[k])]
                    row['attempt_start']=min((span[0] for span in spans),default=None);row['attempt_end']=max((span[-1] for span in spans),default=None)
                return self.send(analyze(row,b.curves()))
            self.send(save_row(validate(row,records,b)))
        except Exception as e:self.send({'error':str(e)},status=400)

def inventory():
    args=parser.parse_args();items=[]
    if args.inventory.exists():
        snapshot=ROOT/'cache/inventory.json'
        if args.inventory.resolve()!=snapshot.resolve():snapshot.write_bytes(args.inventory.read_bytes())
        for r in json.loads(args.inventory.read_text()):
            if r.get('group') not in ('A','B','C','D'):continue
            files=r.get('files',[])
            if not files:continue
            marker='/gvfs/sftp:host='
            bases=[]
            for f in files:
                i=f.find(marker)
                slash=f.find('/',i+len(marker)) if i>=0 else -1
                bases.append(f[:slash] if slash>=0 else '')
            remote=bool(bases) and all(b and b==bases[0] for b in bases)
            sources=[f[len(bases[0]):] for f in files] if remote else files
            if remote:
                host=bases[0].split('sftp:host=',1)[1]
                path=f'sftp://{host}{sources[0].rsplit("/",1)[0]}'
            else:path=str(Path(sources[0]).parent)
            items.append(dict(id=r['key'],label=r['key'],path=path,files=sources,remote=remote))
    for name in args.bag:
        p=Path(name).expanduser().resolve();files=sorted(p.glob('*.db3')) if p.is_dir() else [p]
        if not files or not all(f.exists() and f.suffix=='.db3' for f in files):raise ValueError('本地bag需要db3文件或包含db3的目录')
        rid='local-'+hashlib.sha256(str(p).encode()).hexdigest()[:12]
        items.append(dict(id=rid,label=p.name,path=str(p),files=list(map(str,files)),remote=False))
    # Previously examined bags first; loading is explicit, never scans all bags.
    items.sort(key=order_key)
    return args,{r['id']:r for r in items}

DEFAULT_INVENTORY=ROOT/'cache/inventory.json'
parser=argparse.ArgumentParser();parser.add_argument('--port',type=int,default=8772)
parser.add_argument('--inventory',type=Path,default=DEFAULT_INVENTORY)
parser.add_argument('--bag',action='append',default=[])
if __name__=='__main__':
    args,records=inventory()
    PREFETCH=Prefetch(prepare_ahead)
    print(f'采摘事件标注工作台 http://127.0.0.1:{args.port} （{len(records)} 条已有bag，按需读取）',flush=True)
    ThreadingHTTPServer(('127.0.0.1',args.port),Handler).serve_forever()
