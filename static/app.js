'use strict';
const $=id=>document.getElementById(id), fingers=['thumb','index','middle','ring','pinky'], names=['拇指','食指','中指','无名指','小指'], colors=['#62dac1','#72aefa','#f9c16b','#bca0ff','#fa8ba5'];
const eventNames={contact:'接触番茄',pull:'开始拉扯',detach:'确认摘下',slip:'摘下前滑脱 / 重抓',place_start:'开始放盘 / 松手',place:'入盘并松手完成',drop:'摘下后意外滑落'},tips={contact:'相机里左拇指首次碰到目标果。',pull:'合指后，手带着果实开始相对果串移动。',detach:'看见果梗分离，或单果开始独立运动。',slip:'尚未摘下时，果实逃出指间或张手重抓；与摘下后的掉落分开。',place_start:'到达盘格附近，开始下放或松手；离枝后的搬运仍属于夹持。',place:'果实已由盘支撑，手指松开，不再带果移动。',drop:'摘下后非计划地失去夹持并掉落；正常在盘内松手不算。'};
const rightNames={right_lift:'右手拎起番茄串',right_hold:'右手持续稳定拎持番茄串'},allEventNames={...eventNames,...rightNames};
let records=[],token='',meta=null,curves={},saved=[],recordId='',time=0,desired=0,playing=false,busy=false,generation=0,rowId=null,rangeStarts={},hasFrame=false,playTimer=null,chartRange=[0,1],dirty=false;
let currentKind='left_attempt';
let phaseAnalysis=null,analysisTimer=null,analysisGeneration=0,legacyLabels=null;
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const rounded=n=>Math.round(n*10)/10;
function message(text,error=false){$('status').textContent=text;$('status').classList.toggle('error',error);}
async function api(path,opts){const r=await fetch(path,opts);const d=await r.json();if(!r.ok)throw Error(d.error||'请求失败');return d;}
function panel(topic,title){return `<article class="image-panel" data-topic="${topic}"><h3>${title}${topic.startsWith('/cam')?`<button data-focus="${topic}" aria-label="放大 ${title}">放大</button>`:''}</h3><div class="image-wrap"><span class="empty">尚未载入</span><canvas class="frame" role="img" aria-label="${title}" hidden></canvas></div><div class="image-time">—</div></article>`;}
$('cameras').innerHTML=[0,1,2].map(i=>panel(`/cam${i}/color/image_raw`,['cam0 · 外部总览','cam1 · 右腕','cam2 · 左腕'][i])).join('');
$('cameras').onclick=e=>{const b=e.target.closest('[data-focus]');if(!b)return;const parent=b.closest('.image-panel'),same=parent.classList.contains('focused');document.querySelectorAll('#cameras .image-panel').forEach(p=>p.classList.remove('focused'));$('cameras').classList.toggle('focus-layout',!same);if(!same)parent.classList.add('focused');};
$('tactile').innerHTML=fingers.map((f,i)=>panel(`/sharpa/left/tactile/${f}/deformation`,names[i])).join('');
$('tactile-right').innerHTML='<p class="hint">打开 bag 后，按物理指名显示。</p>';
$('events').innerHTML=Object.entries(eventNames).map(([id,name])=>`<div class="event"><label for="${id}">${name}</label><input id="${id}" value="?" autocomplete="off"><div class="buttons"><button class="mark" data-event="${id}" data-action="point">取当前</button><button class="mark" data-event="${id}" data-action="start">区间起</button><button class="mark" data-event="${id}" data-action="end">区间止</button><button data-event="${id}" data-action="unknown">?</button><button data-event="${id}" data-action="none">无</button>${id==='slip'?'<button class="mark" data-event="slip" data-action="append">追加当前</button>':''}</div><small>${tips[id]}</small></div>`).join('');
$('right-events').innerHTML=Object.entries(rightNames).map(([id,name])=>`<div class="event"><label for="${id}">${name}</label><input id="${id}" value="?" placeholder="例如 4.0–10.0"><div class="buttons"><button class="mark" data-event="${id}" data-action="start">区间起</button><button class="mark" data-event="${id}" data-action="end">区间止</button><button data-event="${id}" data-action="unknown">?</button><button data-event="${id}" data-action="none">无</button>${id==='right_hold'?'<button class="mark" id="whole-right-hold">整条 bag</button>':''}</div></div>`).join('');
function annotationMode(){currentKind=$('annotation-kind').value;const right=$('annotation-kind').value==='right_cluster';$('left-fields').hidden=right;$('right-fields').hidden=!right;$('save').textContent=right?'保存右手粗标':'保存本次尝试';document.querySelector('.annotation h2').textContent=right?'右手果串粗标':'本次完整尝试';}

