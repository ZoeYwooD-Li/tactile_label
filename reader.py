"""Read-only ROS2 SQLite source access. No ROS installation required."""
import base64, bisect, io, json, math, os, shlex, sqlite3, struct, subprocess, zlib, threading
from pathlib import Path
from PIL import Image
from finger_mapping import FINGERS,topic,topic_map,MAPPING_VERSION

# Runs with only Python standard library, locally or over the existing SSH session.
CONTEXT=threading.local()
PINNED_FILES=[]

WORKER = r'''
import base64,json,sqlite3,struct,sys,zlib,os,subprocess,hashlib,tempfile,fcntl,shutil,time
from pathlib import Path
def source_path(name):
 p=Path(name).resolve()
 if p.exists():return p,None
 archive=p.parent.with_suffix('.tar.zst');manifest=Path(str(archive)+'.manifest.json')
 if not archive.is_file() or not manifest.is_file():raise FileNotFoundError(str(p)+'（原文件和对应归档均不存在）')
 meta=json.loads(manifest.read_text());digest=meta.get('file_sha256',{}).get(p.name)
 if not digest or len(digest)!=64 or any(c not in '0123456789abcdef' for c in digest):raise ValueError('归档缺少db3校验信息')
 root=Path(tempfile.gettempdir())/('harvest-annotation-workbench-'+str(os.getuid()))/digest
 root.mkdir(parents=True,exist_ok=True,mode=0o700)
 target=root/p.name;marker=root/'verified.json';signature={'archive':str(archive),'size':archive.stat().st_size,'mtime':archive.stat().st_mtime_ns,'sha256':digest}
 expected=meta['files'][p.name]['bytes']
 with (root/'extract.lock').open('w') as lock:
  fcntl.flock(lock,fcntl.LOCK_EX)
  if target.exists() and target.stat().st_size==expected and marker.exists() and json.loads(marker.read_text())==signature:
   os.utime(marker,None);return target,str(archive)
  protected={str(Path(f).parent.with_suffix('.tar.zst')) for f in req.get('pinned_files',[])}|{str(archive)}
  candidates=sorted(root.parent.glob('*/verified.json'),key=lambda p:p.stat().st_mtime)
  remaining=len(candidates)
  for old in candidates:
   if remaining<6 and shutil.disk_usage(root).free>=expected+2*1024**3:break
   try:
    details=json.loads(old.read_text())
    if details.get('archive') in protected:continue
    with (old.parent/'extract.lock').open('a') as oldlock:
     try:fcntl.flock(oldlock,fcntl.LOCK_EX|fcntl.LOCK_NB)
     except BlockingIOError:continue
     for entry in old.parent.glob('*.db3'):entry.unlink()
     old.unlink();remaining-=1
   except (FileNotFoundError,ValueError):continue
  if shutil.disk_usage(root).free<expected+1024**3:raise OSError('读取归档的临时磁盘空间不足')
  part=root/(p.name+'.part')
  with part.open('wb') as out:
   proc=subprocess.run(['tar','--zstd','-xOf',str(archive),'--wildcards','--no-anchored',p.name],stdout=out,stderr=subprocess.PIPE,timeout=480)
  if proc.returncode:raise ValueError('归档读取失败：'+proc.stderr.decode(errors='replace')[-600:])
  sha=hashlib.sha256()
  with part.open('rb') as stream:
   for block in iter(lambda:stream.read(8*1024*1024),b''):sha.update(block)
  if part.stat().st_size!=expected or sha.hexdigest()!=digest:raise ValueError('解包副本与归档清单的SHA256不符')
  part.replace(target);os.utime(target,ns=(time.time_ns(),meta['files'][p.name]['mtime_ns']))
  marker.write_text(json.dumps(signature))
 return target,str(archive)
req=json.loads(sys.stdin.read()); result=[]
if req.get('background'):
 os.nice(10)
 if shutil.which('ionice'):subprocess.run(['ionice','-c','3','-p',str(os.getpid())],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
for name in req['files']:
 p,archive_source=source_path(name); before=p.stat()
 if req['action']=='stat':
  result.append(dict(file=name,size=before.st_size,mtime=before.st_mtime_ns,archive_source=archive_source));continue
 with sqlite3.connect(p.as_uri()+'?mode=ro',uri=True) as db:
  if req['action']=='index':
   topics=[]; selected={}
   for tid,topic,typ in db.execute('select id,name,type from topics'):
    if topic not in req['topics'] or typ not in ('sensor_msgs/msg/Image','geometry_msgs/msg/WrenchStamped'):continue
    entry=dict(topic=topic,type=typ,frames=[],forces=[]);topics.append(entry);selected[tid]=entry
   if selected:
    sql='select id,topic_id,timestamp,substr(data,1,512) from messages where topic_id in ('+','.join('?' for _ in selected)+') order by timestamp'
    for mid,tid,recorded,blob in db.execute(sql,list(selected)):
     entry=selected[tid];e='<' if blob[1]==1 else '>';sec,ns,n=struct.unpack_from(e+'iII',blob,4)
     stamp=sec*1000000000+ns; pos=(16+n+3)//4*4
     if entry['type']=='geometry_msgs/msg/WrenchStamped':
      pos=(pos-4+7)//8*8+4;xyz=struct.unpack_from(e+'3d',blob,pos)
      entry['forces'].append([stamp,recorded,*xyz])
     else:entry['frames'].append([stamp,recorded,mid,name])
   limits=db.execute('select min(timestamp),max(timestamp) from messages').fetchone()
   result.append(dict(file=name,size=before.st_size,mtime=before.st_mtime_ns,start=limits[0],end=limits[1],topics=topics))
  else:
   for item in req['rows']:
    if item['file']!=name:continue
    blob=db.execute('select data from messages where id=?',(item['row'],)).fetchone()[0]
    e='<' if blob[1]==1 else '>';sec,ns,n=struct.unpack_from(e+'iII',blob,4)
    pos=(16+n+3)//4*4;h,w,k=struct.unpack_from(e+'III',blob,pos);pos+=12
    encoding=blob[pos:pos+k].rstrip(b'\0').decode();pos=(pos+k+1+3)//4*4
    step,size=struct.unpack_from(e+'II',blob,pos);pixels=blob[pos+8:pos+8+size]
    if encoding not in ('mono8','rgb8','bgr8') or size!=h*step:raise ValueError('Unsupported image '+encoding)
    channels=1 if encoding=='mono8' else 3;scale=max(1,(w+639)//640)
    nw=len(range(0,w,scale));nh=len(range(0,h,scale));buf=bytearray(nw*nh*channels)
    for j,y in enumerate(range(0,h,scale)):
     row=pixels[y*step:y*step+w*channels]
     for c in range(channels):buf[channels*nw*j+c:channels*nw*(j+1):channels]=row[c::channels*scale]
    result.append(dict(key=item['key'],w=nw,h=nh,encoding=encoding,pixels=base64.b64encode(zlib.compress(buf,1)).decode()))
 after=p.stat()
 if (before.st_size,before.st_mtime_ns)!=(after.st_size,after.st_mtime_ns):raise ValueError('Source changed while reading')
print(json.dumps(result,allow_nan=False))
'''
CAMERAS=[f'/cam{i}/color/image_raw' for i in range(3)]
IMAGES=CAMERAS+[f'/sharpa/{hand}/tactile/{f}/deformation' for hand in ('left','right') for f in FINGERS]
FORCES=[f'/sharpa/{hand}/tactile/{f}/wrench' for hand in ('left','right') for f in FINGERS]
FORCE_KEYS=FINGERS+['right_'+f for f in FINGERS]

