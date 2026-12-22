let DUR=0,HASVID=false;  // 由 /api/boot 填充(模板不再内联数据)
const msg=document.getElementById('msg');
let rows=[], t=0, lastIdx=-2;
const vid=$('vid'), tl=$('tl'), ph=$('ph');
let longm=false;
// nested 是纯显示开关:true=嵌套(按屏折叠成表头),false=平铺(全部逐条);
// 默认按 screens.json 屏结构定(boot 的 long:任一屏多条子项→嵌套,每屏一条→平铺)
// screens 是 /api/boot 给的屏区间;folds 记每屏展开态,默认全折叠;
// view 是虚拟列表的显示项(屏表头或字幕行),rows 始终是平铺数据,保存/编辑/翻译都不受显示形态影响
let nested=false;
let screens=[], folds=[], view=[];
// 未译占位只有一种形态 [[原句]]:占位内回显原句。行是否未译看 r.unt(服务端判定),
// 不再比对固定标记文本——旧页面把 '[[未译]]' 写死,换占位形态就全认不出
const MARK=s=>'[['+(s||'')+']]';
// 长文展开:多句条目按句长比例估算时间轴,拆成独立字幕行;收起时合并回来
function expandLong(){
  const out=[];
  rows.forEach((r,pi)=>{
    if(r.sents&&r.sents.length>1){
      const tot=r.sents.reduce((a,s)=>a+s.s.length,0)||1,dur=r.end-r.start;
      let acc=r.start;
      r.sents.forEach(s=>{
        const d=dur*(s.s.length/tot);
        const has=!!(s.t&&s.t.trim());
        out.push({start:+acc.toFixed(2),end:+(acc+d).toFixed(2),src:s.s,
          text:has?s.t:MARK(s.s),unt:!has,long:true,_pid:pi});
        acc+=d;
      });
    }else out.push(r);
  });
  return out;
}
function collapseLong(pre){
  const out=[];
  rows.forEach(r=>{
    if(!r.long){out.push(r);return}
    const p=out[out.length-1];
    if(p&&p.long&&p._pid===r._pid){p.src+=r.src;p.text+=(r.unt?'':r.text);p.end=r.end;p.unt=p.unt&&r.unt}
    else out.push({start:r.start,end:r.end,src:r.src,
      text:r.unt?r.text:r.text,unt:!!r.unt,long:true,sents:[],bad:r.bad,_pid:r._pid});
  });
  if(pre)out.forEach(r=>{if(r.long&&r._pid!=null&&pre[r._pid])r.sents=pre[r._pid].sents||[]});
  return out;
}
let preLong=null;  // 展开前的行快照,收起时还原 sents,保证反复勾选不坏
// 勾选框默认按屏结构回填(不代表用户选了「不拆」):只有用户动过才把 long 传下去,
// 否则请求里不带该键 → 服务端按 .env 的 TAG_LONG 标签判定,免得默认未勾就压掉标签自动启用
let longTouched=false;
// 上次翻译是长文模式时自动勾选展开;无 sents 时 expandLong 原样返回
$('longtr').onchange=()=>{
  longTouched=true;
  longm=$('longtr').checked;
  if(longm){preLong=rows;rows=expandLong(rows)}
  else{rows=collapseLong(preLong)}
  folds=[];  // 进出长文都回到「每屏默认折叠」(显示形态仍由列表按钮控制)
  lastIdx=-2;syncList();updateOv()};
