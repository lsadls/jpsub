let W=0,H=0,DUR=0;  // 由 /api/boot 填充(模板不再内联数据)
const cv=document.getElementById('cv'),ctx=cv.getContext('2d');
const ov=document.getElementById('overlay'),msg=document.getElementById('msg');
let masks=[], t=0, img=null, drag=null, hover=null, applying=false;
let detectStream=null;  // 检测通道只需一条连接
const $=id=>document.getElementById(id);
const esc=s=>s.replace(/&/g,'&amp;').replace(/</g,'&lt;');
const fmt=s=>`${Math.floor(s/60)}:${(s%60).toFixed(1).padStart(4,'0')}`;
const parseT=s=>{s=s.trim();if(/^\d+(\.\d+)?$/.test(s))return+s;
  const p=s.split(':');if(p.length>3)return NaN;
  return p.reduce((a,v)=>a*60+(+v||0),0)};
const vid=$('vid');
let vidOk=true, fetching=false, pendingT=null;
async function loadFrameHttp(){  // 浏览器解不动视频时的回退:HTTP 抽帧(单飞+尾随)
  if(fetching){pendingT=t;return}
  fetching=true;
  const im=new Image();im.src='/frame?t='+t.toFixed(3);
  try{await im.decode();img=im;draw();}catch(e){}
  fetching=false;
  if(pendingT!==null){pendingT=null;loadFrameHttp()}
}
function loadFrame(){  // 优先 video 元素 seek:原生解码,长按方向键画面连续跟随
  if(!vidOk){loadFrameHttp();return}
  if(vid.readyState<1)return;
  if(vid.seeking){vid._pend=t;return}  // seek 中:记下最新时刻,完成后立刻补一次,不再叠加打断
  vid.currentTime=Math.min(t,vid.duration-0.001);
}
vid.onerror=()=>{vidOk=false;loadFrameHttp()};
vid.addEventListener('loadeddata',()=>{if(vidOk)draw()});
vid.addEventListener('seeked',()=>{
  if(!vidOk)return;
  draw();
  if(vid._pend!=null){  // seek 期间有新时刻:立即补 seek 并绘制,长按时逐帧连续
    const p=vid._pend;vid._pend=null;
    vid.currentTime=Math.min(p,vid.duration-0.001);
  }
});
function active(m){return m.start<=t&&t<=m.end}
function sc(){return cv.getBoundingClientRect().width/W}
const imgCache={};
function imgFor(name){
  if(!imgCache[name]){const im=new Image();im.src='/img?name='+encodeURIComponent(name);imgCache[name]=im}
  return imgCache[name];
}
const scratch=document.createElement('canvas');  // 尺寸在 boot 后设置  // 复用,避免每帧新建大 canvas 拖慢 GC
function draw(){
  const src=vidOk&&vid.readyState>=2?vid:img;
  if(!src)return;
  const tmp=scratch;
  tmp.getContext('2d').drawImage(src,0,0,W,H);
  for(const m of masks){ if(!active(m)||m.effect==='cut')continue;
    const e=m.effect;
    const PAD=2;  // 效果区外扩:绿色边框整条落在打码内容上,不遮盖边缘判断是否漏盖
    if(e==='blur'||e.startsWith('blur:')){
      const req=parseFloat((e.split(':')[1]||20));
      const r=Math.max(2,Math.min(58,req,Math.floor(Math.min(m.w,m.h)/5)));
      const sub=document.createElement('canvas');sub.width=m.w+PAD*2;sub.height=m.h+PAD*2;
      sub.getContext('2d').drawImage(tmp,m.x-PAD,m.y-PAD,m.w+PAD*2,m.h+PAD*2,0,0,m.w+PAD*2,m.h+PAD*2);
      const c=tmp.getContext('2d');c.save();c.filter=`blur(${r}px)`;
      c.drawImage(sub,m.x-PAD,m.y-PAD);c.restore();
    }else if(e.startsWith('color:')){
      tmp.getContext('2d').fillStyle='#'+e.slice(6);
      tmp.getContext('2d').fillRect(m.x-PAD,m.y-PAD,m.w+PAD*2,m.h+PAD*2);
    }else{
      const im=imgFor(e);
      if(im.complete&&im.naturalWidth)tmp.getContext('2d').drawImage(im,m.x,m.y,m.w,m.h);
      else im.decode().then(draw).catch(()=>{});
    }
    const c=tmp.getContext('2d');
    c.strokeStyle='#0f0';c.strokeRect(m.x,m.y,m.w,m.h);
    c.font='bold 22px sans-serif';
    c.fillStyle='#0f0';c.strokeStyle='#000';c.lineWidth=3;c.textBaseline='top';
    const idx=masks.indexOf(m)+1;
    c.strokeText(idx,m.x+4,m.y+4);c.fillText(idx,m.x+4,m.y+4);
  }
  if(hover){const c=tmp.getContext('2d');c.strokeStyle='#f44';c.setLineDash([5,3]);
    c.strokeRect(Math.min(hover[0],hover[2]),Math.min(hover[1],hover[3]),
      Math.abs(hover[2]-hover[0]),Math.abs(hover[3]-hover[1]));c.setLineDash([]);}
  ctx.canvas.width=W;ctx.canvas.height=H;ctx.drawImage(tmp,0,0);
}
function syncAct(){
  const rows=$('list').querySelectorAll('tr');
  rows.forEach((tr,i)=>{ if(!i)return;
    tr.classList.toggle('act',active(masks[i-1]));});
}
function syncList(){
  const tb=$('list');tb.innerHTML='<tr><th>#</th><th>时间</th><th>区域</th><th>效果</th><th></th></tr>';
  masks.forEach((m,i)=>{
    const tr=document.createElement('tr');if(active(m))tr.className='act';
    let eff;
    if(m.effect==='cut')eff=`<span style=color:#f88>裁掉</span>`;
    else if(m.effect==='mute')  // 静音(音频)条目:滑动条调该段音量倍率
      eff=`<span style=color:#fc6>静音</span> <input type=range class=vol data-i=${i} min=0 max=2 step=0.05 value=${m.vol??0}`+
          ` style="width:80px;vertical-align:middle" title=该段音量倍率><span class=volt>${(m.vol??0).toFixed(2)}</span>`;
    else if(m.effect==='blur'||m.effect.startsWith('blur:'))
      eff=`模糊 <input type=number class=effb data-i=${i} min=2 max=58 value=${m.effect.split(':')[1]||20} style=width:52px title=模糊强度>`;
    else if(m.effect.startsWith('color:'))
      eff=`<input type=color class=effc data-i=${i} value=#${m.effect.split(':')[1].replace('#','')} title=纯色>`;
    else eff=`<span title=${esc(m.effect)}>图片:${esc(m.effect.split('/').pop())}</span>`;
    tr.innerHTML=`<td class=num data-i=${i} title=点击跳转>${i+1}</td>`+
      `<td><input value='${fmt(m.start)}' data-k=start data-i=${i} style=width:64px>`+
      `<button class=st data-i=${i} title=设为当前时间>←起</button>`+
      ` ~ <input value='${fmt(m.end)}' data-k=end data-i=${i} style=width:64px>`+
      `<button class=st data-i=${i} data-k=end title=设为当前时间>止→</button></td>`+
      `<td>${m.effect==='cut'?'—':`${m.x},${m.y} ${m.w}×${m.h}`}</td><td>${eff}</td>`+
      `<td class=del data-i=${i}>✕</td>`;
    tb.appendChild(tr);
  });
  tb.querySelectorAll('input[type=text]').forEach(inp=>inp.onchange=()=>{
    const v=parseT(inp.value);if(!isNaN(v))masks[+inp.dataset.i][inp.dataset.k]=v;
    syncList();draw();markDirty();});
  tb.querySelectorAll('input.vol').forEach(inp=>{
    const upd=()=>{const m=masks[+inp.dataset.i];m.vol=+inp.value;
      inp.nextElementSibling.textContent=(+inp.value).toFixed(2);};
    inp.oninput=upd;
    inp.onchange=()=>{upd();markDirty();};});
  tb.querySelectorAll('input.effb').forEach(inp=>inp.onchange=()=>{
    masks[+inp.dataset.i].effect='blur:'+(+inp.value||20);markDirty();});
  tb.querySelectorAll('input.effc').forEach(inp=>inp.onchange=()=>{
    masks[+inp.dataset.i].effect='color:'+inp.value.slice(1);markDirty();});
  tb.querySelectorAll('button.st').forEach(b=>b.onclick=()=>{
    masks[+b.dataset.i][b.dataset.k||'start']=+t.toFixed(2);
    syncList();draw();markDirty();});
  // 点击列表行跳转时间轴到该条目开始(输入框/按钮/删除除外)
  tb.querySelectorAll('tr:not(:first-child)').forEach(tr=>{
    tr.onclick=e=>{
      if(e.target.closest('input,button,.del'))return;
      const i=[...tb.rows].indexOf(tr)-1;
      const m=masks[i];if(!m)return;
      setT(m.start);draw();
    };
  });
  tb.querySelectorAll('.del').forEach(d=>d.onclick=()=>{masks.splice(+d.dataset.i,1);syncList();draw();markDirty();});
  tb.querySelectorAll('.num').forEach(n=>n.onclick=()=>{setT(masks[+n.dataset.i].start)});
}
let act=null, actMode=null, actOff=null;
ov.oncontextmenu=e=>e.preventDefault();
ov.onpointerdown=e=>{
  const r=cv.getBoundingClientRect(),s=sc();
  const px=(e.clientX-r.left)/s, py=(e.clientY-r.top)/s;
  const hit=masks.find(m=>active(m)&&px>=m.x&&px<=m.x+m.w&&py>=m.y&&py<=m.y+m.h);
  if(hit&&(e.button===0||e.button===2)){
    act=hit; actMode=e.button===0?'move':'resize';
    actOff=[px-hit.x,py-hit.y]; hover=null;
  }else if(e.button===0){
    act=null; actMode='new';
    drag=[px,py];hover=[...drag,...drag];
  }else return;
  ov.setPointerCapture(e.pointerId);
};
ov.onpointermove=e=>{
  const r=cv.getBoundingClientRect(),s=sc();
  const px=(e.clientX-r.left)/s, py=(e.clientY-r.top)/s;
  if(act&&actMode==='move'){act.x=Math.round(Math.max(0,Math.min(W-act.w,px-actOff[0])));
    act.y=Math.round(Math.max(0,Math.min(H-act.h,py-actOff[1])));draw()}
  else if(act&&actMode==='resize'){
    act.w=Math.round(Math.max(4,Math.min(W-act.x,px-act.x)));
    act.h=Math.round(Math.max(4,Math.min(H-act.y,py-act.y)));draw()}
  else if(drag){hover=[drag[0],drag[1],px,py];draw()}
};
ov.onpointerup=e=>{
  if(act){syncList();markDirty();act=null;actMode=null;return}
  if(!drag)return;
  const s=sc();
  const p2=[(e.clientX-cv.getBoundingClientRect().left)/s,(e.clientY-cv.getBoundingClientRect().top)/s];
  const x0=Math.min(drag[0],p2[0]),y0=Math.min(drag[1],p2[1]),w=Math.abs(p2[0]-drag[0]),h=Math.abs(p2[1]-drag[1]);
  drag=null;hover=null;
  if(w<5||h<5){draw();return}
  const eff=document.querySelector('input[name=eff]:checked').value;
  const me={start:+t.toFixed(2),end:+(t+5).toFixed(2),
    x:Math.max(0,Math.round(x0)),y:Math.max(0,Math.round(y0)),effect:eff};
  me.w=Math.min(Math.round(w),W-me.x);me.h=Math.min(Math.round(h),H-me.y);
  if(eff==='blur')me.effect='blur:'+$('strength').value;
  if(eff==='color')me.effect='color:'+$('color').value.slice(1);
  if(eff==='image'&&curImg)me.effect=curImg;
  me.vol=eff==='mute'?0:1;
  if(eff==='image'&&!curImg){msg.textContent='请先选择图片文件';return}
  masks.push(me);syncList();draw();markDirty();
};
let curImg=null;
$('pickimg').onclick=()=>$('imgfile').click();
$('imgfile').onchange=async()=>{const f=$('imgfile').files[0];if(!f)return;
  const fd=new FormData();fd.append('f',f);
  // 用 XHR 才有上传进度:大图走 fetch 时页面只有「上传中…」,用户不知道还在不在动
  msg.textContent='上传中…0%';
  const r=await new Promise(res=>{
    const x=new XMLHttpRequest();x.open('POST','/upload');
    x.upload.onprogress=e=>{if(e.lengthComputable)
      msg.textContent='上传中…'+Math.round(e.loaded/e.total*100)+'%'};
    x.onload=()=>{try{res(JSON.parse(x.responseText))}catch(err){
      res({ok:false,err:'上传响应异常'})}};
    x.onerror=()=>res({ok:false,err:'上传失败(网络或服务中断)'});
    x.send(fd);
  });
  if(!r.ok){msg.textContent='上传失败:'+(r.err||'未知错误');return}
  curImg=r.name;$('selimg').textContent=r.name;
  if(document.querySelector('input[name=eff]:checked').value!=='image'){document.querySelector('input[name=eff][value=image]').checked=true}
  msg.textContent='图片已就绪:'+r.name;};