def run(request, remote):
    request=dict(request,background=getattr(CONTEXT,'background',False),pinned_files=list(PINNED_FILES))
    if remote:
        sockets=Path(f'/run/user/{os.getuid()}/gvfsd-sftp')
        sock=next((p for p in sockets.iterdir() if p.is_socket()),None) if sockets.exists() else None
        cmd=['ssh','-T','-oBatchMode=yes','-oConnectTimeout=5']
        if sock:cmd+=['-S',str(sock),'-oControlMaster=no']
        target=os.environ.get('HARVEST_SSH_TARGET')
        if not target:raise RuntimeError('远端 bag 读取需要先设置 HARVEST_SSH_TARGET，例如 user@host')
        cmd += [target,shlex.join(['python3','-B','-c',WORKER])]
    else:cmd=['python3','-B','-c',WORKER]
    proc=subprocess.run(cmd,input=json.dumps(request),capture_output=True,text=True,timeout=600)
    if proc.returncode:raise RuntimeError(proc.stderr[-1200:])
    return json.loads(proc.stdout)

class Bag:
    def __init__(self,record,cache):
        self.record=record;self.remote=record['remote'];self.files=record['files']
        self.cache=cache;self.cache.mkdir(exist_ok=True,parents=True)
        path=cache/'index.json'
        valid=False
        if path.exists():
            self.raw=json.loads(path.read_text())
            live=run(dict(action='stat',files=self.files),self.remote)
            valid=([{k:r[k] for k in ['file','size','mtime']} for r in self.raw]==[{k:r[k] for k in ['file','size','mtime']} for r in live])
        manifest=cache/'index-topics.json'
        required=IMAGES+FORCES
        if not valid:
            self.raw=run(dict(action='index',files=self.files,topics=required),self.remote)
        else:
            prior=json.loads(manifest.read_text()) if manifest.exists() else list({t['topic'] for r in self.raw for t in r['topics']})
            missing=[topic for topic in required if topic not in prior]
            if missing:
                additional=run(dict(action='index',files=self.files,topics=missing),self.remote)
                for old,new in zip(self.raw,additional):
                    if any(old[k]!=new[k] for k in ['file','size','mtime']):raise ValueError('补读右手数据时源文件发生变化，请重新打开')
                    old['topics']=[t for t in old['topics'] if t['topic'] not in missing]+new['topics']
        tmp=path.with_suffix('.tmp');tmp.write_text(json.dumps(self.raw));tmp.replace(path)
        manifest.write_text(json.dumps(required))
        self.start=min(x['start'] for x in self.raw);self.end=max(x['end'] for x in self.raw)
        self.duration=(self.end-self.start)/1e9;self.frames={};self.force={}
        for file in self.raw:
            for t in file['topics']:
                self.frames.setdefault(t['topic'],[]).extend(t['frames'])
                self.force.setdefault(t['topic'],[]).extend(t['forces'])
        for rows in self.frames.values():rows.sort()
        for rows in self.force.values():rows.sort()
    def metadata(self):
        return dict(id=self.record['id'],path=self.record['path'],start_ns=str(self.start),duration=self.duration,
                    clock='消息 header 时间减去整个 bag 最早记录时间；每路独立取最近帧，显示实际时间差',
                    cameras=CAMERAS,images=IMAGES,force_topics=FORCES,finger_topics=topic_map(),finger_mapping_version=MAPPING_VERSION,
                    frame_times=[round((r[0]-self.start)/1e9,6) for r in self.frames.get(CAMERAS[0],[]) if self.start<=r[0]<=self.end],
                    streams={k:len(self.frames.get(k,[])) for k in IMAGES})
    def curves(self):
        # Keys always identify physical fingers. Apply topic mapping exactly once here.
        result={}
        for hand in ('left','right'):
            for finger in FINGERS:
                key=finger if hand=='left' else 'right_'+finger
                result[key]=[[(r[0]-self.start)/1e9,*r[2:5],math.sqrt(sum(v*v for v in r[2:5]))] for r in self.force.get(topic(hand,finger,'wrench'),[])]
        return result
    def images(self,t):
        target=self.start+round(t*1e9);requests=[];info={};answers={}
        for topic in IMAGES:
            rows=self.frames.get(topic,[])
            if not rows:info[topic]=dict(error='无该路数据');continue
            i=bisect.bisect_left(rows,[target]); candidates=rows[max(0,i-1):min(len(rows),i+1)]
            row=min(candidates,key=lambda r:abs(r[0]-target))
            actual=(row[0]-self.start)/1e9;delta=(row[0]-target)/1e6
            info[topic]=dict(time=actual,delta_ms=delta,recorded_time=(row[1]-self.start)/1e9)
            if abs(delta)>150:info[topic]['error']='最近帧超出150毫秒，未显示';continue
            key=f'v2-{IMAGES.index(topic)}-{row[0]}-{row[2]}'
            dest=self.cache/(key+('.png' if '/tactile/' in topic else '.jpg'))
            if dest.exists():
                answers[topic]=base64.b64encode(dest.read_bytes()).decode()
                stats=dest.with_suffix('.json')
                if stats.exists():info[topic].update(json.loads(stats.read_text()))
            else:requests.append(dict(key=topic,file=row[3],row=row[2],dest=str(dest)))
        if requests:
            decoded=run(dict(action='frames',files=list(dict.fromkeys(r['file'] for r in requests)),rows=requests),self.remote)
            for d in decoded:
                raw=zlib.decompress(base64.b64decode(d['pixels']));enc=d['encoding']
                im=Image.frombytes('L' if enc=='mono8' else 'RGB',(d['w'],d['h']),raw,'raw','BGR' if enc=='bgr8' else ('L' if enc=='mono8' else 'RGB'))
                if enc=='mono8':
                    values=list(im.getdata());info[d['key']]['raw_min']=min(values);info[d['key']]['raw_max']=max(values)
                    # Fixed perceptual palette, never normalized to the current image.
                    stops=[(0,(0,0,4)),(32,(29,16,69)),(64,(81,18,124)),(128,(183,55,121)),(192,(252,137,97)),(255,(252,253,191))]
                    palette=[]
                    for v in range(256):
                        i=next(i for i in range(len(stops)-1) if stops[i][0]<=v<=stops[i+1][0])
                        lo,a=stops[i];hi,b=stops[i+1];u=(v-lo)/(hi-lo)
                        palette.append(tuple(round(a[c]+u*(b[c]-a[c])) for c in range(3)))
                    im=Image.merge('RGB',tuple(im.point([rgb[c] for rgb in palette]) for c in range(3)))
                out=io.BytesIO();im.save(out,format='PNG' if enc=='mono8' else 'JPEG',**({} if enc=='mono8' else {'quality':86}));payload=out.getvalue()
                dest=Path(next(r['dest'] for r in requests if r['key']==d['key']))
                dest.write_bytes(payload)
                if enc=='mono8':dest.with_suffix('.json').write_text(json.dumps({k:info[d['key']][k] for k in ['raw_min','raw_max']}))
                answers[d['key']]=base64.b64encode(payload).decode()
        return dict(target=t,images={k:dict(**v,jpeg=answers.get(k),mime='image/png' if '/tactile/' in k else 'image/jpeg') for k,v in info.items()})
