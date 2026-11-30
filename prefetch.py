"""One bounded, replaceable prefetch queue; never writes annotations."""
import threading,time

def order_key(record):
    import re
    key=record['id'];m=re.search(r'episode(\d+)',key)
    return (key.split('__')[0],int(m.group(1)) if m else 10**12,key)

def following(records,current,scope='AB',count=2):
    rows=sorted((r for r in records if scope=='all' or r['id'].split('__')[0] in scope),key=order_key)
    ids=[r['id'] for r in rows]
    if current not in ids:return []
    i=ids.index(current)
    return ids[i+1:i+1+max(1,min(3,int(count))) ]

class Prefetch:
    def __init__(self,prepare):
        self.prepare=prepare;self.condition=threading.Condition();self.queue=[];self.running=None;self.enabled=True;self.anchor=None;self.targets=[];self.scope='AB';self.states={};self.generation=0
        threading.Thread(target=self.worker,daemon=True).start()
    def configure(self,records,anchor,scope,count,enabled):
        if scope not in ('AB','A','B','all'):raise ValueError('预加载顺序无效')
        targets=following(records,anchor,scope,count) if enabled else []
        with self.condition:
            self.anchor=anchor;self.targets=targets;self.scope=scope;self.enabled=enabled;self.generation+=1
            self.queue=[k for k in targets if k!=self.running and self.states.get(k,{}).get('state')!='ready']
            self.condition.notify_all()
        return self.status(targets)
    def status(self,targets=None):
        with self.condition:
            keys=list(dict.fromkeys(([self.running] if self.running else [])+(targets if targets is not None else self.targets)))
            return dict(enabled=self.enabled,anchor=self.anchor,scope=self.scope,running=self.running,queued=list(self.queue),items=[dict(id=k,**self.states.get(k,{'state':'queued'})) for k in keys])
    def worker(self):
        while True:
            with self.condition:
                self.condition.wait_for(lambda:self.enabled and self.queue)
                rid=self.queue.pop(0);self.running=rid;self.states[rid]={'state':'loading','message':'准备归档、索引、力曲线和首组画面'}
            start=time.monotonic()
            try:
                self.prepare(rid)
                result={'state':'ready','message':'可直接打开','seconds':round(time.monotonic()-start,1)}
            except Exception as exc:result={'state':'error','message':str(exc)[-500:]}
            with self.condition:
                self.states[rid]=result;self.running=None;self.condition.notify_all()