function form(kind=$('annotation-kind').value){return {id:rowId,bag_id:recordId,schema_version:3,annotation_kind:kind,camera:$('main-camera').value,target:$('target').value,...Object.fromEntries(Object.keys(allEventNames).map(k=>[k,((kind==='right_cluster')===k.startsWith('right_'))?$(k).value:'?'])),attempt_start:$('attempt_start').value===''?null:Number($('attempt_start').value),attempt_end:$('attempt_end').dataset.defaultEnd==='true'||$('attempt_end').value===''?null:Number($('attempt_end').value),right_hold_end_at_bag_end:$('right_hold').dataset.defaultEnd==='true',holding_confirmed:$('holding-confirmed').checked,legacy_labels:legacyLabels,result:$('result').value,notes:$('notes').value};}
function draft(){if(!recordId)return;try{localStorage.setItem('harvest-draft-'+recordId+'-'+currentKind,JSON.stringify(form()));dirty=true;scheduleAnalysis();}catch(e){$('save-status').textContent='草稿暂存失败，请及时点击保存：'+e.message;}}
function setForm(row={}){$('annotation-kind').value=row.annotation_kind||'left_attempt';annotationMode();analysisGeneration++;rowId=row.id||null;for(const id of ['target','notes','attempt_start','attempt_end'])$(id).value=row[id]??'';for(const id of Object.keys(allEventNames))$(id).value=row[id]||'?';legacyLabels=row.legacy_labels||((row.schema_version||1)<2&&row.result?{category:row.category,result:row.result}:null);$('result').value=['成功摘下并放入盘子','没有成功摘下','摘下后夹持滑落','待确认'].includes(row.result)?row.result:row.result==='未摘下'?'没有成功摘下':'待确认';$('holding-confirmed').checked=!!row.holding_confirmed;$('legacy-note').textContent=legacyLabels?'旧标注已保留：'+(legacyLabels.category||'')+' / '+(legacyLabels.result||'')+'。放盘和摘后掉落需要另外核看，保存后才更新此条。':'';$('main-camera').value=row.camera||'/cam0/color/image_raw';$('attempt_end').dataset.defaultEnd=row.attempt_end==null||row.defaulted_fields?.includes('attempt_end')?'true':'false';$('right_hold').dataset.defaultEnd=row.right_hold_end_at_bag_end?'true':'false';if(meta&&$('attempt_end').dataset.defaultEnd==='true')$('attempt_end').value=meta.duration.toFixed(1);if(meta)$('right_hold').placeholder='只填起点即默认到 '+meta.duration.toFixed(1)+' 秒';rangeStarts={};phaseAnalysis=null;dirty=false;$('save-status').textContent=rowId?'正在编辑已保存记录；保存将更新这一条。':currentKind==='right_cluster'?'新右手粗标：选任一个起止区间即可保存。':'新尝试：先标出完整尝试的起止时间。';renderAnalysis();scheduleAnalysis();draw();}
function stop(){playing=false;clearTimeout(playTimer);$('play').textContent='播放';}
function availability(){const ready=!!meta;for(const id of ['play','prev','next','seek','save'])$(id).disabled=!ready;document.querySelectorAll('.mark,[data-bound]').forEach(b=>b.disabled=!ready||!hasFrame||busy);}
function clearImages(text){document.querySelectorAll('.image-panel').forEach(p=>{p.querySelector('.frame').hidden=true;p.querySelector('.empty').hidden=false;p.querySelector('.empty').textContent=text;p.querySelector('.image-time').textContent='—';});}
function fmtTime(v){return v==null||v===''||!Number.isFinite(Number(v))?'?':Number(v).toFixed(1);}
function sequenceRecords(){const scope=$('sequence').value;return records.filter(r=>scope==='all'||scope.includes(r.id.split('__')[0]));}
function options(){const q=$('filter').value.toLowerCase(),selected=$('bags').value;$('bags').innerHTML=sequenceRecords().filter(r=>(r.label+' '+r.path).toLowerCase().includes(q)).map(r=>`<option value="${esc(r.id)}">${esc(r.label)}</option>`).join('');if([...$('bags').options].some(o=>o.value===selected))$('bags').value=selected;}
async function openBag(id,edit){
 if(!id)return;const requestedKind=currentKind;if(dirty)draft();stop();const gen=++generation;recordId=id;meta=null;curves={};phaseAnalysis=null;analysisGeneration++;time=desired=0;hasFrame=false;busy=false;clearImages('正在建立索引');availability();setForm({annotation_kind:requestedKind});
 try{let state;do{state=await api('/api/bag?id='+encodeURIComponent(id));if(gen!==generation)return;if(state.state==='error')throw Error(state.message);if(state.state!=='ready'){message(state.message||'正在加载');await new Promise(r=>setTimeout(r,800));}}while(state.state!=='ready');
 meta=state;if($('attempt_end').dataset.defaultEnd==='true')$('attempt_end').value=meta.duration.toFixed(1);$('right_hold').placeholder='只填起点即默认到 '+meta.duration.toFixed(1)+' 秒';$('tactile-right').innerHTML=fingers.map((f,i)=>{const source=meta.finger_topics.right[f].deformation;const suffix=source.split('/').slice(-2)[0];return panel(source,'右手 '+names[i]+' · '+suffix);}).join('');$('bag-path').textContent=meta.path;$('seek').max=meta.duration;$('seek').value=0;$('goto').max=meta.duration;$('clock-info').textContent='bag 起点 0 秒 · 全长 '+meta.duration.toFixed(1)+' 秒 · '+'每路显示实际取帧时间与偏差。空格播放，方向键逐帧。';
 curves=await api('/api/curves?id='+encodeURIComponent(id));if(gen!==generation)return;
 if(edit)setForm(edit);else{try{const d=localStorage.getItem('harvest-draft-'+id+'-'+requestedKind)||(requestedKind==='left_attempt'?localStorage.getItem('harvest-draft-'+id):null);if(d)setForm(JSON.parse(d));}catch(e){}}
 availability();message('已加载 · '+id+' · 左拇指触觉 '+(meta.streams['/sharpa/left/tactile/thumb/deformation']||0)+' 帧');
 await seek(edit?.attempt_start??0);scheduleAnalysis();draw();configurePrefetch();
 }catch(e){if(gen===generation){message('载入失败：'+e.message,true);clearImages('载入失败');}}
}
async function seek(value){if(!meta)return;desired=Math.max(0,Math.min(meta.duration,Number(value)||0));if(busy)return;await renderFrames();}
async function renderFrames(){
 const gen=generation,id=recordId;busy=true;availability();$('clock').title='正在读取下一组画面，保留当前画面直到就绪';
 try{let requested;do{
 requested=desired;const data=await api(`/api/frame?id=${encodeURIComponent(id)}&t=${requested}`);if(gen!==generation)return;
 if(requested!==desired)continue;
 const entries=await Promise.all(Object.entries(data.images).map(async([topic,d])=>{if(d.jpeg){const im=new Image();im.src='data:'+d.mime+';base64,'+d.jpeg;await im.decode();return [topic,d,im];}return [topic,d,null];}));if(gen!==generation)return;if(requested!==desired)continue;
 await new Promise(resolve=>requestAnimationFrame(()=>{if(gen!==generation){resolve();return;}
 for(const [topic,d,src] of entries){const p=[...document.querySelectorAll('.image-panel')].find(p=>p.dataset.topic===topic);const frame=p.querySelector('.frame'),empty=p.querySelector('.empty');frame.hidden=!src;empty.hidden=!!src;if(src){const im=src;if(frame.width!==im.naturalWidth||frame.height!==im.naturalHeight){frame.width=im.naturalWidth;frame.height=im.naturalHeight;}frame.getContext('2d').drawImage(im,0,0);}else empty.textContent=d.error||'无数据';p.querySelector('.image-time').textContent=d.time===undefined?'无该路记录':d.raw_max===undefined?`${d.time.toFixed(3)} s · ${d.delta_ms>=0?'+':''}${d.delta_ms.toFixed(1)} ms`:`${d.time.toFixed(1)}s · ${d.delta_ms>=0?'+':''}${d.delta_ms.toFixed(1)}ms\n形变 ${d.raw_min}–${d.raw_max}`;}
 resolve();}));
 time=requested;hasFrame=true;$('clock').textContent=time.toFixed(1)+' s';$('seek').value=time;$('goto').value=rounded(time);draw();
 }while(desired!==requested);
 }catch(e){if(gen===generation){stop();hasFrame=false;clearImages('取帧失败');message('取帧失败：'+e.message,true);}}
 finally{if(gen===generation){busy=false;$('clock').title='当前已显示画面的时间';availability();}}
}
async function tick(){if(!playing||!meta)return;const start=performance.now();await seek(time+.2*Number($('speed').value));if(!playing)return;if(time>=meta.duration){stop();return;}playTimer=setTimeout(tick,Math.max(0,200-(performance.now()-start)));}
$('play').onclick=()=>{if(playing)stop();else{playing=true;$('play').textContent='暂停';tick();}};
function lower(rows,value,key=x=>x){let lo=0,hi=rows.length;while(lo<hi){const mid=(lo+hi)>>1;if(key(rows[mid])<value)lo=mid+1;else hi=mid;}return lo;}
function frameStep(direction){stop();if(!meta)return;const ts=meta.frame_times;if(!ts.length)return;let i=lower(ts,time);if(direction<0)i--;else if(i<ts.length&&Math.abs(ts[i]-time)<.00001)i++;seek(ts[Math.max(0,Math.min(ts.length-1,i))]);}
$('prev').onclick=()=>frameStep(-1);$('next').onclick=()=>frameStep(1);
$('seek').oninput=()=>{stop();seek($('seek').value);};$('jump').onclick=()=>{stop();seek($('goto').value);};$('goto').onkeydown=e=>{if(e.key==='Enter')$('jump').click();};
$('open').onclick=()=>openBag($('bags').value);$('filter').oninput=options;
$('new').onclick=()=>{if(dirty&&!confirm('新建尝试会清空当前未保存表单，继续吗？'))return;setForm({annotation_kind:currentKind});draft();};
function markEvent(e){const b=e.target.closest('[data-event]');if(!b)return;const id=b.dataset.event,a=b.dataset.action,t=rounded(time).toFixed(1);if(a==='unknown'){$(id).dataset.defaultEnd='false';$(id).value='?';delete rangeStarts[id];}else if(a==='none'){$(id).dataset.defaultEnd='false';$(id).value='无';delete rangeStarts[id];}else if(!hasFrame||busy)return;else if(a==='start'){rangeStarts[id]=t;$(id).value=id==='right_hold'?t+'–'+meta.duration.toFixed(1):t;if(id==='right_hold')$(id).dataset.defaultEnd='true';$('save-status').textContent=allEventNames[id]+'区间起点已取 '+t+' 秒，请定位终点后点“区间止”。';}else if(a==='end'){if(rangeStarts[id]===undefined){$('save-status').textContent='请先点“区间起”。';return;}if(Number(t)<Number(rangeStarts[id])){$('save-status').textContent='区间终点不能早于起点。';return;}$(id).value=rangeStarts[id]+'–'+t;if(id==='right_hold')$(id).dataset.defaultEnd='false';delete rangeStarts[id];}else if(a==='append')$(id).value=['?','无',''].includes($(id).value)?t:$(id).value+';'+t;else {$(id).value=t;delete rangeStarts[id];}draft();draw();};
$('events').onclick=markEvent;$('right-events').onclick=markEvent;
$('whole-right-hold').onclick=e=>{e.stopPropagation();if(!meta)return;$('right_hold').value='0.0–'+(Math.floor(meta.duration*10)/10).toFixed(1);$('right_hold').dataset.defaultEnd='true';delete rangeStarts.right_hold;draft();draw();};
$('annotation-kind').onchange=()=>{const next=$('annotation-kind').value;let restored={};try{if(recordId)localStorage.setItem('harvest-draft-'+recordId+'-'+currentKind,JSON.stringify(form(currentKind)));const d=recordId&&localStorage.getItem('harvest-draft-'+recordId+'-'+next);if(d)restored=JSON.parse(d);}catch(e){}setForm({...restored,annotation_kind:next});draft();};
document.querySelectorAll('[data-bound]').forEach(b=>b.onclick=()=>{$(b.dataset.bound).value=rounded(time).toFixed(1);$(b.dataset.bound).dataset.defaultEnd='false';draft();draw();});
document.querySelectorAll('.annotation input,.annotation textarea,.annotation select').forEach(el=>el.addEventListener('input',()=>{if(el.id in allEventNames)delete rangeStarts[el.id];if(el.id==='attempt_end'||el.id==='right_hold')el.dataset.defaultEnd='false';draft();draw();}));
$('save').onclick=async()=>{stop();if(Object.keys(rangeStarts).some(k=>k!=='right_hold')){$('save-status').textContent='有尚未选定终点的事件区间，请先完成或改填 ?。';return;}try{const row=await api('/api/annotations',{method:'POST',headers:{'Content-Type':'application/json','X-Workbench-Token':token},body:JSON.stringify(form())});rowId=row.id;dirty=false;try{localStorage.setItem('harvest-draft-'+recordId+'-'+currentKind,JSON.stringify(row));}catch(e){}$('save-status').textContent='已保存到本机独立标注文件。';phaseAnalysis=row.analysis;renderAnalysis();draw();await refreshSaved();}catch(e){$('save-status').textContent='保存失败：'+e.message;}};
async function refreshSaved(){saved=await api('/api/annotations');$('count').textContent=saved.length;$('saved').innerHTML=saved.map((r,i)=>`<tr><td>${r.annotation_kind==='right_cluster'?'右手粗标 · ':''}${esc(r.bag_id)}<br><small>${fmtTime(r.attempt_start)}–${fmtTime(r.attempt_end)} s</small></td><td>${esc(r.target)}</td>${Object.keys(allEventNames).map(k=>`<td>${esc(r[k])}</td>`).join('')}<td>${esc(r.result)}</td><td><button data-edit="${i}">查看 / 编辑</button></td></tr>`).join('');$('coverage').innerHTML=['成功摘下并放入盘子','没有成功摘下','摘下后夹持滑落','待确认'].map(c=>`<span>${c}：${saved.filter(r=>r.result===c).length||'缺'}</span>`).join('')+`<span>右手果串粗标：${saved.filter(r=>r.annotation_kind==='right_cluster').length}</span>`;}
$('saved').onclick=e=>{const b=e.target.closest('[data-edit]');if(!b)return;const row=saved[Number(b.dataset.edit)];if(dirty&&!confirm('将载入保存的记录，当前未保存表单暂存在浏览器中。继续吗？'))return;$('filter').value='';if(!sequenceRecords().some(r=>r.id===row.bag_id))$('sequence').value='all';options();$('bags').value=row.bag_id;if(recordId===row.bag_id&&meta){setForm(row);seek(row.attempt_start);}else openBag(row.bag_id,row);};
function series(){
 const mode=$('force-mode').value,hand=$('force-hand').value,hands=hand==='both'?['left','right']:[hand],result=[];
 for(const h of hands){const prefix=h==='right'?'right_':'',title=h==='right'?'右':'左',dash=hand==='both'&&h==='right';
 if(mode==='all')fingers.forEach((f,i)=>result.push({name:title+names[i],color:colors[i],rows:curves[prefix+f]||[],column:4,dash}));
 else [1,2,3,4].forEach((column,i)=>result.push({name:title+['Fx','Fy','Fz','|F|'][i],color:colors[i],rows:curves[prefix+mode]||[],column,dash}));
 }return result;
}
function nearestValue(rows){const i=lower(rows,time,r=>r[0]);const candidates=rows.slice(Math.max(0,i-1),Math.min(rows.length,i+1));return candidates.sort((a,b)=>Math.abs(a[0]-time)-Math.abs(b[0]-time))[0];}
function draw(){
 const canvas=$('chart'),ctx=canvas.getContext('2d');const w=canvas.clientWidth,h=165,dpr=window.devicePixelRatio||1;canvas.width=w*dpr;canvas.height=h*dpr;ctx.scale(dpr,dpr);ctx.clearRect(0,0,w,h);if(!meta){ctx.fillStyle='#8da4bf';ctx.fillText('打开 bag 后显示原始力曲线',30,100);return;}
 let lo=0,hi=meta.duration;if($('follow').checked){lo=Math.max(0,time-5);hi=Math.min(meta.duration,time+5);}chartRange=[lo,hi];const ss=series();let min=0,max=0;
 for(const s of ss)for(const r of s.rows)if(r[0]>=lo&&r[0]<=hi){min=Math.min(min,r[s.column]);max=Math.max(max,r[s.column]);}
 if(max-min<1e-6)max=min+1;const pad=(max-min)*.12;min=$('force-mode').value==='all'?0:min-pad;max+=pad;
 const left=56,right=w-15,top=18,bottom=h-32,x=t=>left+(t-lo)/(hi-lo||1)*(right-left),y=v=>bottom-(v-min)/(max-min)*(bottom-top);
 ctx.font='12px system-ui';ctx.fillStyle='#91a6c0';ctx.fillText('N',3,12);ctx.lineWidth=1;
 for(let i=0;i<=4;i++){const v=min+(max-min)*i/4,yy=y(v);ctx.strokeStyle='#29394e';ctx.beginPath();ctx.moveTo(left,yy);ctx.lineTo(right,yy);ctx.stroke();ctx.fillStyle='#91a6c0';ctx.fillText(v.toFixed(2),1,yy+4);const t=lo+(hi-lo)*i/4;ctx.fillText(t.toFixed(1)+'s',x(t)-12,h-10);}
 for(const phase of phaseAnalysis?.phases||[]){const a=Math.max(lo,phase.start),b=Math.min(hi,phase.end);if(b>a){ctx.fillStyle=phase.color+'1c';ctx.fillRect(x(a),top,x(b)-x(a),bottom-top);}}
 for(const s of ss){ctx.setLineDash(s.dash?[5,4]:[]);ctx.strokeStyle=s.color;ctx.lineWidth=s.name===names[0]?1.7:1.2;ctx.beginPath();let last=null;for(const r of s.rows){if(r[0]<lo||r[0]>hi){last=null;continue;}if(last===null||r[0]-last>.15)ctx.moveTo(x(r[0]),y(r[s.column]));else ctx.lineTo(x(r[0]),y(r[s.column]));last=r[0];}ctx.stroke();}ctx.setLineDash([]);
 for(const id of Object.keys(allEventNames)){for(const part of $(id).value.split(';')){if(!/^\d+(\.\d)?(–\d+(\.\d)?)?$/.test(part))continue;const nums=part.split('–').map(Number);if(nums.length===2){ctx.fillStyle='#ffffff0c';ctx.fillRect(x(Math.max(lo,nums[0])),top,Math.max(0,x(Math.min(hi,nums[1]))-x(Math.max(lo,nums[0]))),bottom-top);}for(const n of nums)if(n>=lo&&n<=hi){ctx.strokeStyle='#a9b7cd';ctx.setLineDash([3,5]);ctx.beginPath();ctx.moveTo(x(n),top);ctx.lineTo(x(n),bottom);ctx.stroke();ctx.setLineDash([]);}}}
 ctx.strokeStyle='#f4f8ff';ctx.lineWidth=1.5;ctx.beginPath();ctx.moveTo(x(time),top);ctx.lineTo(x(time),bottom);ctx.stroke();ctx.fillStyle='#f4f8ff';ctx.fillText(time.toFixed(1)+' s',Math.min(right-40,Math.max(left,x(time)+5)),top+10);
 $('legend').innerHTML=ss.map(s=>`<span style="color:${s.color}">● ${s.name}</span>`).join('');$('force-values').innerHTML=ss.map(s=>{const r=nearestValue(s.rows),ok=r&&Math.abs(r[0]-time)<=.15;return `<span style="color:${s.color}">${s.name} ${ok?r[s.column].toFixed(3)+' N':'无同步数据'}</span>`;}).join('');
}
$('chart').onclick=e=>{if(!meta)return;const rect=$('chart').getBoundingClientRect(),ratio=Math.max(0,Math.min(1,(e.clientX-rect.left-56)/(rect.width-71)));stop();seek(chartRange[0]+ratio*(chartRange[1]-chartRange[0]));};
$('holding-confirmed').onchange=()=>{draft();};
$('force-hand').onchange=draw;$('force-mode').onchange=draw;$('follow').onchange=draw;window.addEventListener('resize',draw);
document.addEventListener('keydown',e=>{if(/INPUT|TEXTAREA|SELECT|BUTTON/.test(e.target.tagName)||e.ctrlKey||e.altKey||e.metaKey)return;if(e.code==='Space'){e.preventDefault();if(meta)$('play').click();}if(e.code==='ArrowLeft'){e.preventDefault();frameStep(-1);}if(e.code==='ArrowRight'){e.preventDefault();frameStep(1);}});

