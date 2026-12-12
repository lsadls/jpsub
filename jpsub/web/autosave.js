// 自动保存(编辑页/打码页共用):每 60 秒把脏改动存一次,关页前再冲一次。
// saveFn(auto, opts) 是 async;opts.keepalive 由本模块在关页时给出。
// 旧实现先清 dirty 再 try/catch,失败也不重试(页面显示已保存、关页就丢);
// 这里改成「成功才清」,失败保留下次重试。关页那次还要 keepalive,
// 否则请求随导航开始被浏览器取消 —— 与「成功才清」是同一件事的两半。
function mkAutosave(saveFn, ms = 60000) {
  let dirty = false, busy = false;
  window.markDirty = () => { dirty = true; };
  const flush = async (keepalive) => {
    if (!dirty || busy) return;
    busy = true;
    dirty = false;
    try {
      const ok = await saveFn(true, {keepalive: !!keepalive});
      if (ok === false) dirty = true;
    } catch (e) { dirty = true; }
    busy = false;
  };
  setInterval(flush, ms);
  addEventListener('pagehide', () => { flush(true); });
}
