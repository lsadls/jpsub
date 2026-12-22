// $/esc/post/toast/subscribe 在 common.js 里(三个页面共用)
// ② 两表的列宽(与 #listhead/#archlisthead 的 colgroup 同源):重建行时必须一起补回
const COLS='<colgroup><col style=width:44%><col style=width:26%><col></colgroup>';
let selName=null;
function setSel(n){selName=n;
  const el=$('selname');if(el)el.textContent=n||'未选择';
  document.querySelectorAll('#list tr[data-name],#archlist tr[data-name]').forEach(tr=>
    tr.classList.toggle('sel',tr.dataset.name===n));}
async function delWork(){
  if(!selName)return toast('请先在 ② 选中条目');
  if(!confirm('确定删除 '+selName+' 的工作目录?\n字幕、译文等将全部删除,视频保留'))return;
  const j=await post('/del',{name:selName});
  if(!j.ok)toast('失败:'+j.err);else{setSel(null);refresh()}
}
async function delVid(){
  if(!selName)return toast('请先在 ② 选中条目');
  if(!confirm('确定删除 '+selName+' 的视频文件?\n字幕/译文等工作目录内其他文件保留'))return;
  const j=await post('/delvid',{name:selName});
  if(!j.ok)toast('失败:'+j.err);else{toast('已删除 '+j.n+' 个视频','ok');refresh()}
}
async function archiveWork(){
  if(!selName)return toast('请先在 ② 选中条目');
  const j=await post('/archive',{name:selName});
  if(!j.ok)toast('失败:'+j.err);else{setSel(null);toast('已归档,删除 '+j.n+' 个视频','ok');refresh()}
}
async function unarchiveWork(){
  if(!selName)return toast('请先在 ② 选中条目');
  const j=await post('/unarchive',{name:selName});
  if(!j.ok)toast('失败:'+j.err);else{setSel(null);toast('已移回 output/','ok');refresh()}
}
async function openDir(){
  const j=await post('/open',{});
  if(!j.ok)toast('失败:'+j.err);
}
async function runCmd(){
  const t=$('ccmd').value.trim();
  if(!t)return toast('请输入命令,如 download sm123 -v 720p');
  const j=await post('/runcmd',{text:t});
  if(!j.ok)toast('失败:'+j.err);else{$('ccmd').value='';refresh();refreshJobs()}
}
let localPath='';
function pickDone(p){localPath=p;$('locline').textContent=p}
$('vfile').onchange=async e=>{  // 同打码选图片:原生对话框选文件 -> 上传临时目录
  const f=e.target.files[0];if(!f)return;
  const line=$('locline');const old=localPath;
  line.textContent='上传中…';
  try{
    // XHR 才能显示百分比:几百 MB 的视频只有「上传中…」会让人以为卡死
    const j=await new Promise((res,rej)=>{
      const x=new XMLHttpRequest();
      x.open('POST','/upload-video?name='+encodeURIComponent(f.name));
      x.upload.onprogress=ev=>{if(ev.lengthComputable)
        line.textContent='上传中…'+Math.round(ev.loaded/ev.total*100)+'%'};
      x.onload=()=>{try{res(JSON.parse(x.responseText))}catch(err){
        rej(new Error('上传响应异常(服务返回 '+x.status+')'))}};
      x.onerror=()=>rej(new Error('上传失败(网络或服务中断)'));
      x.send(f);
    });
    if(!j.ok)throw new Error(j.err||'上传失败');
    pickDone(j.path);
  }catch(err){pickDone(old);toast('失败:'+err.message)}
  e.target.value='';
};
async function runSub(){
  const f=$('subfile').value.trim();
  if(!f)return toast('请先填写本地字幕文件路径');
  const j=await post('/subtool',{op:$('subop').value,file:f,name:selName,
    extra:$('extra').value.trim(),label:$('subrun').textContent});
  $('submsg').textContent=j.ok?'已提交':'失败:'+j.err;
  if(!j.ok)toast('失败:'+j.err);else refreshJobs();
}
async function showUsage(){
  const j=await(await fetch('/usage')).json();
  alert(j.text||'暂无用量记录');
}
let apiProfiles=[],apiCur=1;
async function openApi(){
  $('apibox').style.display='block';
  await apiLoad();
}
function apiCell(v,ph){return `<input type=text class=apiIn value="${esc(v||'')}" placeholder="${esc(ph)}" style="width:100%;box-sizing:border-box">`}
function apiKeyCell(v){return `<input type=password class=apiIn value="${esc(v||'')}" placeholder="sk-..." style="width:100%;box-sizing:border-box">`}
function renderApi(){
  const tb=$('apiTbl').querySelector('tbody');
  tb.innerHTML=apiProfiles.map(p=>{
    const cur=p.slot===apiCur;
    return `<tr data-slot="${p.slot}" style="${cur?'background:rgba(80,140,80,.12)':''}">
<td>${p.slot}${cur?' ★':''}</td>
<td>${apiCell(p.api_base,'https://.../v1')}</td>
<td>${apiKeyCell(p.api_key)}</td>
<td>${apiCell(p.model,'如 deepseek-chat')}</td>
<td><button onclick=apiUse(${p.slot}) ${cur?'disabled':''}>${cur?'当前':'使用'}</button>
<button onclick=apiTest(${p.slot}) title="按这一行填的值发一次最小请求">测试</button></td></tr>`}).join('');
}
async function apiLoad(){
  const j=await(await fetch('/api-config')).json();
  if(!j.ok)return toast('失败:'+j.err);
  apiProfiles=j.profiles||[];
  apiCur=j.current||1;
  renderApi();
  $('apiEff').textContent=`当前生效:第 ${j.current} 组 · ${j.effective_base||'(空)'} · ${j.effective_model||'(空)'}`
    +` · 来源:${j.source} · 文件:${j.path||'(尚未创建)'}`;
  $('apimsg').textContent='';
}
function apiRow(slot){
  const tr=$('apiTbl').querySelector(`tbody tr[data-slot="${slot}"]`);
  const ins=tr.querySelectorAll('input');
  return {slot:slot,api_base:ins[0].value.trim(),api_key:ins[1].value.trim(),model:ins[2].value.trim()};
}
function apiCollect(){return apiProfiles.map(p=>apiRow(p.slot))}
async function apiSave(){
  const j=await post('/api-config',{profiles:apiCollect(),current:apiCur});
  $('apimsg').textContent=j.ok?'已写入 .env':'失败:'+j.err;
  if(!j.ok)toast('失败:'+j.err);else apiLoad();
}
async function apiUse(slot){
  const j=await post('/api-config',{profiles:apiCollect(),current:slot});
  if(!j.ok)return toast('失败:'+j.err);
  apiCur=slot;renderApi();
  $('apimsg').textContent=`已切换到第 ${slot} 组`;
  apiLoad();
}
async function apiTest(slot){
  $('apimsg').textContent='测试中(最多 15 秒)…';
  const j=await post('/api-test',apiRow(slot));
  $('apimsg').textContent=j.ok?(`第 ${slot} 组可用:`+j.msg):(`第 ${slot} 组不可用:`+j.err);
}
async function openGlossary(){
  $('glbox').style.display='block';
  await glossLoad();
}
function glossScope(){return {scope:$('glscope').value,name:selName||''}}
async function glossLoad(){
  const s=glossScope();
  const j=await(await fetch('/glossary?scope='+encodeURIComponent(s.scope)+'&name='+encodeURIComponent(s.name))).json();
  if(!j.ok){$('glmsg').textContent='失败:'+j.err;$('glpath').textContent='';return}
  $('glpath').textContent=j.path;
  $('gltext').value=j.text||'';
  $('glmsg').textContent=j.count+' 条';
}
async function glossSave(){
  const s=glossScope();
  const j=await post('/glossary',{scope:s.scope,name:s.name,text:$('gltext').value});
  $('glmsg').textContent=j.ok?('已保存,'+j.count+' 条'):('失败:'+j.err);
}
async function glossCand(){
  if(!selName)return toast('请先在 ② 选中条目');
  const j=await(await fetch('/glossary-candidates?name='+encodeURIComponent(selName))).json();
  if(!j.ok)return toast('失败:'+j.err);
  if(!j.candidates.length)return toast('未识别出候选角色名');
  const have=$('gltext').value;
  const keys=new Set(have.split('\n').map(l=>l.split(/[\t ]/)[0].trim()));
  const add=j.candidates.filter(c=>!keys.has(c));
  if(!add.length)return $('glmsg').textContent='候选角色名已全部在表中';
  $('gltext').value=(have&&!have.endsWith('\n')?have+'\n':have)+add.map(c=>c+'\t').join('\n')+'\n';
  $('glmsg').textContent='已追加 '+add.length+' 条候选,填写译名后点保存';
}
async function job(action,opts,btn){
  // 任务名用按钮自己的文案,列表里显示的和用户点的按钮永远一致
  const label=(btn&&btn.textContent||'').trim();
  if(btn&&btn.dataset.busy)return;  // 连点会排两个任务,费用类就是两份账单
  // 覆盖成果与花钱的操作先说清后果
  const ask=
    action==='render'?'生成字幕会覆盖工作目录里已有的字幕文件(.ass/.bcc),继续?':
    action==='burn'?'烧录会覆盖同名 .burned.mp4(有 masks.json 时还会先重做并覆盖 .masked.mp4),继续?':
    (action==='run'&&opts.force)?
      '会无视已有结果整片重跑 OCR 与翻译,消耗 API 额度,继续?':
    (action==='translate'&&opts.force)?
      '重翻会忽略现有译文与缓存、整片重新翻译,消耗 API 额度,继续?':'';
  if(ask&&!confirm(ask))return;
  if(btn){btn.dataset.busy='1';setTimeout(()=>{delete btn.dataset.busy},1500)}
  // 请求体只有具名字段:服务端按 action 决定怎么拼 argv,不再由前端镜像命令行
  const j=await post('/job/'+action,{name:selName,label,
    url:$('url').value.trim(),path:localPath,workflow:$('wf').value,
    long:$('long').value,
    extra:$('extra').value.trim(),debug:$('dbg').checked,...(opts||{})});
  if(!j.ok)toast('失败:'+j.err);else{refresh();refreshJobs()}
}
async function openLogin(){
  $('loginbox').style.display='block';
  $('logincookiemsg').textContent='读取当前登录态…';
  const j=await(await fetch('/bili-cookie')).json();
  $('logincookie').value=j.cookie||'';
  $('logincookiemsg').textContent=(j.cookie?'当前已保存到 ':'登录态将保存到 ')+(j.path||'.env')+' 的 BILI_COOKIE';
  $('logincookie').focus();
}
function closeLogin(){
  $('loginbox').style.display='none';
}
async function loginWithCookie(){
  const text=$('logincookie').value.trim();
  if(!text)return toast('请先粘贴 cookie');
  const msg=$('logincookiemsg');
  msg.textContent='校验中…';
  const j=await post('/login-cookie',{cookie:text});
  if(!j.ok){msg.textContent='失败:'+j.err;return}
  msg.textContent='登录成功'+(j.uname?'('+j.uname+')':'')+',已写入 '+j.path+' 的 BILI_COOKIE';
}
let jobsLen=-1,selJob=-1;
let lastJobs=null;  // 最近一次任务快照(由 SSE 推送)
function renderJobs(j){
  const box=$('jobs');
  if(!j.jobs.length){box.innerHTML='<div class=hint>还没有任务:在 ① 下载或上传视频后会出现在这里</div>';
    jobsLen='';selJob=-1;return}
  // 自动跟随最新一条:新任务出现(或本来就在底部)就滚到底;用户自己往上翻了就守着他的位置
  const prevLen=jobsLen;
  const atBottom=box.scrollHeight-box.scrollTop-box.clientHeight<8;
  jobsLen=j.n;
  // 全量重建会把用户正在看的位置弹回顶部:重建前后自己保存/恢复滚动
  const keepTop=box.scrollTop;
  box.innerHTML=j.jobs.map((x,i)=>`<div class="job ${x.st}${i===selJob?' sel':''}" ${x.st==='fail'&&x.line?`title="${esc(x.line)}"`:''} onclick=pickJob(${i})>`+
    (x.st==='run'?'⏳ ':x.st==='done'?'✅ ':'❌ ')+
    (x.label?`<b>${esc(x.label)}</b> `:'')+
    esc(x.st==='run'?(x.line||'启动中…'):x.st==='done'?'已完成':(x.line?`失败:${x.line}`:'失败'))+`</div>`).join('');
  const grew=prevLen===''||prevLen<0||j.n>prevLen;
  box.scrollTop=(grew||atBottom)?box.scrollHeight:keepTop;
}
function pickJob(i){selJob=i;if(lastJobs)renderJobs(lastJobs)}
async function killJob(){
  if(selJob<0)return toast('请先在 ③ 选中任务');
  const j=await post('/kill',{idx:selJob});
  if(!j.ok)toast('失败:'+j.err);else refreshJobs();
}
let lastList='';
function listRow(it){
  const tr=document.createElement('tr');
  const id=it.id||it.name;  // 归档条目的列表名是 archive/<名>
  tr.dataset.name=id;
  if(id===selName)tr.classList.add('sel');
  let badge='';
  if(!it.work)badge='<span class="badge warn">未抽取</span>';
  else if(it.ass)badge='<span class="badge ok">已生成字幕</span>';
  if(it.unt>0)badge+=` <span class="badge warn">${it.unt} 条未译</span>`;
  tr.innerHTML=`<td>${esc(it.name)}${badge}</td>`+
    `<td>${it.crop?esc(it.crop):'默认'}</td>`+
    `<td>${it.video?'有视频':'无视频'}${it.work?' / 有工作目录':''}</td>`;
  tr.onclick=()=>setSel(id);
  return tr;
}
async function refresh(){
  if(document.hidden)return;  // 后台标签页不轮询:任务状态本来就由 SSE 推
  const j=await(await fetch('/list')).json();
  const s=JSON.stringify(j.items);
  if(s===lastList)return;  // 无变化不重建表格,避免重建瞬间吞掉点击
  lastList=s;
  const tb=$('list');
  // 表头在 #listhead(静态一行,不随列表滚动);清空重建时要连 colgroup 一起补回,
  // 否则列宽退回等分,与表头对不齐
  tb.innerHTML=COLS;
  const active=j.items.filter(it=>!it.archived);
  const arch=j.items.filter(it=>it.archived);
  if(!active.length&&!arch.length){
    tb.innerHTML+='<tr><td colspan=3 style=color:#888>output/ 还是空的:在 ① 输入 sm 号点「下载并翻译」,'+
      '或点「选视频…」上传本地视频</td></tr>';
  }
  active.forEach(it=>tb.appendChild(listRow(it)));
  // 归档是另一个列表:自己的表头,默认收起(元素不重建,展开状态自然保留)
  const at=$('archlist');
  at.innerHTML=COLS;
  arch.forEach(it=>at.appendChild(listRow(it)));
  $('archn').textContent=arch.length;
  $('archwrap').style.display=arch.length?'':'none';
}
async function openInfo(){
  if(!selName)return toast('请先在 ② 选中条目');
  const j=await(await fetch('/info?name='+encodeURIComponent(selName))).json();
  if(!j.ok)return toast('失败:'+j.err);
  $('infoname').textContent=selName;
  $('infotext').value=j.text;
  $('infomsg').textContent='';
  $('infobox').style.display='block';
}
async function copyInfoText(){
  const t=$('infotext').value;
  try{await navigator.clipboard.writeText(t);$('infomsg').textContent='已复制到剪贴板'}
  catch(e){prompt('浏览器拒绝访问剪贴板,请手动复制:',t)}
}
async function saveInfo(){
  if(!selName)return toast('请先在 ② 选中条目');
  const j=await post('/info-save',{name:selName,text:$('infotext').value});
  if(!j.ok)return toast('失败:'+j.err);
  $('infotext').value=j.text;
  $('infomsg').textContent=j.replaced?'已保存,并按术语表替换了简介/标签里的敏感词':'已保存到 info.txt';
}
async function copyTag(){
  if(!selName)return toast('请先在 ② 选中条目');
  const j=await(await fetch('/tags?name='+encodeURIComponent(selName))).json();
  if(!j.ok)return toast('失败:'+j.err);
  if(!j.tags.length)return toast('info 里没有标签行(旧下载或模板去掉了 {tags})');
  $('tagname').textContent=selName;
  $('taglist').innerHTML=j.tags.map(t=>
    `<button class=tagb onclick=cpTag(this) data-t="${esc(t)}">${esc(t)}</button>`).join('');
  $('tagbox').style.display='block';
}
async function cpTag(b){
  try{await navigator.clipboard.writeText(b.dataset.t);
    b.textContent='✓ 已复制';setTimeout(()=>b.textContent=b.dataset.t,800)}
  catch(e){prompt('浏览器拒绝访问剪贴板,请手动复制:',b.dataset.t)}
}
let upLoading=false;   // /upload-meta 还没回来:期间禁用表单,免得先输入再被预填覆盖
let upOrigTitle='';    // info.txt 原标题,标题留空时服务端用它,预览要显示出来
let upUploaded=null;   // 该条目已投稿记录(upload.json):提交前弹确认,确认后才带 force 重投
let upTagGroups=[];    // .env 的 UPLOAD_TAG_GROUPS:下拉选一组填进标签框(填完还能手改)
function useTagGroup(){  // 选标签组 → 覆写标签框(标签框最终内容才是提交的 tag)
  const g=upTagGroups.find(x=>x.name===$('uptaggroup').value);
  if(g)$('uptags').value=g.tags;
}
function delayText(v){  // datetime-local 值 → 按钮文本(当天只显时分,跨天带月-日;空=立即)
  if(!v)return '立即';
  const m=/^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})/.exec(v);
  if(!m)return v;
  const d=new Date(),p=n=>String(n).padStart(2,'0');
  const today=d.getFullYear()+'-'+p(d.getMonth()+1)+'-'+p(d.getDate());
  return (m[1]+'-'+m[2]+'-'+m[3]===today?'':m[2]+'-'+m[3]+' ')+m[4]+':'+m[5];
}
function renderDelay(){  // 按钮文本 = 当前所选时刻(空=立即)
  const v=$('updelay').value;
  $('updelaybtn').textContent=delayText(v);
  $('updelaybtn').classList.toggle('set',!!v);
}
function openDelayPicker(){  // 点按钮弹浏览器原生日期时间选择器(文本框不可见;暗色靠 CSS color-scheme)
  const el=$('updelay');
  if(el.disabled)return;
  if(el.showPicker)el.showPicker();  // Chrome 99+;不支持的浏览器退化为聚焦
  else el.focus();
}
function upFinalTitle(){  // 最终视频标题:与 upload.upload() 的拼接一致(前缀+标题,截 80 字)
  const p=$('upprefix').value||'';
  const t=($('uptitle').value||'').trim()||upOrigTitle;  // 标题留空时服务端用 info.txt 原标题
  return (p+t).slice(0,80);  // 前缀不 trim:服务端就是 prefix+title 直接拼
}
function dtParts(ts){  // 时间戳 → 本地日期与 24 小时制时分(两位字符串)
  const d=new Date(ts),p=n=>String(n).padStart(2,'0');
  return {date:d.getFullYear()+'-'+p(d.getMonth()+1)+'-'+p(d.getDate()),hour:p(d.getHours()),min:p(d.getMinutes())};
}
function dtLocal(ts){  // 时间戳 → 'YYYY-MM-DDTHH:MM'(本地时间,写进隐藏的 datetime-local)
  const p=dtParts(ts);return p.date+'T'+p.hour+':'+p.min;
}
function setDelayUI(secs){  // 秒数 → 隐藏的 datetime-local 值 + 按钮文本;分钟向上取整
  $('updelay').value=secs?dtLocal(Math.ceil((Date.now()+secs*1000)/60000)*60000):'';
  renderDelay();
}
function upDelaySecs(){  // 隐藏的 datetime-local 值 → 从现在起的秒数(空=0 立即);非法/已过返回 NaN
  const v=$('updelay').value;
  if(!v)return 0;
  const m=/^(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2})(?::(\d{2}))?$/.exec(v);
  if(!m)return NaN;
  // 按本地时区构造(不用 new Date(字符串):各浏览器对日期串的解释不一)
  const d=new Date(+m[1],+m[2]-1,+m[3],+m[4],+m[5],+(m[6]||0));
  // 回读比对:不存在的时刻(02-30、夏令时缺口)不静默顺延
  if(d.getFullYear()!=+m[1]||d.getMonth()!=+m[2]-1||d.getDate()!=+m[3]
    ||d.getHours()!=+m[4]||d.getMinutes()!=+m[5]||d.getSeconds()!=+(m[6]||0))
    return NaN;
  const secs=Math.round((d.getTime()-Date.now())/1000);
  return secs>0?secs:NaN;  // 已过的时刻不静默变成立即发布
}
function upPreview(){  // 预览放在标题下面:填了标题却最终变成别的,这里能当场看见
  $('uppreview').textContent='最终视频标题:'+(upFinalTitle()||'(空)');
}
async function openUpload(){  // 投稿确认弹窗:预填原标题/简介/标签,标题由用户填写
  if(!selName)return toast('请先在 ② 选中条目');
  $('upname').textContent=selName;$('upmsg').textContent='加载元信息…';
  $('upbox').style.display='block';
  // 预填是异步的:加载期间禁用输入,否则用户先打的字会被到达的预填无条件覆盖
  // (2026-12-12 那次投稿即此:弹窗里填了中文标题,提交上去的却是 info.txt 日文原标题)
  const ctl=[...$('upbox').querySelectorAll('input,select,textarea')];
  upLoading=true;ctl.forEach(el=>el.disabled=true);
  // 先清空再填:否则「只在空框里填」会把上一条目残留的标题/简介/标签留在框里
  ctl.forEach(el=>el.value='');  // select 也清(分区/视频下拉不继承上一条目)
  $('upvideo').innerHTML='';upOrigTitle='';upPreview();
  let j;
  try{j=await(await fetch('/upload-meta?name='+encodeURIComponent(selName))).json()}
  catch(e){j={ok:false,err:'加载失败:'+e}}
  if(!j.ok){
    upLoading=false;ctl.forEach(el=>el.disabled=false);
    toast('失败:'+j.err);$('upbox').style.display='none';return
  }
  // 填值一律「只在空框里填」:禁用已挡住竞态,这里再兜一层,绝不覆盖用户已写的内容
  const fill=(el,v)=>{if(el&&!el.value)el.value=v};
  fill($('upprefix'),j.prefix||'');
  const mb=n=>n>=1048576?(n/1048576).toFixed(1)+' MB':(n/1024).toFixed(0)+' KB';
  const vs=$('upvideo');
  // 没有默认项(只剩烧录/切片版)时插一个空选项,避免浏览器自动选中第一项偷偷改变投稿对象
  const ph=j.video?'':'<option value="" selected>— 请选择要投稿的视频 —</option>';
  vs.innerHTML=ph+(j.videos||[]).map(v=>
    `<option value="${esc(v.name)}"${v.name===j.video?' selected':''}>${esc(v.label)}｜${esc(v.name)}｜${mb(v.size)}</option>`).join('');
  upOrigTitle=j.orig_title||'';
  upUploaded=j.uploaded||null;
  const t=$('uptitle');t.placeholder=j.orig_title||'';
  fill(t,j.title);
  fill($('updesc'),j.desc);
  fill($('uptags'),j.tags);
  upTagGroups=j.tag_groups||[];
  $('uptaggroup').innerHTML=upTagGroups.map(g=>`<option value="${esc(g.name)}">${esc(g.name)}</option>`).join('');
  $('uptaggroup').value=upTagGroups.some(g=>g.name===j.tag_group)?j.tag_group:(upTagGroups[0]?upTagGroups[0].name:'');
  $('upgroupcell').style.display=upTagGroups.length?'inline-flex':'none';
  fill($('uptid'),String(j.tid));
  if(!$('uptid').value)$('uptid').value='22';
  setDelayUI(j.delay||0);
  upLoading=false;ctl.forEach(el=>el.disabled=false);
  upPreview();
  $('upmsg').textContent=(!(j.videos||[]).length?'工作目录里没有视频文件,无法投稿'
    :(j.video?'':'没有打码版/原视频,请在上方选择要投稿的视频'))
    +(upUploaded?' 该条目已投稿过('+(upUploaded.bvid||'?')+'),提交前会再次确认':'');
}
async function savePrefix(){
  const j=await post('/upload-prefix',{prefix:$('upprefix').value});
  if(!j.ok)toast('失败:'+j.err);else $('upmsg').textContent='前缀已保存到 .env';
}
async function doUpload(){
  if(upLoading)return toast('元信息还在加载,请稍候');
  if(!$('upvideo').value)return toast('请先选择要投稿的视频');
  if(!$('uptitle').value.trim()&&$('upprefix').value.trim())
    return toast('标题为空时不能只用前缀,请填写标题');
  const dsecs=upDelaySecs();
  if(Number.isNaN(dsecs))return toast('定时时间无效或已过,请重新选择(留空=立即发布)');
  // 已投稿过:弹窗确认后才带 force 重投(服务端默认仍拦截,CLI 走 --force)
  if(upUploaded&&!confirm('该条目已投稿过('+(upUploaded.bvid||'?')+'),再次投稿会重复发布,确定继续?'))return;
  $('upmsg').textContent='提交中…最终标题:'+upFinalTitle();
  const j=await post('/upload',{name:selName,video:$('upvideo').value,title:$('uptitle').value,
    desc:$('updesc').value,tags:$('uptags').value,
    tid:+$('uptid').value||0,delay:dsecs,prefix:$('upprefix').value,
    force:!!upUploaded});
  if(!j.ok)toast('失败:'+j.err);
  else{toast('已提交投稿,进度见 ③ 任务列表','ok');$('upbox').style.display='none';refreshJobs()}
}
async function quitApp(){
  if(!confirm('确定退出 jpsub 程序?正在运行的任务将被终止'))return;
  quitting=true;  // 停掉心跳,让 /quit 的退出流程不受干扰
  try{await post('/quit',{from:'button'})}catch(e){}
  window.close();  // 页面随程序一同关闭(浏览器允许时);失败则显示遮罩提示
  const d=document.createElement('div');
  d.style.cssText='position:fixed;inset:0;background:rgba(0,0,0,.85);color:#eee;display:flex;align-items:center;justify-content:center;font-size:22px;z-index:99999';
  d.textContent='程序已退出,请关闭此页面';
  document.body.appendChild(d);
}
// ---- 心跳:程序退出(无论何种方式)后自动关闭页面/显示遮罩 ----
let quitting=false;  // 主动退出中:停掉心跳,避免打断 /quit 的退出流程
setInterval(async()=>{
  if(quitting)return;
  try{
    const r=await fetch('/ping?t='+Date.now());
    if(!r.ok)throw 0;
  }catch(e){
    if(document.getElementById('deadov'))return;
    window.close();  // 浏览器允许时直接关页(脚本打开的窗口可以)
    const d=document.createElement('div');d.id='deadov';
    d.style.cssText='position:fixed;inset:0;background:rgba(0,0,0,.85);color:#eee;display:flex;align-items:center;justify-content:center;font-size:22px;z-index:99999';
    d.textContent='程序已退出,请关闭此页面';
    document.body.appendChild(d);
  }
},3000);
// 关闭/刷新页面不影响程序(仅网页「退出程序」按钮才终止)
// ---- 字幕区选择器(页内弹层,框选生成 --crop 参数) ----
let cname=null,cw=0,ch=0,cdur=0,cropT=0,csel=null,cdrag=null,chov=null,cfetch=false,cpending=null,clast=null;
const fmtT=s=>`${Math.floor(s/60)}:${(s%60).toFixed(1).padStart(4,'0')}`;
const parseT=s=>{s=String(s).trim();if(/^\d+(\.\d+)?$/.test(s))return+s;
  const p=s.split(':');if(p.length>3)return NaN;
  return p.reduce((a,v)=>a*60+(+v||0),0)};
