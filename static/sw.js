// 学习星图 · Service Worker
//
// 它存在只为两件事：
// 1. 满足「添加到桌面」的可安装条件（Chrome / Android 要求页面注册带 fetch 处理器的 SW）；
// 2. 断网时导航请求给一页「连不上」，而不是浏览器的错误页。
//
// 刻意不缓存任何页面与静态资源：本项目用 ?v=<mtime> 做版本号，
// 缓存层会和它打架；离线只保证「开得到一个壳」，不保证能用。

const OFFLINE_HTML = `<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>学习星图 · 离线</title>
<style>
  body{margin:0;min-height:100vh;display:grid;place-items:center;
       font-family:system-ui,-apple-system,"Segoe UI","PingFang SC","Microsoft YaHei",sans-serif;
       background:#f4f6f7;color:#1a1f24;}
  main{text-align:center;padding:24px}
  h1{font-size:18px;margin:0 0 10px}
  p{color:#6b7683;font-size:14px;margin:0;line-height:1.7}
</style></head>
<body><main><h1>连不上学习星图</h1>
<p>电脑上的服务似乎没在跑。<br>回去看一眼那个黑窗口，再重开这个页面。</p>
</main></body></html>`;

self.addEventListener('install', () => {
  self.skipWaiting();
});

self.addEventListener('activate', (event) => {
  event.waitUntil(self.clients.claim());
});

self.addEventListener('fetch', (event) => {
  // 资源与 API 请求全部直连，不插手；只有页面导航失败时给离线壳。
  if (event.request.mode !== 'navigate') return;
  event.respondWith(
    fetch(event.request).catch(
      () => new Response(OFFLINE_HTML, {
        status: 200,
        headers: { 'Content-Type': 'text/html; charset=utf-8' },
      }),
    ),
  );
});