async function save(auto){
  const r=await fetch('/save',{method:'POST',headers:{'Content-Type':'application/json'},
    body:JSON.stringify({name:auto?'':$('bkname').value.trim(),items:masks,auto})});
  const j=await r.json();
  if(!auto){msg.textContent=j.ok?(j.warn?'已保存('+j.warn+')':'已保存'):'保存失败:'+(j.err||'未知错误');
    if(j.ok){$('bkname').value='';loadBks();}}
  else if(!j.ok){msg.textContent='自动保存失败:'+(j.err||'未知错误')+' (改动仍在页面上,可点「保存」重试)';}
  return j.ok;
}
$('save').onclick=()=>save(false);
mkAutosave(a=>save(a));
async function loadBks(){
  const j=await(await fetch('/backups')).json();
  allBks=j.names||[];renderBks();
}
let allBks=[];
function renderBks(){
  const q=$('bksearch').value.trim().toLowerCase();
  const s=$('bksel');s.innerHTML='';
  allBks.filter(n=>n.toLowerCase().includes(q)).forEach(n=>{
    const o=document.createElement('option');o.value=n;o.textContent=n;s.appendChild(o);});
}
$('bksearch').oninput=renderBks;
loadBks();
$('restore').onclick=async()=>{
  const bk=$('bksel').value;
  if(!confirm(bk?'确定还原到备份 '+bk+'?未保存的改动会丢失':'确定还原到打开选取器时的状态?'))return;
  const j=await post('/restore',{name:bk||''});
  if(j.ok)reloadPage();  // 自我重载:不算关页,不发 /quit
  else msg.textContent='失败:'+j.err;
};
// post() 在 common.js 里(三个页面共用)
let detecting=false,detectN=0;
async function runDetect(mode){
  if(detecting){msg.textContent='已有检测进行中…';return}
  detecting=true;detectN=0;
  msg.textContent='检测中…';
  const r=await post('/detect',{mode});
  if(!r.ok){detecting=false;msg.textContent=r.err||'检测启动失败';return}
  // 检测进度同样走推送:首帧由服务端补发(新连接立刻拿到当前状态)
  if(!detectStream){
    detectStream=subscribe('detect',j=>{
      if(j.items&&j.items.length>detectN){
        j.items.slice(detectN).forEach(it=>masks.push(it));
        detectN=j.items.length;syncList();draw();markDirty();
      }
      showSrv(j,'detect');
      if(j.done)detecting=false;
    },showDead);
  }
}
$('autopeople').onclick=()=>runDetect('auto');
$('autosens').onclick=()=>runDetect('sensitive');
$('apply').onclick=async()=>{
  // 保存失败(时间倒序/坐标非法/写盘失败)时必须停:masks.json 还是旧的,
  // 继续应用会按旧清单出成品,和页面上看到的打码不一致
  if(!await save())return;
  if((await(await fetch('/exists')).json()).exists&&!confirm('输出文件(.masked.mp4)已存在,覆盖?'))return;
  applying=true;msg.textContent='应用打码中…';
  const ar=await(await fetch('/apply',{method:'POST'})).json();
  if(!ar.ok){applying=false;msg.textContent='失败:'+(ar.err||'未知错误');return}
  applying=false;};  // 完成/失败由状态推送送达(见 showSrv)