// 行落在哪一屏:取时间重叠最长的那屏(与打码取整屏区间同一口径)
function scrIdxFor(r){
  let best=-1,ov=0;
  screens.forEach((sc,si)=>{
    const o=Math.min(r.end,sc.end)-Math.max(r.start,sc.start);
    if(o>ov){ov=o;best=si}
  });
  return best;
}
// 显示项:nested 时屏是一条带折叠钮的表头,子行只在展开时进列表;平铺时逐行;屏外行照旧平铺
function buildView(){
  view=[];
  if(!nested||!screens.length){rows.forEach((r,i)=>view.push({k:'r',i}));return}
  const groups=new Map(), lone=[];
  rows.forEach((r,i)=>{
    const si=scrIdxFor(r);
    if(si<0){lone.push(i);return}
    if(!groups.has(si))groups.set(si,[]);
    groups.get(si).push(i);
  });
  const parts=[];
  screens.forEach((sc,si)=>{
    const kids=groups.get(si);
    if(!kids||!kids.length)return;
    const open=!!folds[si];
    parts.push([sc.start,0,{k:'s',si,start:sc.start,end:sc.end,open,kids}]);
    if(open)kids.forEach(i=>parts.push([rows[i].start,1,{k:'r',i,inScr:true}]));
  });
  lone.forEach(i=>parts.push([rows[i].start,1,{k:'r',i}]));
  parts.sort((a,b)=>a[0]-b[0]||a[1]-b[1]);
  view=parts.map(p=>p[2]);
}
// 列表显示按钮:嵌套 ↔ 平铺,只换显示形态;切换前后按同一字幕或同一屏对齐滚动
function syncViewBtn(){
  const b=$('vbtn');
  b.textContent='列表:'+(nested?'嵌套':'平铺');
  b.title=nested?'当前按屏折叠成表头,点击改为平铺(全部字幕逐条显示)':'当前全部字幕逐条平铺,点击改为嵌套(按屏折叠成表头)';
  b.disabled=!screens.length;
}
$('vbtn').onclick=()=>{
  const a=anchorKey();
  const toNest=!nested;
  let na=a;
  if(a){
    if(toNest&&a.row!=null&&screens.length){ // 平铺→嵌套:改锚到该行所属的屏表头
      const si=scrIdxFor(rows[a.row]);
      if(si>=0)na={scr:si};
    }else if(!toNest&&a.scr!=null){ // 嵌套→平铺:屏表头不在平铺里,改锚到该屏首行
      const it=view.find(v=>v.k==='s'&&v.si===a.scr);
      if(it&&it.kids.length)na={row:it.kids[0]};
    }
  }
  nested=toNest;folds=[];syncViewBtn();rebuildView(na);updateAct();
};
function updateOv(){
  if(!HASVID)return;
  const i=cur();let s='';
  if(i>=0){const tx=rows[i].text.trim();if(tx&&!rows[i].unt)s=rows[i].text}
  $('ov').textContent=s;
}
const fmt=s=>`${Math.floor(s/60)}:${(s%60).toFixed(1).padStart(4,'0')}`;
const parseT=s=>{s=String(s).trim();if(/^\d+(\.\d+)?$/.test(s))return+s;
  const p=s.split(':');if(p.length>3||p.some(v=>v===''))return NaN;
  return p.reduce((a,v)=>a*60+(+v||0),0)};