async function openCrop(){
  if(!selName)return toast('请先在 ② 选中条目');
  const j=await(await fetch('/crop-meta?name='+encodeURIComponent(selName))).json();
  if(!j.ok)return toast('失败:'+j.err);
  cname=selName;cw=j.vw;ch=j.vh;cdur=j.dur;csel=null;cdrag=null;chov=null;
  $('cropname').textContent=selName;
  $('cropval').value=j.crop||'';
  $('cropmsg').textContent='';
  $('cropt').value=fmtT(0);
  const sl=$('cropslider');sl.max=cdur;sl.value=0;
  $('cropbox').style.display='block';
  const cv=$('cropcv');cv.width=cw;cv.height=ch;
  cropT=0;loadCropFrame();
}
function closeCrop(){$('cropbox').style.display='none';refresh()}
function loadCropFrame(){  // 单飞+尾随:快速拖动滑杆时只补最新一帧
  if(cfetch){cpending=cropT;return}
  cfetch=true;
  const im=new Image();
  im.onload=()=>{clast=im;drawCrop(im);cfetch=false;
    if(cpending!==null){cpending=null;loadCropFrame()}};
  im.onerror=()=>{cfetch=false};
  im.src='/crop-frame?name='+encodeURIComponent(cname)+'&t='+cropT.toFixed(3)+'&r='+Math.random();
}
function calcCrop(r){  // 原视频像素矩形 -> --crop 的 上:下:左:右 边距比例
  const top=r[1]/ch,bot=1-(r[1]+r[3])/ch,left=r[0]/cw,right=1-(r[0]+r[2])/cw;
  return [top,bot,left,right].map(v=>Math.max(0,Math.min(1,v)).toFixed(4)).join(':');
}
function drawCrop(im){  // 不传图时用缓存帧重绘,避免拖动/松手后画面变黑
  const cv=$('cropcv'),ctx=cv.getContext('2d');
  ctx.clearRect(0,0,cw,ch);
  im=im||clast;
  if(im)ctx.drawImage(im,0,0,cw,ch);
  for(const r of [chov,csel]){
    if(!r)continue;
    ctx.strokeStyle=r===csel?'#0f0':'#f44';
    ctx.setLineDash(r===csel?[]:[5,3]);ctx.lineWidth=2;
    ctx.strokeRect(r[0],r[1],r[2],r[3]);ctx.setLineDash([]);
  }
}
const cropsc=()=>{const r=$('cropcv').getBoundingClientRect();return r.width/cw};
$('cropov').oncontextmenu=e=>e.preventDefault();
function normSel(x0,y0,x1,y1){  // 任意两点 -> 规范化选框(≥5px 才有效)
  const x=Math.max(0,Math.round(Math.min(x0,x1))),y=Math.max(0,Math.round(Math.min(y0,y1)));
  const w=Math.min(Math.round(Math.abs(x1-x0)),cw-x),h=Math.min(Math.round(Math.abs(y1-y0)),ch-y);
  return (w<5||h<5)?null:[x,y,w,h];
}
function nearSel(px,py){  // 距选框边缘 8px 内返回可拖的边/角 {l,t,r,b}
  if(!csel)return null;
  const T=8/cropsc(),[x,y,w,h]=csel;
  const l=Math.abs(px-x)<=T,r=Math.abs(px-(x+w))<=T,t=Math.abs(py-y)<=T,b=Math.abs(py-(y+h))<=T;
  const inx=px>=x-T&&px<=x+w+T,iny=py>=y-T&&py<=y+h+T;
  if(!((l||r)&&iny)&&!((t||b)&&inx))return null;
  return {l,t,r,b};
}
$('cropov').onpointerdown=e=>{
  const r=$('cropcv').getBoundingClientRect(),s=cropsc();
  const px=(e.clientX-r.left)/s,py=(e.clientY-r.top)/s;
  $('cropov').setPointerCapture(e.pointerId);
  if(e.button===2){  // 右键:靠近已有选框边缘/角则调整大小,否则忽略
    const g=nearSel(px,py);
    if(g&&csel)cdrag={mode:'rsz',g,orig:csel.slice(),ox:px,oy:py};
    return;
  }
  if(e.button!==0)return;
  const g=nearSel(px,py);  // 边缘带优先调整大小,框内则移动,框外重新框选
  if(g&&csel){cdrag={mode:'rsz',g,orig:csel.slice(),ox:px,oy:py};return}
  if(csel&&px>csel[0]&&px<csel[0]+csel[2]&&py>csel[1]&&py<csel[1]+csel[3]){
    cdrag={mode:'mv',orig:csel.slice(),ox:px,oy:py};return}
  cdrag={mode:'new',x0:px,y0:py};chov=[px,py,px,py];
};
$('cropov').onpointermove=e=>{
  const r=$('cropcv').getBoundingClientRect(),s=cropsc();
  const px=(e.clientX-r.left)/s,py=(e.clientY-r.top)/s;
  if(!cdrag){$('cropov').style.cursor=nearSel(px,py)?'nwse-resize':'crosshair';return}
  if(cdrag.mode==='new'){
    chov=[cdrag.x0,cdrag.y0,px-cdrag.x0,py-cdrag.y0];  // strokeRect 接受负宽高,实时预览跟随鼠标
    drawCrop();return;
  }
  if(cdrag.mode==='mv'){  // 左键移动:整体平移,钳制在画面内
    const [x,y,w,h]=cdrag.orig;
    chov=[Math.max(0,Math.min(x+px-cdrag.ox,cw-w)),Math.max(0,Math.min(y+py-cdrag.oy,ch-h)),w,h];
    drawCrop();return;
  }
  const [x,y,w,h]=cdrag.orig,g=cdrag.g;  // 右键调整:拖到的位置替换对应边
  const x0=g.l?px:x,x1=g.r?px:x+w,y0=g.t?py:y,y1=g.b?py:y+h;
  chov=[x0,y0,x1-x0,y1-y0];
  drawCrop();
};
$('cropov').onpointerup=e=>{
  if(!cdrag)return;
  const r=$('cropcv').getBoundingClientRect(),s=cropsc();
  const px=(e.clientX-r.left)/s,py=(e.clientY-r.top)/s;
  let sel=null;
  if(cdrag.mode==='new')sel=normSel(cdrag.x0,cdrag.y0,px,py);
  else if(cdrag.mode==='mv')sel=[Math.round(chov[0]),Math.round(chov[1]),cdrag.orig[2],cdrag.orig[3]];
  else{const [x,y,w,h]=cdrag.orig,g=cdrag.g;
    sel=normSel(g.l?px:x,g.t?py:y,g.r?px:x+w,g.b?py:y+h)||csel}  // 拖太小则保持原框
  cdrag=null;chov=null;
  if(sel){csel=sel;$('cropval').value=calcCrop(csel);$('cropmsg').textContent=''}
  drawCrop();
};
function setCropT(v){
  cropT=Math.min(cdur,Math.max(0,v));
  $('cropt').value=fmtT(cropT);$('cropslider').value=cropT;
  loadCropFrame();
}
$('cropt').onchange=()=>{const v=parseT($('cropt').value);if(!isNaN(v))setCropT(v)};
$('cropslider').oninput=()=>setCropT(+$('cropslider').value);
async function saveCrop(){
  if(!$('cropval').value)return toast('请先在画面上拖框选择字幕区');
  const j=await post('/crop-save',{name:cname,crop:$('cropval').value});
  if(!j.ok)toast('失败:'+j.err);
  else{$('cropmsg').textContent='已保存,抽帧时将优先使用';refresh()}
}
async function clearCrop(){
  const j=await post('/crop-save',{name:cname,crop:null});
  if(!j.ok)toast('失败:'+j.err);
  else{$('cropval').value='';$('cropmsg').textContent='已清除,恢复默认字幕区';refresh()}
}
function syncSubBtn(){
  const op=$('subop');
  $('subrun').textContent=op.selectedOptions[0].textContent;
}
$('subop').onchange=syncSubBtn;syncSubBtn();
// 归档列表默认收起;展开时折叠工作目录列表(两个列表抢同一块高度)
function toggleArch(){
  const open=$('archbtn').getAttribute('aria-expanded')!=='true';
  $('archbtn').setAttribute('aria-expanded',open);
  $('archarrow').textContent=open?'▾':'▸';
  $('archlisthead').style.display=open?'':'none';
  $('archlistbox').style.display=open?'':'none';
  $('listhead').style.display=open?'none':'';
  $('listbox').style.display=open?'none':'';
}
$('archlisthead').style.display='none';
$('archlistbox').style.display='none';
refresh();
// 任务状态由服务端推送(SSE):首帧就是当前快照,不用先拉一次
subscribe('jobs',j=>{lastJobs=j;renderJobs(j)},()=>{});
function refreshJobs(){if(lastJobs)renderJobs(lastJobs)}
// 「识别」下拉的初始值取 .env 的 WORKFLOW(本次运行仍可改)
fetch('/api/boot').then(r=>r.json()).then(j=>{
  if(j&&j.workflow&&$('wf'))$('wf').value=j.workflow;
}).catch(()=>{});
setInterval(refresh,3000);  // 条目列表按秒级刷新;任务状态走推送
