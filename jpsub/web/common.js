// 三个页面共用的运行时:DOM 取值/转义 + 统一请求入口 + 轻提示 + SSE 订阅 + 初始数据。
// 以前每页各写一份 post/post2、esc、$,失败处理各不相同(有的 alert、有的静默、
// 有的直接把 fetch 的异常冒到控制台)。现在只有这一处:调用方只判 ok/err。
const $ = (id) => document.getElementById(id);
const esc = (s) => String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');

// 轻提示:错误不该靠 alert 打断(不区分轻重、不留痕迹、挡操作)。
// 只有「不可逆操作确认」仍用 confirm。aria-live 让状态变化对读屏可见。
let _toastBox = null;
function toast(text, kind) {
  if (!text) return;
  if (!_toastBox) {
    _toastBox = document.createElement('div');
    _toastBox.id = 'toast';
    _toastBox.setAttribute('aria-live', 'polite');
    document.body.appendChild(_toastBox);
  }
  const el = document.createElement('div');
  el.className = 't' + (kind === 'ok' ? ' ok' : '');
  el.textContent = String(text);
  _toastBox.appendChild(el);
  setTimeout(() => el.remove(), kind === 'ok' ? 2600 : 6000);
}

// opts.keepalive:页面正在卸载(pagehide 里的自动保存)时必须带上,
// 否则浏览器在导航开始时丢弃请求,用户的最后一次改动就静默丢了。
async function post(path, body, opts) {
  let r;
  try {
    r = await fetch(path, {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify(body || {}),
      keepalive: !!(opts && opts.keepalive),
    });
  } catch (e) {
    return {ok: false, err: '连不上程序(可能已退出),请刷新页面或重启'};
  }
  try {
    const j = await r.json();
    // 端点契约:成功 {ok:true,...} / 失败 {ok:false,err}。缺 ok 的响应视为异常,
    // 避免调用方把 {} 当成成功静默继续
    if (!j || typeof j !== 'object') return {ok: false, err: '服务返回异常(HTTP ' + r.status + ')'};
    if (j.ok === undefined) return {ok: false, err: j.err || ('服务返回异常(HTTP ' + r.status + ')')};
    return j;
  } catch (e) {
    return {ok: false, err: '服务返回异常(HTTP ' + r.status + ',不是 JSON)'};
  }
}

async function getJSON(path) {
  let r;
  try {
    r = await fetch(path);
  } catch (e) {
    return {ok: false, err: '连不上程序(可能已退出)'};
  }
  try {
    const j = await r.json();
    return j && typeof j === 'object' ? j : {ok: false, err: '服务返回异常'};
  } catch (e) {
    return {ok: false, err: '服务返回异常(HTTP ' + r.status + ')'};
  }
}

async function boot() {
  const j = await getJSON('/api/boot');
  if (!j.ok) throw new Error(j.err || '读不到初始数据');
  return j;
}

// SSE 订阅:一个通道一条连接。状态变化由服务端推送,页面不再定时轮询;
// EventSource 自带重连(断开后 3 秒重试),重连首帧就是当前真实状态。
// 页内自我重载(保存后、翻译完成后)不算"用户关页":那一刻绝不能发 /quit,
// 否则服务端当成关页,页面上就变成「程序已退出」。关页/刷新(用户操作)才发。
let selfReloading = false;
function reloadPage() {
  selfReloading = true;
  location.reload();
}

// 页面卸载时也要发 JSON:sendBeacon 可以带 Blob body,于是「动作=路径,数据=JSON」
// 在整个协议里没有例外(只有 SSE 的通道名放 query,因为 EventSource 不允许 body)
function beacon(url, payload) {
  const body = new Blob([JSON.stringify(payload || {})], { type: 'application/json' });
  navigator.sendBeacon(url, body);
}

const _streams = {};
function subscribe(ch, onData, onDead) {
  if (_streams[ch]) return _streams[ch];
  const es = new EventSource('/events?ch=' + encodeURIComponent(ch));
  es.onmessage = (ev) => {
    let j;
    try {
      j = JSON.parse(ev.data);
    } catch (e) {
      return;
    }
    onData(j);
  };
  // 连接断了先探一次 /ping:程序被杀/退出时 EventSource 会一直重试,
  // 光看 readyState 分不出「暂时断线」和「程序没了」
  es.onerror = async () => {
    if (!onDead) return;
    try {
      await fetch('/ping', {cache: 'no-store'});
    } catch (e) {
      onDead();
    }
  };
  addEventListener('pagehide', () => es.close());
  _streams[ch] = es;
  return es;
}