function loadFrame(){
  if(!HASVID)return;
  vid.currentTime=Math.min(t,Math.max(0,DUR-0.05));
}
vid.addEventListener('timeupdate',()=>{
  t=vid.currentTime;
  ph.style.left=(t/DUR*100)+'%';
  const ai=cur();
  if(ai!==lastIdx){lastIdx=ai;updateAct();refreshTl();scrollList();}
  followTl();
  updateOv();
});
function cur(){
  // 连续字幕边界重合(上一条 end == 下一条 start)时取 start 更晚的那条,
  // 否则跳到某条开头会高亮到上一条
  let idx=-1;
  rows.forEach((r,i)=>{if(r.start<=t&&t<=r.end)idx=i});
  return idx;
}
// ===== 虚拟滚动列表:只渲染可视区附近的行,几千条字幕也只维护几十个 DOM 节点 =====
// 行绝对定位(按 top 摆放),容器总高固定,滚动中替换行不改变布局高度,避免滚动锚定乱跳
const vrowsEl=$('vrows'),vbody=$('vbody'),rightBox=$('right');
const EST=64;               // 未测量行的估高
let rowH=[],off=null;       // 每行实测高度 / 前缀和偏移
let lastSt=0,lastEn=0,rafPend=0;
function resetHeights(){rowH=new Array(view.length).fill(0);off=null}
function buildOff(){off=[0];for(let i=0;i<view.length;i++)off[i+1]=off[i]+(rowH[i]||EST)}
function findIdx(y){let lo=0,hi=view.length;while(lo<hi){const m=(lo+hi)>>1;if(off[m]<=y)lo=m+1;else hi=m}return Math.max(0,lo-1)}
function setVSize(){vbody.style.height=(off[view.length]||0)+'px'}
function viewIdxOfRow(i){return view.findIndex(v=>v.k==='r'&&v.i===i)}
function viewIdxOfScr(si){return view.findIndex(v=>v.k==='s'&&v.si===si)}
// 滚动位置锚点:重建列表(折叠/展开/增删)前后用同一条字幕或同一屏对齐滚动
function anchorKey(){
  if(!off||!view.length)return null;
  const it=view[Math.max(0,Math.min(view.length-1,findIdx(rightBox.scrollTop)))];
  return !it?null:(it.k==='s'?{scr:it.si}:{row:it.i});
}
const rowHtml=(r,i,vpos,inScr)=>{
  const unt=!!r.unt||r.bad;
  return `<div class="vrow${i===lastIdx?' act':''}${unt?' unt':''}${inScr?' inScr':''}" data-i=${i} style="top:${off[vpos]||0}px">`+
    `<div class=trow>`+
    `<button class=jump title=跳到该句开头>▶</button>`+
    `<input class=tin value='${fmt(r.start)}' data-k=start>`+
    `<button class=st data-k=start title=设为当前时间>←起</button>`+
    `<span>~</span>`+
    `<input class=tin value='${fmt(r.end)}' data-k=end>`+
    `<button class=st data-k=end title=设为当前时间>止→</button>`+
    `<button class=del title=删除该字幕>✕</button>`+
    `<button class=unt title=标为未译,配合主页「续翻」重翻该句>↺</button>`+
    `</div>`+
    `<textarea class=src>${esc(r.src)}</textarea>`+
    `<textarea class=tr>${esc(r.text)}</textarea></div>`};
// 屏表头:整条是一屏的时间范围与句数,点它跳到屏开始;折叠钮只开关本屏子行
const screenHtml=(it,vpos)=>{
  const open=it.open, n=it.kids.length, on=it.kids.includes(lastIdx);
  const first=rows[it.kids[0]]||{};
  const prev=(first.src||first.text||'').replace(/\s+/g,' ').slice(0,60);
  return `<div class="srow${open?' open':''}${on?' act':''}" data-s=${it.si} data-t=${it.start} data-v=${vpos} style="top:${off[vpos]||0}px">`+
    `<button class="sfold" aria-expanded="${open}" title="${open?'折叠':'展开'}本屏字幕">${open?'▾':'▸'}</button>`+
    `<span class=stime>${fmt(it.start)} ~ ${fmt(it.end)}</span>`+
    `<span class=scnt>${n} 句</span>`+
    `<span class=spre>${esc(prev)}</span></div>`};
