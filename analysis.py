"""Camera-defined task events and gap-aware force summaries (no outcome inference)."""
import math
import re
from finger_mapping import MAPPING_VERSION
LEFT_EVENTS=['contact','pull','detach','slip','place_start','place','drop']
RIGHT_EVENTS=['right_lift','right_hold']
EVENTS=LEFT_EVENTS+RIGHT_EVENTS
RESULTS=['成功摘下并放入盘子','没有成功摘下','摘下后夹持滑落','待确认']
EVENT_NAMES={'contact':'接触番茄','pull':'开始拉扯','detach':'确认摘下','slip':'摘下前滑脱/重抓','place_start':'开始放盘/松手','place':'入盘并松手完成','drop':'摘下后意外滑落','right_lift':'右手拎起番茄串','right_hold':'右手持续稳定拎持番茄串'}

def upgrade(row):
    """Display adapter only. Never rewrites existing annotations on disk."""
    row=dict(row)
    if row.get('schema_version',1)<2:
        row['legacy_labels']={k:row.get(k) for k in ['category','result','schema_version']}
        row['result']='没有成功摘下' if row.get('result')=='未摘下' else '待确认'
        row['needs_review']=row['result']=='待确认'
    for k in EVENTS:row.setdefault(k,'?')
    row.setdefault('holding_confirmed',False)
    return row

def apply_defaults(row,duration):
    row=dict(row);defaults=[];end=f'{duration:.1f}'
    if row.get('annotation_kind','left_attempt')=='left_attempt' and row.get('attempt_end') in (None,''):
        row['attempt_end']=duration;defaults.append('attempt_end')
    value=str(row.get('right_hold','?')).strip().replace('—','–').replace('-','–')
    if value not in ('?','无',''):
        parts=[]
        for part in value.split(';'):
            part=part.strip()
            if re.fullmatch(r'\d+(?:\.\d)?(?:–)?',part):
                part=part.rstrip('–')+'–'+end;defaults.append('right_hold_end')
            parts.append(part)
        row['right_hold']=';'.join(parts)
    if row.get('right_hold_end_at_bag_end') and 'right_hold_end' not in defaults:defaults.append('right_hold_end')
    row['defaulted_fields']=defaults
    return row

def times(text):
    if not text or text in ('?','无'):return []
    return [tuple(map(float,part.split('–'))) for part in text.split(';')]

def force_summary(rows,a,b):
    """Time-weighted |F|, interpolated only between samples <=150ms apart."""
    integral=covered=0.;peak=None;count=0
    for r in rows:
        if a<=r[0]<=b and math.isfinite(r[4]):peak=r[4] if peak is None else max(peak,r[4]);count+=1
    for left,right in zip(rows,rows[1:]):
        dt=right[0]-left[0]
        if not 0<dt<=.15 or not all(math.isfinite(r[4]) for r in (left,right)):continue
        lo=max(a,left[0]);hi=min(b,right[0])
        if hi<=lo:continue
        f0=left[4]+(right[4]-left[4])*(lo-left[0])/dt
        f1=left[4]+(right[4]-left[4])*(hi-left[0])/dt
        integral+=(hi-lo)*(f0+f1)/2;covered+=hi-lo
        peak=max(f0,f1,peak if peak is not None else -math.inf)
    return dict(mean_n=integral/covered if covered else None,peak_n=peak,coverage=covered/(b-a) if b>a else 0,samples=count)

def analyze(row,curves):
    events={k:times(row.get(k,'?')) for k in EVENTS};phases=[];warnings=[]
    def first(k):return events[k][0] if events[k] else None
    def stage(name,start,end,color,hand='left'):
        if start is None or end is None:return
        # Uncertain event brackets are excluded from the adjacent phase summaries.
        a=start[-1];b=end[0]
        if b<=a:
            warnings.append(name+'边界重叠或顺序不清，未计算此阶段');return
        if row.get('attempt_start') is not None and a<row['attempt_start']-.05 or row.get('attempt_end') is not None and b>row['attempt_end']+.05:
            warnings.append(name+'超出本次尝试范围，未计算');return
        phases.append(dict(name=name,start=a,end=b,duration=b-a,color=color,hand=hand,
                           force={f:force_summary(rows,a,b) for f,rows in curves.items()}))
    contact,pull,detach,place_start,place,drop=[first(k) for k in ['contact','pull','detach','place_start','place','drop']]
    stage('接触/合指',contact,pull,'#72aefa')
    pull_ends=[v for v in [detach,first('slip')] if v and (not pull or v[0]>pull[-1])]
    stage('拉扯',pull,min(pull_ends,key=lambda x:x[0]) if pull_ends else None,'#f9c16b')
    hold_ends=[v for v in [place_start,drop] if v and (not detach or v[0]>detach[-1])]
    stage('稳定夹持（已核看）' if row.get('holding_confirmed') else '离枝夹持/搬运（待核看）',detach,min(hold_ends,key=lambda x:x[0]) if hold_ends else None,'#62dac1')
    stage('放盘/松手',place_start,place,'#bca0ff')
    if detach and not hold_ends:warnings.append('摘下后的结束边界未明确：补标开始放盘或意外滑落，才能分开夹持阶段。')
    if place and not place_start:warnings.append('已标入盘完成，尚缺开始放盘时间；不会把放盘过程并入稳定夹持。')
    if row.get('result')=='成功摘下并放入盘子' and (not detach or not place):warnings.append('选择了放盘成功，但摘下或入盘完成事件尚未确认。')
    if row.get('result')=='摘下后夹持滑落' and (not detach or not drop):warnings.append('选择了摘下后滑落，但摘下或意外滑落事件尚未确认。')
    if row.get('result')=='没有成功摘下' and detach:warnings.append('结果为未摘下，但已填写确认摘下时间，请核对二者。')
    for key,color in [('right_lift','#ffad66'),('right_hold','#7ed3e8')]:
        for span in events[key]:
            if len(span)==2:stage(EVENT_NAMES[key],(span[0],),(span[1],),color,'right')
    event_forces=[]
    for k,spans in events.items():
        for span in spans:
            t=sum(span)/len(span);values={}
            for f,rows in curves.items():
                nearest=min(rows,key=lambda r:abs(r[0]-t)) if rows else None
                values[f]=dict(force_n=nearest[4],time=nearest[0],offset_ms=(nearest[0]-t)*1000) if nearest and abs(nearest[0]-t)<=.15 else None
            event_forces.append(dict(event=k,name=EVENT_NAMES[k],hand='right' if k in RIGHT_EVENTS else 'left',start=span[0],end=span[-1],representative_time=t,force=values))
    return dict(phases=phases,event_forces=event_forces,warnings=warnings,force_unit='N',finger_mapping_version=MAPPING_VERSION,method='Camera-defined boundaries; uncertain brackets excluded; mean is time-weighted; gaps >150ms excluded; no automatic outcome classification')