function scheduleAnalysis(){clearTimeout(analysisTimer);analysisTimer=setTimeout(updateAnalysis,450);}
async function updateAnalysis(){if(!meta)return;const gen=++analysisGeneration;try{const result=await api('/api/analyze',{method:'POST',headers:{'Content-Type':'application/json','X-Workbench-Token':token},body:JSON.stringify(form())});if(gen!==analysisGeneration)return;phaseAnalysis=result;renderAnalysis();draw();}catch(e){$('analysis-warnings').textContent='分析未更新：'+e.message;}}
function renderAnalysis(){
 const value=n=>n===null||n===undefined?'—':n.toFixed(3);
 $('analysis-warnings').textContent=phaseAnalysis?.warnings?.join(' ')||'补标事件后自动更新。待核看的夹持区间不自动认定为稳定。';
 $('phase-strip').innerHTML=(phaseAnalysis?.phases||[]).map(p=>`<span style="background:${p.color}22;border-color:${p.color}">${esc(p.name)} ${p.start.toFixed(1)}–${p.end.toFixed(1)}s</span>`).join('');
 $('phase-analysis').innerHTML=phaseAnalysis?.phases?.length?'<table><thead><tr><th>相机阶段</th><th>时间 / 时长</th><th>对应手拇指平均力</th><th>对应手拇指峰值力</th><th>有效覆盖</th></tr></thead><tbody>'+phaseAnalysis.phases.map(p=>{const f=p.force[p.hand==='right'?'right_thumb':'thumb']||{};return `<tr><td>${esc(p.name)}</td><td>${p.start.toFixed(1)}–${p.end.toFixed(1)}s / ${p.duration.toFixed(1)}s</td><td>${value(f.mean_n)} N</td><td>${value(f.peak_n)} N</td><td>${((f.coverage||0)*100).toFixed(1)}%</td></tr>`;}).join('')+'</tbody></table>':(currentKind==='right_cluster'?'<p class="hint">选定右手拎起或持续稳定拎持区间后，会显示对应的右手力统计。</p>':'<p class="hint">还没有足够明确的阶段边界。不会用尝试结束时间代替未知的摘下或放盘时刻。</p>');
 $('event-analysis').innerHTML=phaseAnalysis?.event_forces?.length?'<table><thead><tr><th>事件</th><th>时间</th><th>对应手拇指事件力</th></tr></thead><tbody>'+phaseAnalysis.event_forces.map(e=>`<tr><td>${esc(e.name)}</td><td>${e.start.toFixed(1)}${e.end!==e.start?'–'+e.end.toFixed(1):''}s</td><td>${value(e.force[e.hand==='right'?'right_thumb':'thumb']?.force_n)} N${e.start!==e.end?'（区间中点附近）':''}</td></tr>`).join('')+'</tbody></table>':'';
}
$('analyze').onclick=updateAnalysis;