function renderWindow(){
  rafPend=0;
  if(!off)buildOff();
  setVSize();
  if(!view.length){vrowsEl.innerHTML='';return}
  const sc=rightBox.scrollTop,vh=rightBox.clientHeight||600,BUF=8;
  let st=Math.max(0,findIdx(Math.max(0,sc-200))-BUF);
  let en=st;const lim=sc+vh+BUF*EST;
  while(en<view.length&&off[en]<lim)en++;
  en=Math.min(view.length,en+BUF);
  lastSt=st;lastEn=en;
  vrowsEl.innerHTML=view.slice(st,en).map((it,k)=>
    it.k==='s'?screenHtml(it,st+k):rowHtml(rows[it.i],it.i,st+k,it.inScr)).join('');
  // 渲染后批量测量行高,写回缓存(仅可视区 ~30 行,无重排风暴)
  let changed=false;
  [...vrowsEl.children].forEach((el,k)=>{
    const i=st+k;
    el.querySelectorAll('textarea').forEach(ta=>{ta.style.height='auto';ta.style.height=ta.scrollHeight+'px'});
    const h=el.getBoundingClientRect().height;
    if(Math.abs((rowH[i]||0)-h)>1){rowH[i]=Math.round(h);changed=true}
  });
  if(changed){
    buildOff();setVSize();
    // 高度缓存更新后,把已渲染行的 top 对齐到新偏移
    [...vrowsEl.children].forEach((el,k)=>{el.style.top=off[st+k]+'px'});
    // 总高变化时防止 scrollTop 越界被钳到极端
    const maxSc=Math.max(0,off[view.length]-rightBox.clientHeight);
    if(rightBox.scrollTop>maxSc)rightBox.scrollTop=maxSc;
  }
}
function refreshTl(){
  if(!HASVID)return;
  const ai=lastIdx;
  tl.querySelectorAll('.blk').forEach(b=>b.remove());
  rows.forEach((r,i)=>{
    const b=document.createElement('div');b.className='blk';b.dataset.i=i;
    if(i===ai)b.className+=' act';
    if(r.unt||r.bad)b.className+=' unt';
    b.style.left=(r.start/DUR*100)+'%';
    b.style.width=Math.max(0.15,(r.end-r.start)/DUR*100)+'%';
    b.title=fmt(r.start)+'~'+fmt(r.end)+' '+(r.text||r.src||'');
    tl.appendChild(b);
  });
  ph.style.left=(t/DUR*100)+'%';
}
function rebuildView(anchor){ // 重建显示项并锚定滚动位置
  buildView();refreshTl();resetHeights();buildOff();
  let pos=0;
  if(anchor&&anchor.row!=null){const p=viewIdxOfRow(anchor.row);if(p>=0)pos=p}
  else if(anchor&&anchor.scr!=null){const p=viewIdxOfScr(anchor.scr);if(p>=0)pos=p}
  rightBox.scrollTop=off[pos]||0;
  renderWindow();
}
function syncList(){ // 结构性刷新(增删/展开收起/整体操作):锚定首项重建
  rebuildView(anchorKey());
}
function renderedRow(i){return [...vrowsEl.children].find(e=>+e.dataset.i===i)}
function updateRow(i){ // 单行就地刷新(改时间/标未译),不动整个列表
  const r=rows[i],el=renderedRow(i);
  if(el){
    const tins=el.querySelectorAll('input.tin');
    tins[0].value=fmt(r.start);tins[1].value=fmt(r.end);
    el.classList.toggle('unt',!!r.unt||r.bad);
    el.querySelectorAll('textarea').forEach(ta=>{ta.style.height='auto';ta.style.height=ta.scrollHeight+'px'});
    const h=el.getBoundingClientRect().height;
    const p=viewIdxOfRow(i);
    if(p>=0&&Math.abs((rowH[p]||0)-h)>1){rowH[p]=Math.round(h);buildOff();setVSize()}
  }
  refreshTl();
}
function updateAct(){
  vrowsEl.querySelectorAll('.act').forEach(e=>e.classList.remove('act'));
  const el=renderedRow(lastIdx);
  if(el){el.classList.add('act');return}
  // 当前行在折叠的屏里:高亮它所属的屏表头
  [...vrowsEl.querySelectorAll('.srow')].forEach(h=>{
    const it=view[+h.dataset.v];
    if(it&&it.k==='s'&&it.kids.includes(lastIdx))h.classList.add('act');
  });
}
function scrollToRow(i){
  if(!off)buildOff();
  let p=viewIdxOfRow(i);
  if(p<0){const it=view.find(v=>v.k==='s'&&v.kids.includes(i));p=it?view.indexOf(it):0}
  rightBox.scrollTop=(off[p]||0)-40;
  renderWindow();
}
rightBox.addEventListener('scroll',()=>{if(!rafPend)rafPend=requestAnimationFrame(renderWindow)});
// 事件委托:所有行内按钮/输入只挂一份监听,索引从行元素读取,删除后天然正确
vrowsEl.addEventListener('click',e=>{
  const sr=e.target.closest('.srow');
  if(sr){
    if(e.target.closest('.sfold')){ // 折叠钮:只开关本屏子行,不跳时间
      const a=anchorKey();folds[+sr.dataset.s]=!folds[+sr.dataset.s];rebuildView(a);
      return;
    }
    setT(+sr.dataset.t); // 点屏跳到屏开始
    return;
  }
  const b=e.target.closest('button');if(!b)return;
  const i=+b.closest('.vrow').dataset.i;
  if(b.classList.contains('jump'))setT(rows[i].start);
  else if(b.classList.contains('st')){rows[i][b.dataset.k]=+t.toFixed(2);updateRow(i);markDirty()}
  else if(b.classList.contains('del')){rows.splice(i,1);syncList();markDirty()}
  else if(b.classList.contains('unt'))(async()=>{
    const j=await post('/unt',{i:i,rows:rows});
    if(j.ok){rows[i].text=MARK(rows[i].src);rows[i].unt=true;updateRow(i);markDirty();msg.textContent='已标为未译,去主页点「续翻」重翻该句'}
    else msg.textContent='失败:'+j.err;
  })();
});
vrowsEl.addEventListener('change',e=>{
  const el=e.target,i=+el.closest('.vrow').dataset.i;
  if(el.classList.contains('tin')){
    const v=parseT(el.value);
  if(isNaN(v)){el.value=fmt(rows[i][el.dataset.k]);return msg.textContent='请输入数字时间'}
  const k=el.dataset.k;
  if(k==='end'&&v<=rows[i].start){el.value=fmt(rows[i].end);
    return msg.textContent='结束时间必须晚于开始时间'}
  if(k==='start'&&v>=rows[i].end){el.value=fmt(rows[i].start);
    return msg.textContent='开始时间必须早于结束时间'}
  rows[i][k]=v;updateRow(i)
    markDirty()}
  else if(el.classList.contains('src')){rows[i].src=el.value;updateRow(i);markDirty()}
  else if(el.classList.contains('tr')){
    rows[i].text=el.value;rows[i].unt=!el.value.trim();updateRow(i);markDirty()}
});
vrowsEl.addEventListener('input',e=>{
  if(!e.target.classList.contains('src')&&!e.target.classList.contains('tr'))return;
  const el=e.target;el.style.height='auto';el.style.height=el.scrollHeight+'px';
});
$('add').onclick=()=>{
  const row={start:+t.toFixed(2),end:+(t+2).toFixed(2),src:'',text:''};
  let idx=rows.findIndex(r=>r.start>t);
  if(idx<0)idx=rows.length;
  rows.splice(idx,0,row);
  // 嵌套视图下新增行落进折叠的屏:先展开这屏,否则刚新增的行看不见
  if(nested&&screens.length){const si=scrIdxFor(row);if(si>=0)folds[si]=true}
  syncList();scrollToRow(idx);markDirty();msg.textContent='已新增,记得填写时间与译文'};