let dead=false, lastSrv={apply:-1,detect:-1};  // 两条状态通道各记各的序号。
// 服务端消息只在「该通道序号变化」时写入消息区:否则每 500ms 一次轮询会把本地
// 提示(保存失败原因、上传百分比、已新增条目…)冲掉,用户根本看不到
function showSrv(j,ch){
  // 按序号判断:文本相同但确实是新状态(同段两次导出)也要显示;
  // 序号没变就不写,免得轮询把本地提示冲掉
  if(j.seq===undefined||j.seq===lastSrv[ch])return;
  lastSrv[ch]=j.seq;
  if(j.msg)msg.textContent=j.msg;
}
// 状态由服务端推送(SSE),不再轮询:应用打码/自动检测各一条通道
function showDead(){
  if(dead)return;dead=true;
  const d=document.createElement('div');
  d.style.cssText='position:fixed;inset:0;background:rgba(0,0,0,.78);color:#eee;display:flex;align-items:center;justify-content:center;font-size:22px;z-index:9999';
  d.textContent='程序已退出,请关闭此页面';
  document.body.appendChild(d);
}
subscribe('apply',j=>showSrv(j,'apply'),showDead);
function setT(v){t=Math.min(DUR,Math.max(0,v));$('t').value=fmt(t);$('slider').value=t;loadFrame();syncAct()}
$('t').onchange=()=>{const v=parseT($('t').value);if(!isNaN(v))setT(v)};
$('slider').oninput=()=>{t=+$('slider').value;$('t').value=fmt(t);loadFrame();syncAct()};
let playing=false,pt=0;  // 播放状态:按真实时间推进,逐帧异步取图
function tick(){
  if(!playing)return;
  const now=performance.now();
  t=Math.min(DUR,t+(now-pt)/1000);pt=now;
  $('t').value=fmt(t);$('slider').value=t;
  loadFrame();syncAct();
  if(t>=DUR){playing=false;msg.textContent='播放结束'}else setTimeout(tick,200); // ~5fps,时间按真实时钟推进不丢速
}
function togglePlay(){
  playing=!playing;
  if(playing){pt=performance.now();if(t>=DUR)t=0;msg.textContent='播放中(q 停止)';tick()}
  else msg.textContent='已暂停';
}
function newMaskAt(){
  const last=masks[masks.length-1];
  const w=last?last.w:Math.round(W/4),h=last?last.h:Math.round(H/4);
  const x=last?last.x:Math.round((W-w)/2),y=last?last.y:Math.round((H-h)/2);
  const eff=document.querySelector('input[name=eff]:checked').value;
  const me={start:+t.toFixed(2),end:+(t+5).toFixed(2),
    x:Math.max(0,x),y:Math.max(0,y),effect:eff};
  me.w=Math.min(w,W-me.x);me.h=Math.min(h,H-me.y);
  me.vol=eff==='mute'?0:1;
  if(eff==='cut'){me.effect='cut';masks.push(me);syncList();draw();markDirty();
    msg.textContent='已新增裁掉片段,应用/导出时整段剔除';return}
  if(eff==='blur')me.effect='blur:'+$('strength').value;
  if(eff==='color')me.effect='color:'+$('color').value.slice(1);
  if(eff==='image'&&curImg)me.effect=curImg;
  if(eff==='image'&&!curImg){msg.textContent='请先选择图片文件';return}
  masks.push(me);syncList();draw();markDirty();
  msg.textContent='已新增打码(沿用上次区域)';
}
function cutAdd(){  // 新增「裁掉」条目:当前帧~+5秒,用 Z/X 调起止
  masks.push({start:+t.toFixed(2),end:+(t+5).toFixed(2),x:0,y:0,w:2,h:2,effect:'cut',vol:1});
  syncList();draw();markDirty();
  msg.textContent='已新增裁掉片段(应用/导出时整段剔除),Z/X 调起止';
}
$('cutexport').onclick=async()=>{
  // 优先取当前时间所在的「裁掉」条目;否则取最后一个「裁掉」条目;再否则取当前生效条目
  const m=masks.find(m=>m.effect==='cut'&&active(m))
        ||[...masks].reverse().find(m=>m.effect==='cut')
        ||masks.find(m=>active(m));
  if(!m)return msg.textContent='没有可导出的片段(先新增「裁掉」片段)';
  if(!await save())return;
  if(applying)return msg.textContent='已有任务进行中…';
  if(!confirm('导出会覆盖同名 .cut.mp4(若已存在),继续?'))return;
  applying=true;msg.textContent='导出片段中…';
  try{await post('/cutclip',{start:m.start,end:m.end});}
  finally{applying=false;}
};
document.onkeydown=e=>{
  if(e.ctrlKey||e.metaKey)return; // 放行浏览器原生快捷键(Ctrl+C 复制等)
  const tag=e.target.tagName;
  const typing=tag==='INPUT'||tag==='TEXTAREA'||tag==='SELECT';
  if(!typing){
    if(e.key==='q'||e.key==='Q'){togglePlay();e.preventDefault();return}
    if(e.key==='c'||e.key==='C'){newMaskAt();e.preventDefault();return}
    if(e.key==='v'||e.key==='V'){cutAdd();e.preventDefault();return}
    if(e.key==='z'||e.key==='Z'||e.key==='x'||e.key==='X'){
      const k=e.key.toLowerCase()==='z'?'start':'end';
      const m=masks.find(m=>active(m));
      if(m){m[k]=+t.toFixed(2);syncList();draw();markDirty();
        msg.textContent=`已设为打码 ${masks.indexOf(m)+1} 的${k==='start'?'开始':'结束'}时间`}
      else msg.textContent='当前时间没有生效的打码条目,无法设置';
      e.preventDefault();return}
  }
  // 方向键始终控制预览(即使焦点在输入框/滑条上),并阻止默认行为避免同时移动控件
  // WASD 与方向键等价:a/d ±1s,w/s ±10s(Shift/Alt 前缀同样生效)
  const step=e.shiftKey?0.1:(e.altKey?5:1);
  const big=e.shiftKey?1:(e.altKey?30:10);
  const left=e.key==='ArrowLeft'||e.key==='a'||e.key==='A';
  const right=e.key==='ArrowRight'||e.key==='d'||e.key==='D';
  const up=e.key==='ArrowUp'||e.key==='PageUp'||e.key==='w'||e.key==='W';
  const down=e.key==='ArrowDown'||e.key==='PageDown'||e.key==='s'||e.key==='S';
  if(left){setT(t-step);e.preventDefault()}
  else if(right){setT(t+step);e.preventDefault()}
  else if(up){setT(t-big);e.preventDefault()}
  else if(down){setT(t+big);e.preventDefault()}
  else if(e.key==='Home'){setT(0);e.preventDefault()}
  else if(e.key==='End'){setT(DUR);e.preventDefault()}
};
$('strength').onchange=draw;$('color').oninput=draw;
let selfQuit=false;
$('quit').onclick=()=>{if(confirm('退出打码选取器?')){selfQuit=true;beacon('/quit',{from:'button'})}};
// 启动提示写着「关闭页面即退出」:关页时通知服务端(刷新会重新喂活 idle 检查,不会退)
// 保存后自我重载时 pagehide 也会触发:那时不能发 /quit(否则服务端当关页退出)
addEventListener('pagehide',()=>{if(selfQuit||selfReloading)return;beacon('/quit',{from:'pagehide'})});
// 初始数据来自 /api/boot(页面模板里不再内联尺寸/时长/条目)
(async()=>{
  let b;
  try{b=await boot()}catch(e){msg.textContent='读不到初始数据:'+(e.message||e)+' (请刷新页面)';return}
  W=b.w;H=b.h;DUR=b.dur;masks=b.masks||[];
  scratch.width=W;scratch.height=H;
  syncList();loadFrame();
})();