function showPrefetch(data){
 const labels={loading:'正在准备',ready:'已就绪',queued:'排队',error:'失败'};
 const parts=(data.items||[]).map(r=>r.id+' '+(labels[r.state]||r.state)+(r.state==='error'?'（'+r.message+'）':''));
 $('prefetch-status').textContent=(!data.enabled?'已暂停新增预加载；正在准备的条目完成后停止。':parts.join('；')||'后续条目已准备，或已到此顺序末尾。');
}
async function configurePrefetch(){if(!meta)return;try{const data=await api('/api/prefetch',{method:'POST',headers:{'Content-Type':'application/json','X-Workbench-Token':token},body:JSON.stringify({anchor:recordId,scope:$('sequence').value,count:Number($('prefetch-count').value),enabled:$('prefetch-enabled').checked})});showPrefetch(data);}catch(e){$('prefetch-status').textContent='预加载：'+e.message;}}
async function pollPrefetch(){if(!meta)return;try{showPrefetch(await api('/api/prefetch'));}catch(e){}}
setInterval(pollPrefetch,2500);
$('prefetch-enabled').onchange=configurePrefetch;$('prefetch-count').onchange=configurePrefetch;$('sequence').onchange=()=>{options();configurePrefetch();};
async function adjacentBag(delta){const ids=sequenceRecords().map(r=>r.id),i=ids.indexOf(recordId||$('bags').value),id=ids[i+delta];if(!id){message(delta>0?'已到当前顺序末尾':'已到当前顺序开头');return;}if(dirty&&!confirm('当前尝试尚未保存，草稿已暂存浏览器。切换 bag 吗？'))return;$('filter').value='';options();$('bags').value=id;await openBag(id);}
$('previous-bag').onclick=()=>adjacentBag(-1);$('next-bag').onclick=()=>adjacentBag(1);

window.addEventListener('beforeunload',()=>{if(dirty)draft();});
(async()=>{try{const data=await api('/api/records');records=data.records;token=data.token;options();availability();await refreshSaved();draw();}catch(e){message(e.message,true);}})();