// 整体平移:所有字幕起止同加/同减指定秒数,前移到负数的钳为 0
function shiftAll(d){
  const v=parseFloat($('shifts').value);
  if(isNaN(v)||v<=0)return msg.textContent='请输入大于 0 的秒数';
  const dd=d*v;
  rows.forEach(r=>{r.start=Math.max(0,+(r.start+dd).toFixed(2));r.end=Math.max(0,+(r.end+dd).toFixed(2))});
  syncList();markDirty();msg.textContent=`已整体${d>0?'后':'前'}移 ${v} 秒,记得保存`;
}
$('shiftl').onclick=()=>shiftAll(-1);
$('shiftr').onclick=()=>shiftAll(1);
// 全局查找替换:纯文本替换,默认只替换译文列,勾「含原文」时同时替换原文列;替换后标脏走保存链路
$('fr').onclick=()=>{
  const q=$('finds').value;
  if(!q)return msg.textContent='请输入要查找的内容';
  const rep=$('reps').value, inc=$('fincl').checked;
  let n=0;
  rows.forEach(r=>{
    if(r.text.includes(q)){r.text=r.text.split(q).join(rep);n++}
    if(inc&&r.src.includes(q)){r.src=r.src.split(q).join(rep);n++}
  });
  syncList();markDirty();
  msg.textContent=n?`已替换 ${n} 处,记得保存`:'没有找到匹配内容';
};
$('b2a').onclick=async()=>{
  if(!$('convf').value.trim())return msg.textContent='请先点「选字幕…」选择 .bcc/.ass 文件';
  if(!confirm('转换会在源文件旁生成同名 .ass/.bcc(已存在则覆盖),继续?'))return;
  msg.textContent='转换中…';
  const j=await post('/conv',{file:$('convf').value.trim()});
  msg.textContent=j.ok?'完成:'+j.out:'失败:'+j.err;
};
// post() 在 common.js 里(三个页面共用)
let trLock=false;   // 翻译进行中:翻译线程在写同一份 screens.json,自动保存要让路
async function save(auto,opts){
  if(trLock&&auto)return true;
  const r=await fetch('/save',{method:'POST',headers:{'Content-Type':'application/json'},
    body:JSON.stringify({name:auto?'':$('bkname').value.trim(),rows,auto}),
    keepalive:!!(opts&&opts.keepalive)});
  const j=await r.json();
  if(!auto){msg.textContent=j.ok?`已保存 ${j.n} 条`:'保存失败:'+j.err;
    if(j.ok){$('bkname').value='';loadBks();}}
  else if(!j.ok){msg.textContent='自动保存失败:'+(j.err||'未知错误')+' (改动仍在页面上,可点「保存」重试)'}
  return j.ok;
}
$('save').onclick=()=>save(false);
mkAutosave(save);
// 翻译状态由服务端推送(SSE),不再轮询;首帧就是当前状态
let trDone=false;
function onTr(j){
  msg.textContent=(j.log&&j.log.length?j.log[j.log.length-1]:'')||msg.textContent;
  if(j.busy||trDone)return;
  trDone=true;
  // 翻译线程改过 screens.json,页面上的 rows 已是旧快照:继续编辑/自动保存
  // 会整份覆盖回去。结束后一律重载,让页面与服务端一致
  const ok=(j.log||[]).some(l=>l.startsWith('✅'));
  msg.textContent=(ok?'翻译完成,':'翻译结束(见上方输出),')+'正在重载页面…';
  setTimeout(reloadPage,ok?0:2500);  // 自我重载:不算关页,不发 /quit
}
async function startTr(force){
  if(!await save())return;
  const body={force:force};
  if(longTouched)body.long=$('longtr').checked;
  const j=await post('/translate',body);
  if(!j.ok)return msg.textContent='失败:'+j.err;
  trLock=true;msg.textContent='翻译启动中…(完成前页面会自动刷新,期间的编辑不会保存)';
  subscribe('tr',onTr,()=>{msg.textContent='读不到翻译状态(程序可能已重启),正在重载页面…';setTimeout(reloadPage,3000)});
}
$('continue-tr').onclick=()=>startTr(false);
$('force-tr').onclick=()=>{
  if(confirm('重翻会忽略现有译文与缓存、整片重新翻译,消耗 API 额度,继续?'))startTr(true);
};
// ===== 字幕样式:控件改动即存到工作目录,与生成字幕/烧录/主页/命令行共用 =====
let STYLE_DEF={};  // 默认样式由 /api/boot 提供
function stylePayload(){return{color:$('scolor').value,outline_color:$('soutline').value,
  outline_width:+$('swidth').value,position:$('spos').value}}
function applyStylePreview(){  // 预览叠加文字跟着所选颜色与位置走
  const ov=$('ov'),top=$('spos').value==='top';
  ov.style.color=$('scolor').value;
  ov.style.top=top?'4%':'auto';ov.style.bottom=top?'auto':'4%';
}
function fillStyle(s){
  $('scolor').value=s.color;$('soutline').value=s.outline_color;
  $('swidth').value=s.outline_width;$('spos').value=s.position;applyStylePreview();
}
async function saveStyle(){
  const j=await post('/style',{style:stylePayload()});
  if(!j.ok)msg.textContent='样式保存失败:'+j.err;else fillStyle(j.style);
  return j.ok;
}
$('scolor').oninput=applyStylePreview;
['scolor','soutline','swidth','spos'].forEach(id=>$(id).onchange=saveStyle);
$('sreset').onclick=()=>{fillStyle(STYLE_DEF);saveStyle();msg.textContent='已恢复默认字幕样式'};
$('render').onclick=async()=>{
  if(!confirm('生成字幕会覆盖工作目录里已有的字幕文件,继续?'))return;
  if(!await save())return;
  msg.textContent='生成字幕中…';
  const fmt=document.querySelector('input[name=fmt]:checked').value;
  const j=await post('/render',{fmt,style:stylePayload()});
  msg.textContent=j.ok?'完成:'+j.out:'失败:'+j.err;
};
$('restore').onclick=async()=>{
  const bk=$('bksel').value;
  if(!confirm(bk?'确定还原到备份 '+bk+'?未保存的改动会丢失':'确定还原到识别基线?所有编辑(译文/增删)都会撤销'))return;
  const j=await post('/restore',{name:bk||''});
  if(j.ok)reloadPage();
  else msg.textContent='失败:'+j.err;
};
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
$('convpick').onchange=e=>{
  if(e.target.files.length)$('convf').value=e.target.files[0].name;
};
const burn=document.getElementById('burn');
if(burn)burn.onclick=async()=>{
  if(!confirm('烧录会覆盖同名 .burned.mp4,继续?'))return;
  if(!await save())return;
  burn.disabled=true;msg.textContent='烧录中(ffmpeg,需要一会儿)…';
  const j=await post('/burn',{file:$('convf')?$('convf').value.trim():'',style:stylePayload()});
  burn.disabled=false;msg.textContent=j.ok?'完成:'+j.out:'失败:'+j.err;
};
function scrollList(){
  let idx=cur();
  if(idx<0)idx=rows.findIndex(r=>r.start>=t);
  if(idx<0)return;
  if(!off)buildOff();
  // 嵌套视图:当前行所在的屏折叠着就先展开(播放到/跳到该句都能看见该行)
  let p=viewIdxOfRow(idx);
  if(p<0&&nested&&screens.length){
    const si=scrIdxFor(rows[idx]);
    if(si>=0&&!folds[si]){folds[si]=true;rebuildView({row:idx});p=viewIdxOfRow(idx)}
  }
  // 仍在折叠的屏里(如屏外行):滚到屏表头(子行不在列表里)
  if(p<0){const it=view.find(v=>v.k==='s'&&v.kids.includes(idx));p=it?view.indexOf(it):-1}
  if(p>=0)rightBox.scrollTop=(off[p]||0)-40; // 滚动事件触发 renderWindow
  updateAct();
}
function setT(v){t=Math.min(DUR,Math.max(0,v));if(HASVID&&!vid.paused)vid.pause();lastIdx=cur();loadFrame();refreshTl();scrollList();followTl();}
// 时间轴:固定 30 倍宽,可横向滚动,定位/播放时自动滚动让播放头保持可见
const tlwrap=$('tlwrap');
const tlZoom=30;
tl.style.width=(tlZoom*100)+'%';
function followTl(){  // 播放头保持在可视区中间
  if(!tlwrap)return;
  const x=(t/DUR)*tl.clientWidth;
  tlwrap.scrollLeft=Math.max(0,x-tlwrap.clientWidth/2);
}
// 时间轴拖动:横向拖动扫动定位;点色块跳到该句开头
let tldrag=false;
function tlScrub(e){const r=tl.getBoundingClientRect();setT((e.clientX-r.left)/r.width*DUR)}
tl.addEventListener('pointerdown',e=>{
  const b=e.target.closest('.blk');
  if(b){setT(rows[+b.dataset.i].start);return}
  tldrag=true;tl.setPointerCapture(e.pointerId);tlScrub(e);
});
tl.addEventListener('pointermove',e=>{if(tldrag)tlScrub(e)});
tl.addEventListener('pointerup',()=>tldrag=false);
document.onkeydown=e=>{
  if(e.ctrlKey||e.metaKey)return; // 放行浏览器原生快捷键(Ctrl+C 复制等)
  const tag=e.target.tagName;
  if(tag==='INPUT'||tag==='TEXTAREA'||tag==='SELECT')return;
  if(e.key===' '){vid.paused?vid.play():vid.pause();e.preventDefault();return}
  if(e.key==='q'||e.key==='Q'){vid.paused?vid.play():vid.pause();e.preventDefault();return}
  if(e.key==='c'||e.key==='C'){$('add').onclick();e.preventDefault();return}
  if(e.key==='z'||e.key==='Z'||e.key==='x'||e.key==='X'){
    let i=cur();
    if(i<0)i=rows.findIndex(r=>r.start>=t);
    if(i<0)i=rows.length-1;
    if(i<0)return;
    rows[i][e.key.toLowerCase()==='z'?'start':'end']=+t.toFixed(2);
    updateRow(i);markDirty();msg.textContent=`已设为第 ${i+1} 条字幕的${e.key.toLowerCase()==='z'?'开始':'结束'}时间`;
    e.preventDefault();return}
  // WASD 与方向键等价:a/d ±1s,w/s ±10s(Shift/Alt 前缀同样生效)
  const step=e.shiftKey?0.1:(e.altKey?5:1);
  const big=e.shiftKey?1:(e.altKey?30:10);
  const left=e.key==='ArrowLeft'||e.key==='a'||e.key==='A';
  const right=e.key==='ArrowRight'||e.key==='d'||e.key==='D';
  if(left){setT(t-step);e.preventDefault()}
  else if(right){setT(t+step);e.preventDefault()}
  else if(e.key==='w'||e.key==='W'){setT(t-big);e.preventDefault()}
  else if(e.key==='s'||e.key==='S'){setT(t+big);e.preventDefault()}
};
let dead=false, quitting=false;  // quitting:已请求退出,停心跳让 /quit 的检查生效
setInterval(async()=>{
  if(dead||quitting)return;
  try{await fetch('/ping')}
  catch(e){dead=true;
    const d=document.createElement('div');
    d.style.cssText='position:fixed;inset:0;background:rgba(0,0,0,.78);color:#eee;display:flex;align-items:center;justify-content:center;font-size:22px;z-index:9999';
    d.textContent='程序已退出,请关闭此页面';
    document.body.appendChild(d);}
},1000);
// selfReloading:页内自我重载引起的 pagehide,不能当关页处理(否则服务端会退出)。
// 两种情况都发 JSON {from:...}:from=pagehide 时服务端"事后有新连接连回 SSE"就取消
// 退出(刷新/重载),只有页面真的没了才退;from=button 立刻退,不受连接影响。
const quitNow=(from)=>{if(quitting||selfReloading)return;quitting=true;beacon('/quit',{from})};
$('quit').onclick=()=>{if(confirm('退出译文编辑器?'))quitNow('button')};
addEventListener('pagehide',()=>quitNow('pagehide'));
// 初始数据来自 /api/boot(模板不再内联 rows/样式/时长):拿到再渲染第一帧
(async()=>{
  let b;
  try{b=await boot()}catch(e){msg.textContent='读不到初始数据:'+(e.message||e)+' (请刷新页面)';return}
  DUR=b.dur;HASVID=!!b.hasVid;rows=b.rows||[];STYLE_DEF=b.styleDefault||{};
  screens=b.screens||[];folds=[];nested=!!b.long;
  if(HASVID)vid.playbackRate=b.rate||1;
  // 上次翻译是长文模式时自动勾选展开(无 sents 时 expandLong 原样返回)
  if(b.long){$('longtr').checked=true;longm=true;preLong=rows;rows=expandLong(rows)}
  fillStyle(b.style||STYLE_DEF);
  syncViewBtn();
  syncList();loadFrame();updateOv();
  if(!HASVID)$('tlbar').style.display='none';
})();
