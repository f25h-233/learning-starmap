// 学习星图 · 前端。没有构建步骤，一个文件。

function setHint(text, isError) {
  const el = document.getElementById('hint');
  if (!el) return;
  el.textContent = text || '';
  el.className = 'hint' + (isError ? ' error' : '');
}

async function postJSON(url, payload) {
  const res = await fetch(url, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload || {}),
  });
  if (!res.ok) throw new Error((await res.text()) || ('HTTP ' + res.status));
  return res.json();
}

// 聊天档位：真相源在服务端（app_config.chat_mode），页面初始值由模板注入。
let chatMode = (document.getElementById('mode-row') || {}).dataset?.mode || 'tutor';

async function setChatMode(mode) {
  try {
    await postJSON('/api/config/chat_mode', { mode });
    chatMode = mode;
    const row = document.getElementById('mode-row');
    if (row) {
      row.dataset.mode = mode;
      row.querySelectorAll('.mode-opt').forEach((btn) => {
        btn.classList.toggle('active', btn.dataset.mode === mode);
      });
    }
  } catch (err) {
    alert('切换失败：' + err.message);
  }
}

// ── 测验（M3）：出题 / 作答 / 判分 / 复议 ─────────────────────
// 测验不是聊天：它走自己的四条路由，**不写 message 表**。输入框永远可用，
// 「不会」的时候直接在上面问，比对着空题面发呆强。
let quizBusy = false;
const quizJudging = new Set();  // 正在判分的 itemId：防双击并发两次模型调用
const quizImages = new Map();   // itemId -> [path, ...]

function toggleQuizSizes() {
  const row = document.getElementById('quiz-sizes');
  if (row) row.hidden = !row.hidden;
}

function focusComposer() {
  const box = document.querySelector('#composer textarea');
  if (box) box.focus();
}

async function startQuiz(n) {
  if (quizBusy) return;
  quizBusy = true;
  const row = document.getElementById('quiz-sizes');
  if (row) row.hidden = true;
  setHint('出题中…');
  try {
    const subjectId = window.STARMAP_SUBJECT_ID || null;
    const data = await postJSON('/api/quiz/create', {
      subject_id: subjectId, n, session_id: window.STARMAP_SESSION_ID || null,
    });
    const url = new URL(window.location.href);
    url.searchParams.set('quiz', data.quiz_id);
    window.location.href = url.toString();
  } catch (err) {
    setHint('出题没成功：' + err.message, true);
    if (row) row.hidden = false;   // 失败后把 1/3/5 选择行放回去，别让他再点一次「测」
  } finally {
    quizBusy = false;
  }
}

async function quizAttach(quizId, itemId, input) {
  const file = input && input.files && input.files[0];
  if (!file) return;
  try {
    setHint('传图中…');
    const prepared = await prepareImage(file);
    const form = new FormData();
    form.append('file', prepared, prepared.name || 'answer.jpg');
    const res = await fetch('/api/images', { method: 'POST', body: form });
    if (!res.ok) throw new Error(await res.text());
    const data = await res.json();
    const list = quizImages.get(itemId) || [];
    list.push(data.path);
    quizImages.set(itemId, list);
    const host = document.querySelector('.quiz-thumb[data-item-id="' + itemId + '"]');
    // 不用 innerHTML 拼：本仓纪律是 createElement + textContent（app.js:167）。
    if (host) {
      host.textContent = '';
      list.forEach((p) => {
        const img = document.createElement('img');
        const name = String(p).split(/[\\/]/).pop();   // 复用 appendUser 的取 basename 写法
        img.src = '/media/' + name;
        img.alt = '作答图';
        host.appendChild(img);
      });
    }
    setHint('');
  } catch (err) {
    setHint('图没传上去：' + err.message, true);
  }
}

async function submitQuizAnswer(quizId, itemId) {
  if (quizJudging.has(itemId)) return;           // 防重入：判分要调真模型，等不及会双击
  const item = document.querySelector('.quiz-item[data-item-id="' + itemId + '"]');
  const box = item ? item.querySelector('.quiz-input') : null;
  const text = box ? box.value.trim() : '';
  const paths = quizImages.get(itemId) || [];
  if (!text && !paths.length) { setHint('先写两句，或者拍张照', true); return; }
  quizJudging.add(itemId);
  const btn = item ? item.querySelector('.quiz-actions button.primary') : null;
  if (btn) { btn.disabled = true; btn.dataset.idleText = btn.textContent; btn.textContent = '判分中…'; }
  try {
    setHint('判分中…');
    const res = await postJSON('/api/quiz/' + quizId + '/items/' + itemId + '/answer',
                               { text, image_paths: paths });
    renderQuizItem(quizId, itemId, res);
    setHint('');
  } catch (err) {
    setHint('判分失败：' + err.message, true);
  } finally {
    // unreadable 分支不会移除表单，按钮还在；正常判分分支表单已被删，复位无副作用。
    quizJudging.delete(itemId);
    if (btn) { btn.disabled = false; btn.textContent = btn.dataset.idleText || '交卷'; }
  }
}

function reloadQuiz(quizId) {
  const url = new URL(window.location.href);
  url.searchParams.set('quiz', quizId);
  window.location.href = url.toString();
}

async function disputeQuizItem(quizId, itemId) {
  try {
    await postJSON('/api/quiz/' + quizId + '/items/' + itemId + '/dispute', {});
    const item = document.querySelector('.quiz-item[data-item-id="' + itemId + '"]');
    if (item) item.dataset.status = 'disputed';
    // 服务端是真相源：重新取一次完整状态，避免前端自己拼判决
    reloadQuiz(quizId);
  } catch (err) {
    setHint('复议失败：' + err.message, true);
  }
}

async function undisputeQuizItem(quizId, itemId) {
  try {
    await postJSON('/api/quiz/' + quizId + '/items/' + itemId + '/undispute', {});
    reloadQuiz(quizId);
  } catch (err) {
    setHint('撤销失败：' + err.message, true);
  }
}

// **纯 DOM 构造，不用 innerHTML 拼内容**——`note` / `comment` 是模型输出，
// 拼进 innerHTML 就是一个注入面。本仓既有代码（`draftCard` / `appendUser`）
// 全部走 createElement + textContent，这里照办。
function renderQuizItem(quizId, itemId, judged) {
  const item = document.querySelector('.quiz-item[data-item-id="' + itemId + '"]');
  if (!item) return;

  // already（二次提交）或 unreadable（看不清）：**不动作答区**，只提示。
  // unreadable 时服务端 grade=NULL、status 留 answered，本意就是让他重交；
  // 删掉表单再给「复议」会既丢功能又撞 400（controller 取证）。
  if (judged.already || judged.unreadable) {
    const tip = document.createElement('div');
    tip.className = 'quiz-comment';
    tip.textContent = judged.already
      ? '这道题已经判过了。'
      : (judged.comment || '这张图上有几步看不清，可能是我看错了。换一张或补两句话再交一次。');
    item.appendChild(tip);
    if (judged.unreadable) {
      const box = item.querySelector('.quiz-input');
      if (box) box.focus();
      // 旧图就是看不清的那张：清掉，重交时别把它再送一遍（D-D 重交语义）
      quizImages.delete(itemId);
    }
    return;
  }

  const answer = item.querySelector('.quiz-answer');
  if (answer) answer.remove();
  const block = document.createElement('div');
  block.className = 'quiz-result';

  const points = document.createElement('div');
  points.className = 'quiz-points';
  (judged.points || []).forEach((p) => {
    const row = document.createElement('div');
    row.className = 'quiz-point ' + (p.hit ? 'hit' : 'miss');
    const mark = document.createElement('span');
    mark.className = 'mark';
    mark.textContent = p.hit ? '✓' : '·';
    row.append(mark, document.createTextNode(p.note || p.point || ''));
    points.appendChild(row);
  });
  block.appendChild(points);

  if (judged.comment) {
    const comment = document.createElement('div');
    comment.className = 'quiz-comment';
    comment.textContent = judged.comment;
    block.appendChild(comment);
  }

  const actions = document.createElement('div');
  actions.className = 'quiz-actions';
  const dispute = document.createElement('button');
  dispute.className = 'btn btn-small ghost';
  dispute.textContent = '复议';
  dispute.addEventListener('click', () => disputeQuizItem(quizId, itemId));
  const ask = document.createElement('button');
  ask.className = 'btn btn-small ghost';
  ask.textContent = '再问一句';
  ask.addEventListener('click', focusComposer);
  actions.append(dispute, ask);
  block.appendChild(actions);

  item.appendChild(block);
  item.dataset.status = 'judged';
  quizImages.delete(itemId);   // 判分已落库，缓存的旧图不再有意义
  renderMath(block);   // 必须在插入 DOM 之后：querySelectorAll 只查后代（老坑）
}

async function renameTheme(themeId) {
  const name = window.prompt('新的主题名');
  if (!name) return;
  try {
    await postJSON('/api/themes/' + themeId + '/rename', { name });
    window.location.reload();
  } catch (err) {
    alert('重命名失败：' + err.message);
  }
}

// ── 手机相册/拍照的图：长边最多 2048px 再上传 ────────────────
// 1600px/q85 对截图够，但整页教材的小字会糊；2048px/q90 是清晰度与体积的折中。
// 小图/截图（≤1.5MB 且长边 ≤2048）原样上传，不做二次编码。
const IMAGE_MAX_SIDE = 2048;
const IMAGE_KEEP_BYTES = 1.5 * 1024 * 1024;
const IMAGE_JPEG_QUALITY = 0.9;

function loadImageFile(file) {
  return new Promise((resolve, reject) => {
    const url = URL.createObjectURL(file);
    const img = new Image();
    img.onload = () => { URL.revokeObjectURL(url); resolve(img); };
    img.onerror = () => { URL.revokeObjectURL(url); reject(new Error('decode failed')); };
    img.src = url;
  });
}

async function prepareImage(file) {
  if (!file || !file.type || !file.type.startsWith('image/')) return file;
  try {
    const img = await loadImageFile(file);
    const naturalMax = Math.max(img.naturalWidth, img.naturalHeight);
    if (
      file.size <= IMAGE_KEEP_BYTES &&
      naturalMax <= IMAGE_MAX_SIDE &&
      /^image\/(png|jpe?g|webp)$/i.test(file.type)
    ) {
      return file;
    }
    const scale = Math.min(1, IMAGE_MAX_SIDE / naturalMax);
    const width = Math.max(1, Math.round(img.naturalWidth * scale));
    const height = Math.max(1, Math.round(img.naturalHeight * scale));
    const canvas = document.createElement('canvas');
    canvas.width = width;
    canvas.height = height;
    const ctx = canvas.getContext('2d');
    ctx.fillStyle = '#fff';
    ctx.fillRect(0, 0, width, height);
    ctx.drawImage(img, 0, 0, width, height);
    const blob = await new Promise((resolve) => canvas.toBlob(resolve, 'image/jpeg', IMAGE_JPEG_QUALITY));
    if (!blob) return file;
    const name = (file.name || 'image').replace(/\.[^.]+$/, '') + '.jpg';
    return new File([blob], name, { type: 'image/jpeg' });
  } catch (err) {
    return file;  // 浏览器解不了（少见格式）就交给后端原样处理
  }
}

// ── 围栏代码块：```lang ... ``` → 真正的 <pre> ────────────────────────
// 模型答编程题几乎必带围栏，而 msg-body 是 pre-wrap，不处理就原样吐出反引号。
// 必须在行内标记之前抽走：否则 ```python 会被 `代码` 规则从第二个反引号吃掉，
// 渲染成「``python」加一个行内 code；代码里的 ** 和 $ 也不该被当标记/公式。
const FENCE_RE = /```[ \t]*([A-Za-z0-9_+#.-]*)[ \t]*\r?\n([\s\S]*?)```/g;
const OPEN_FENCE_RE = /```[ \t]*([A-Za-z0-9_+#.-]*)[ \t]*\r?\n([\s\S]*)$/;

function makeCodeBlock(lang, code) {
  const wrap = document.createElement('div');
  wrap.className = 'code-block';
  if (lang) {
    const head = document.createElement('div');
    head.className = 'code-block-lang';
    head.textContent = lang;
    wrap.appendChild(head);
  }
  const pre = document.createElement('pre');
  const codeEl = document.createElement('code');
  codeEl.textContent = code.replace(/\r?\n$/, '');
  pre.appendChild(codeEl);
  wrap.appendChild(pre);
  return wrap;
}

function extractCodeBlocks(el) {
  const walker = document.createTreeWalker(el, NodeFilter.SHOW_TEXT, {
    acceptNode(node) {
      const parent = node.parentElement;
      if (!parent) return NodeFilter.FILTER_REJECT;
      if (parent.closest('pre, code, .katex')) return NodeFilter.FILTER_REJECT;
      return NodeFilter.FILTER_ACCEPT;
    },
  });
  const nodes = [];
  while (walker.nextNode()) nodes.push(walker.currentNode);

  nodes.forEach((node) => {
    const text = node.nodeValue || '';
    if (text.indexOf('```') === -1) return;
    FENCE_RE.lastIndex = 0;
    const frag = document.createDocumentFragment();
    let last = 0;
    let match;
    while ((match = FENCE_RE.exec(text)) !== null) {
      // 围栏两侧的换行在 pre-wrap 下会渲染成整行空白；块间距交给 .code-block 的 margin。
      // 前后都要剥：只剥一边时，块后仍会多出约 65px 的空档（实测）。
      const before = text.slice(last, match.index).replace(/^[\r\n]+|[\r\n]+$/g, '');
      if (before) frag.appendChild(document.createTextNode(before));
      frag.appendChild(makeCodeBlock(match[1], match[2]));
      last = match.index + match[0].length;
    }
    if (!last) {
      // 没有闭合围栏（流式中途、或模型漏了收尾）：剩下那半截别把反引号原样吐出来，
      // 当成一个还没写完的代码块渲染，下一帧收尾了会再走一遍完整解析。
      const open = OPEN_FENCE_RE.exec(text);
      if (!open) return;
      const frag = document.createDocumentFragment();
      const before = text.slice(0, open.index).replace(/^[\r\n]+|[\r\n]+$/g, '');
      if (before) frag.appendChild(document.createTextNode(before));
      frag.appendChild(makeCodeBlock(open[1], open[2]));
      node.parentNode.replaceChild(frag, node);
      return;
    }
    const after = text.slice(last).replace(/^[\r\n]+/, '');
    if (after) frag.appendChild(document.createTextNode(after));
    node.parentNode.replaceChild(frag, node);
  });
}

// ── 行内标记：**加粗** / `代码`。纯 DOM 构造，不碰 innerHTML ──────────
function applyInlineMarkdown(el) {
  extractCodeBlocks(el);
  const walker = document.createTreeWalker(el, NodeFilter.SHOW_TEXT, {
    acceptNode(node) {
      const parent = node.parentElement;
      if (!parent) return NodeFilter.FILTER_REJECT;
      if (parent.closest('pre, code, .katex, script, style')) return NodeFilter.FILTER_REJECT;
      return NodeFilter.FILTER_ACCEPT;
    },
  });
  const nodes = [];
  while (walker.nextNode()) nodes.push(walker.currentNode);
  nodes.forEach((node) => {
    const text = node.nodeValue || '';
    if (!/\*\*[^*]+\*\*|`[^`]+`/.test(text)) return;
    const frag = document.createDocumentFragment();
    const re = /(\*\*[^*]+\*\*|`[^`]+`)/g;
    let last = 0;
    let match;
    while ((match = re.exec(text)) !== null) {
      if (match.index > last) frag.appendChild(document.createTextNode(text.slice(last, match.index)));
      const token = match[0];
      const tag = token.startsWith('**') ? 'strong' : 'code';
      const node2 = document.createElement(tag);
      node2.textContent = token.startsWith('**') ? token.slice(2, -2) : token.slice(1, -1);
      frag.appendChild(node2);
      last = match.index + token.length;
    }
    if (last < text.length) frag.appendChild(document.createTextNode(text.slice(last)));
    node.parentNode.replaceChild(frag, node);
  });
}

// ── 公式渲染 ─────────────────────────────────────────────
// `.quiz-stem` / `.quiz-result`：测验面板的题干与判分是模型输出，同样可能带 LaTeX；
// 不在这里列出来，renderQuizItem 里那次 renderMath 调用就是空转（block 本身不匹配任何目标）。
const MATH_TARGETS = '.msg-body, .field, .summary, .draft-title, .draft-trigger, .node-title, .card-item-head a, .quiz-stem, .quiz-result';

function renderMath(root) {
  if (typeof renderMathInElement !== 'function') return;
  const base = root || document;
  const found = Array.from(base.querySelectorAll(MATH_TARGETS));
  // querySelectorAll 只找后代；流式时传进来的是元素本身，得把它也算上
  if (base.nodeType === 1 && base.matches(MATH_TARGETS)) found.unshift(base);
  found.forEach((el) => {
    try {
      applyInlineMarkdown(el);
      renderMathInElement(el, {
        delimiters: [
          { left: '$$', right: '$$', display: true },
          { left: '$', right: '$', display: false },
          { left: '\\(', right: '\\)', display: false },
          { left: '\\[', right: '\\]', display: true },
        ],
        throwOnError: false,
        ignoredTags: ['script', 'noscript', 'style', 'textarea', 'pre', 'code'],
      });
    } catch (err) { /* 渲染失败保留原文 */ }
  });
}

// ── 聊天 ────────────────────────────────────────────────
function bindComposer(sessionId) {
  const form = document.getElementById('composer');
  if (!form) return;
  const textarea = form.querySelector('textarea');
  const fileInput = document.getElementById('image-input');
  const thumbs = document.getElementById('composer-thumbs');
  const sendBtn = document.getElementById('send-btn');
  const messagesEl = document.getElementById('messages');
  // 选图之后立刻上传：每项是 { file, preview, state, path, error, xhr }
  // state: uploading | done | failed
  // 以前是点发送才上传，用户要对着不动的界面等缩略图变成消息——最难忍的那一段。
  let files = [];
  let busy = false;

  const hasPendingUpload = () => files.some((item) => item.state === 'uploading');
  const failedUploads = () => files.filter((item) => item.state === 'failed');

  function updateSendState() {
    // 传失败也置灰：submit 里会拦，但按钮看起来还能点会让人一直点。
    const blocked = busy || hasPendingUpload() || failedUploads().length > 0;
    sendBtn.disabled = blocked;
    sendBtn.classList.toggle('uploading', hasPendingUpload());
    if (failedUploads().length) {
      setHint('有图片没传上去，点缩略图上的 ↻ 重试，或 × 移除', true);
    }
  }

  function uploadOne(item) {
    item.state = 'uploading';
    item.error = '';
    renderThumbs();
    updateSendState();
    prepareImage(item.file)
      .then((prepared) => {
        const fd = new FormData();
        fd.append('file', prepared);
        const xhr = new XMLHttpRequest();
        item.xhr = xhr;
        xhr.open('POST', '/api/images');
        xhr.upload.onprogress = (event) => {
          if (!event.lengthComputable) return;
          item.progress = Math.max(0.05, event.loaded / event.total);
          paintProgress(item);
        };
        xhr.onload = () => {
          if (xhr.status >= 200 && xhr.status < 300) {
            try {
              item.path = JSON.parse(xhr.responseText).path;
              item.state = 'done';
              item.progress = 1;
            } catch (err) {
              item.state = 'failed';
              item.error = '返回内容看不懂';
            }
          } else {
            item.state = 'failed';
            item.error = 'HTTP ' + xhr.status;
          }
          item.xhr = null;
          renderThumbs();
          updateSendState();
        };
        xhr.onerror = () => {
          item.state = 'failed';
          item.error = '网络断了';
          item.xhr = null;
          renderThumbs();
          updateSendState();
        };
        xhr.send(fd);
      })
      .catch((err) => {
        item.state = 'failed';
        item.error = (err && err.message) || '处理失败';
        renderThumbs();
        updateSendState();
      });
  }

  // 只更新环形进度，不重建 DOM——重建会把正在上传的 XHR 状态画丢，也会闪。
  function paintProgress(item) {
    const ring = thumbs && thumbs.querySelector('[data-ring-for="' + item.uid + '"]');
    if (!ring) return;
    const pct = Math.round((item.progress || 0) * 100);
    ring.style.setProperty('--p', String(item.progress || 0));
    const label = ring.querySelector('.thumb-pct');
    if (label) label.textContent = pct + '%';
    ring.setAttribute('aria-label', '上传中 ' + pct + '%');
  }

  function addFiles(list) {
    const added = [];
    Array.from(list || []).forEach((file) => {
      if (!file) return;
      const item = {
        uid: 'f' + Date.now().toString(36) + Math.random().toString(36).slice(2, 7),
        file,
        preview: URL.createObjectURL(file),
        state: 'uploading',
        path: '',
        error: '',
        progress: 0,
        xhr: null,
      };
      files.push(item);
      added.push(item);
    });
    renderThumbs();
    updateSendState();
    added.forEach(uploadOne);
  }

  function removeAt(index) {
    const item = files[index];
    if (!item) return;
    if (item.xhr) item.xhr.abort();
    if (item.preview) URL.revokeObjectURL(item.preview);
    files.splice(index, 1);
    renderThumbs();
    updateSendState();
  }

  function renderThumbs() {
    if (!thumbs) return;
    thumbs.innerHTML = '';
    files.forEach((item, index) => {
      const wrap = document.createElement('div');
      wrap.className = 'thumb thumb-' + item.state;
      const img = document.createElement('img');
      img.src = item.preview;
      wrap.appendChild(img);

      if (item.state === 'uploading') {
        const ring = document.createElement('div');
        ring.className = 'thumb-ring';
        ring.dataset.ringFor = item.uid;
        ring.style.setProperty('--p', String(item.progress || 0));
        ring.setAttribute('role', 'progressbar');
        ring.setAttribute('aria-valuemin', '0');
        ring.setAttribute('aria-valuemax', '100');
        const label = document.createElement('span');
        label.className = 'thumb-pct';
        label.textContent = Math.round((item.progress || 0) * 100) + '%';
        ring.appendChild(label);
        wrap.appendChild(ring);
      } else if (item.state === 'failed') {
        const badge = document.createElement('button');
        badge.type = 'button';
        badge.className = 'thumb-retry';
        badge.title = item.error ? '重试（' + item.error + '）' : '重试';
        badge.textContent = '↻';
        badge.addEventListener('click', () => uploadOne(item));
        wrap.appendChild(badge);
      } else {
        const ok = document.createElement('span');
        ok.className = 'thumb-ok';
        ok.title = '已上传';
        ok.textContent = '✓';
        wrap.appendChild(ok);
      }

      const remove = document.createElement('button');
      remove.type = 'button';
      remove.textContent = '×';
      remove.title = '移除';
      remove.className = 'thumb-x';
      remove.addEventListener('click', () => removeAt(index));
      wrap.appendChild(remove);
      thumbs.appendChild(wrap);
    });
  }

  fileInput?.addEventListener('change', () => {
    addFiles(fileInput.files);
    fileInput.value = '';
  });

  textarea.addEventListener('paste', (event) => {
    const items = Array.from(event.clipboardData?.items || []);
    const pasted = items
      .filter((item) => item.type.startsWith('image/'))
      .map((item) => item.getAsFile())
      .filter(Boolean);
    if (pasted.length) {
      addFiles(pasted);
    }
  });

  const nearBottom = () => {
    const box = messagesEl;
    return box.scrollHeight - box.scrollTop - box.clientHeight < 120;
  };
  const scrollDown = (force) => {
    if (force || nearBottom()) messagesEl.scrollTop = messagesEl.scrollHeight;
  };

  function appendUser(text, localFiles, imagePaths) {
    const article = document.createElement('article');
    article.className = 'msg user';
    if (localFiles.length) {
      const box = document.createElement('div');
      box.className = 'msg-images';
      localFiles.forEach((item, index) => {
        const img = document.createElement('img');
        // item 是 { file, preview } 的草稿项；preview 是本地 objectURL
        img.src = item.preview || URL.createObjectURL(item.file);
        const serverPath = (imagePaths && imagePaths[index]) || '';
        const name = String(serverPath).split(/[\\/]/).pop();
        if (name) img.dataset.mediaSrc = '/media/' + name;
        box.appendChild(img);
      });
      article.appendChild(box);
    }
    if (text) {
      const body = document.createElement('div');
      body.className = 'msg-body';
      body.textContent = text;
      article.appendChild(body);
    }
    messagesEl.appendChild(article);
    scrollDown(true);
    return article;
  }

  function appendAssistantSkeleton() {
    const article = document.createElement('article');
    article.className = 'msg assistant';
    const details = document.createElement('details');
    details.className = 'reasoning';
    details.hidden = true;
    const summary = document.createElement('summary');
    summary.textContent = '思考中…';
    const reasoningBody = document.createElement('div');
    reasoningBody.className = 'reasoning-body';
    details.append(summary, reasoningBody);
    const body = document.createElement('div');
    body.className = 'msg-body';
    body.dataset.streaming = '1';
    const pending = document.createElement('div');
    pending.className = 'pending';
    const started = performance.now();
    pending.textContent = '思考中…';
    const ticker = setInterval(() => {
      const seconds = Math.round((performance.now() - started) / 1000);
      pending.textContent = '思考中… ' + seconds + 's';
    }, 1000);
    article.append(details, body, pending);
    messagesEl.appendChild(article);
    scrollDown(true);
    return { article, details, summary, reasoningBody, body, pending, ticker };
  }

  async function stream(sessionId2, text, imagePaths, ui) {
    const res = await fetch('/api/chat/' + sessionId2 + '/stream', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ text, image_paths: imagePaths, extract: false, mode: chatMode }),
    });
    if (!res.ok || !res.body) throw new Error((await res.text()) || ('HTTP ' + res.status));
    const reader = res.body.getReader();
    const decoder = new TextDecoder();
    let buffer = '';
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      let index;
      while ((index = buffer.indexOf('\n\n')) !== -1) {
        const raw = buffer.slice(0, index);
        buffer = buffer.slice(index + 2);
        const line = raw.split('\n').find((item) => item.startsWith('data: '));
        if (!line) continue;
        let event;
        try {
          event = JSON.parse(line.slice(6));
        } catch (err) {
          continue;
        }
        ui(event);
      }
    }
  }

  async function pollDrafts(sessionId2, baseline) {
    setHint('答案到了，正在抽卡…');
    for (let i = 0; i < 30; i += 1) {
      await new Promise((resolve) => setTimeout(resolve, 2000));
      try {
        const res = await fetch('/api/sessions/' + sessionId2 + '/cards');
        if (!res.ok) continue;
        const data = await res.json();
        // 新卡默认自动收下（M1.5-1）：落在 new（= 24h 内自动收下的 active 卡），
        // 不再落在 drafts。看 drafts 会让这个轮询永远等不到东西。
        const fresh = data.new || [];
        if (fresh.length > baseline) {
          window.location.reload();
          return;
        }
      } catch (err) { /* 继续等 */ }
    }
    setHint('抽卡还没回来，稍后刷新看看');
  }

  form.addEventListener('submit', async (event) => {
    event.preventDefault();
    if (busy) return;
    const text = (textarea.value || '').trim();
    if (!text && !files.length) return;
    // 还有图没传完 / 传失败：不发。以前是点发送才上传，用户要干等；
    // 现在图在选中的那一刻就已经在传了，发送只等最后一张。
    if (hasPendingUpload()) {
      setHint('图片还在传，传完再发', true);
      return;
    }
    if (failedUploads().length) {
      setHint('有图片没传上去，点缩略图上的 ↻ 重试，或 × 移除', true);
      return;
    }

    busy = true;
    sendBtn.disabled = true;
    let ui = null;
    const localFiles = files.slice();
    const imagePaths = localFiles.map((item) => item.path).filter(Boolean);
    const baseline = window.STARMAP_NEW_COUNT || 0;

    try {
      const userArticle = appendUser(text, localFiles, imagePaths);
      files = [];
      renderThumbs();
      textarea.value = '';
      setHint('');

      ui = appendAssistantSkeleton();
      let finished = false;
      let errMessage = '';
      // 闸门那一轮模型没回答：done.gate 为 true 时跳过抽卡（M2-5）。
      let lastGate = false;

      const settle = () => {
        if (ui.pending) {
          clearInterval(ui.ticker);
          ui.pending.remove();
          ui.pending = null;
        }
      };

      await stream(sessionId, text, imagePaths, (evt) => {
        if (evt.type === 'reasoning' && evt.delta) {
          settle();
          ui.details.hidden = false;
          ui.details.open = true;
          ui.reasoningBody.textContent += evt.delta;
          scrollDown(false);
        } else if (evt.type === 'content' && evt.delta) {
          settle();
          if (ui.body.dataset.streaming === '1') {
            ui.body.dataset.streaming = '0';
            ui.body.textContent = '';
          }
          ui.body.textContent += evt.delta;
          scrollDown(false);
        } else if (evt.type === 'user' && evt.message_id) {
          userArticle.dataset.messageId = evt.message_id;
        } else if (evt.type === 'gate') {
          // 闸门：服务端直出文案 + 两个按钮，这一轮没调模型。
          // **必须 settle()** —— 否则「思考中…」会一直转到 done 才消失。
          settle();
          if (ui.body.dataset.streaming === '1') {
            ui.body.dataset.streaming = '0';
            ui.body.textContent = '';
          }
          ui.body.textContent = '你问的是「' + (evt.node_title || '这个知识点') + '」这块。\n\n先别急着看 —— ' + (evt.hint || '');
          const actions = document.createElement('div');
          actions.className = 'gate-actions';
          actions.dataset.gateLog = String(evt.log_id || '');
          const attempt = document.createElement('button');
          attempt.className = 'btn btn-small primary';
          attempt.dataset.gateAct = 'attempt';
          attempt.textContent = '我想出来了';
          const open = document.createElement('button');
          open.className = 'btn btn-small ghost';
          open.dataset.gateAct = 'open';
          open.textContent = '直接看卡';
          actions.append(attempt, open);
          ui.article.appendChild(actions);
          scrollDown(false);
        } else if (evt.type === 'done') {
          settle();
          finished = true;
          lastGate = !!evt.gate;
          const seconds = Math.max(1, Math.round((evt.elapsed_ms || 0) / 1000));
          if (ui.reasoningBody.textContent.trim()) {
            ui.details.hidden = false;
            ui.details.open = false;
            ui.summary.textContent = '已思考（用时 ' + seconds + ' 秒）';
          } else {
            ui.details.remove();
          }
          delete ui.body.dataset.streaming;
          ui.article.dataset.messageId = evt.message_id;
          applyInlineMarkdown(ui.body);
          renderMath(ui.body);
          if (evt.model) {
            const meta = document.createElement('div');
            meta.className = 'msg-meta';
            meta.textContent = evt.model + ' · ' + seconds + 's';
            ui.article.appendChild(meta);
          }
          // 截断不能只打日志：用户看到的「话说到一半」必须当场有解释，
          // 否则和正常写完一模一样（服务端已把同样的话写进消息 meta，刷新也在）。
          if (evt.truncated) {
            const notice = document.createElement('div');
            notice.className = 'msg-truncated';
            notice.setAttribute('role', 'status');
            notice.textContent = '回答被输出上限截断了'
              + (evt.max_tokens ? '（' + evt.max_tokens + ' token）' : '')
              + '——后半段没写出来。把 [llm].chat 调大，或者把问题拆小一点再问。';
            ui.article.appendChild(notice);
            scrollDown(false);
          }
          scrollDown(false);
          // 每轮结束都问一次服务端「现在该不该露出出口条」。
          // 只靠首屏那次刷新的话，聊到失败阈值时条子根本不在页面上——
          // 用户还是得打字，这个功能在真实会话里等于不存在（T4 同型回归）。
          refreshTutorEscape(sessionId);
        } else if (evt.type === 'error') {
          errMessage = evt.message || '出错了';
        }
      });

      if (errMessage) throw new Error(errMessage);
      if (!finished) throw new Error('连接提前断开');

      // 闸门那一轮模型没回答，抽卡会从「提问 + 闸门文案」里抽出垃圾卡。
      if (!lastGate) {
        fetch('/api/sessions/' + sessionId + '/extract', { method: 'POST' }).catch(() => {});
        pollDrafts(sessionId, baseline);
      }
    } catch (err) {
      setHint('出错了：' + err.message, true);
    } finally {
      if (ui && ui.ticker) clearInterval(ui.ticker);
      busy = false;
      sendBtn.disabled = false;
      updateSendState();
      textarea.focus();
    }
  });

  // 闸门按钮：事件委托，历史消息与流式新增的消息共用一套逻辑。
  document.addEventListener('click', async (event) => {
    const btn = event.target.closest('[data-gate-act]');
    if (!btn) return;
    const box = btn.closest('[data-gate-log]');
    const logId = box && box.dataset.gateLog;
    if (!logId) return;
    const act = btn.dataset.gateAct;
    btn.disabled = true;
    try {
      if (act === 'attempt') {
        await postJSON('/api/gate/' + logId + '/attempt', {});
        setHint('好，继续问——我不打断了。');
        textarea.focus();
      } else if (act === 'open') {
        const data = await postJSON('/api/gate/' + logId + '/open', {});
        window.location.reload();   // 卡片正文已作为 assistant 消息落库，刷新即见
        return;
      }
    } catch (err) {
      setHint('出错了：' + err.message, true);
      btn.disabled = false;
      return;
    }
    // 成功后把按钮组收起来，避免重复点击
    box.innerHTML = '';
    box.remove();
  });

  textarea.addEventListener('keydown', (event) => {
    if ((event.ctrlKey || event.metaKey) && event.key === 'Enter') {
      event.preventDefault();
      form.requestSubmit();
    }
  });
  textarea.focus();
  scrollDown(true);
  setupMarker(sessionId);
}

// ── 强制出口一键直达（spec §6.7.6）────────────────────
// 显示与否、到没到阈值，全部听服务端（GET /api/chat/{id}/tutor）：
// 阈值规则只有一份，前端自己比大小就是下一次漂移的入口。
async function refreshTutorEscape(sessionId2) {
  const box = document.getElementById('tutor-escape');
  if (!box) return;
  let data;
  try {
    data = await (await fetch('/api/chat/' + sessionId2 + '/tutor')).json();
  } catch (err) { box.hidden = true; return; }
  // 暂停态也要露出这条条：用户得看得见「现在停着」，否则不知道自己卡在哪。
  if (!data.enabled || (!data.show_escape && !data.paused)) { box.hidden = true; return; }
  box.hidden = false;
  box.dataset.atThreshold = data.at_threshold ? '1' : '0';
  // 暂停态只留「继续」。留着「暂停」是骗人的（相位已是 PAUSED，点了只会 400）；
  // 跳过 / 换目标同样会被相位表拒——这一屏只有一个能点的按钮。
  const paused = !!data.paused;
  box.dataset.paused = paused ? '1' : '0';
  for (const btn of box.querySelectorAll('button[data-escape]')) {
    btn.hidden = paused ? btn.dataset.escape !== 'resume' : btn.dataset.escape === 'resume';
  }
  const head = document.getElementById('tutor-escape-head');
  head.textContent = paused
    ? '已暂停，进度存着。点「继续」就接着走'
    : (data.at_threshold
        ? '这一步已经试了几次了。换个出口？'
        : '卡住了可以换个出口');
}

async function tutorEscape(sessionId2, action) {
  const extra = {};
  if (action === 'skip') {
    extra.reason = window.prompt('跳过要留一句原因（可以留空）') || '';
  } else if (action === 'retarget') {
    const goal = window.prompt('换成什么目标？');
    if (!goal) return;
    extra.goal = goal;
  }
  const buttons = document.querySelectorAll('#tutor-escape button[data-escape]');
  buttons.forEach((btn) => { btn.disabled = true; });
  try {
    await postJSON('/api/chat/' + sessionId2 + '/tutor/' + action, extra);
    window.location.reload();
  } catch (err) {
    alert('操作失败：' + err.message);
    buttons.forEach((btn) => { btn.disabled = false; });
  }
}

// ── 配置非法值（GC28）──────────────────────────────────
// `main.py` 早就在 `/api/config/gate` 与 `/api/chat/{sid}/tutor` 里返回了
// `invalid_keys`，但前端没人读（M1.6 遗留的洞）。改错了配置页面上看不出任何
// 异常，调阈值就等于盲调。两个接口都查，合并成一条提示。
async function refreshConfigWarnings(sessionId) {
  const bad = [];
  try {
    const res = await fetch('/api/config/gate');
    if (res.ok) {
      const data = await res.json();
      bad.push(...(data.invalid_keys || []));
    }
  } catch (err) { /* 不影响聊天 */ }
  if (sessionId) {
    try {
      const res = await fetch('/api/chat/' + sessionId + '/tutor');
      if (res.ok) {
        const data = await res.json();
        bad.push(...(data.invalid_keys || []));
      }
    } catch (err) { /* 不影响聊天 */ }
  }
  if (bad.length) {
    setHint('配置有非法值，已回落默认：' + bad.join('、'), true);
  }
}

function bindTutorEscape(sessionId2) {
  const box = document.getElementById('tutor-escape');
  if (!box) return;
  for (const btn of box.querySelectorAll('button[data-escape]')) {
    btn.addEventListener('click', () => tutorEscape(sessionId2, btn.dataset.escape));
  }
  refreshTutorEscape(sessionId2);
  refreshConfigWarnings(sessionId2);
}

// ── 本场线索 ──────────────────────────────────────────
function draftCard(card) {
  const wrap = document.createElement('div');
  const isSelf = card.source_kind === 'self';
  // 金边 = 自己悟的 **且** 原话没被证伪（M1.6-11）。
  // `!= 0` 而不是 `=== 1`：null（历史卡 / 没给原话）不算可疑，照旧显示金边。
  // JS 的 `null != 0` 是 true、`0 != 0` 是 false —— 与 Jinja 侧 `!= 0` 同义。
  const gold = isSelf && card.source_quote_verified != 0;
  wrap.className = 'draft-card' + (gold ? ' is-self' : '');
  const title = document.createElement('div');
  title.className = 'draft-title';
  title.textContent = card.short_title || card.title;
  title.title = card.title;
  if (isSelf) {
    const badge = document.createElement('span');
    badge.className = gold ? 'chip self' : 'chip ghost';
    badge.style.marginLeft = '6px';
    badge.textContent = gold ? '我悟的' : '我悟的（原话待核）';
    title.appendChild(badge);
  }
  const essence = document.createElement('div');
  essence.className = 'draft-essence';
  essence.textContent = card.trigger_text || card.intuition || card.boundary || '';
  const actions = document.createElement('div');
  actions.className = 'draft-actions';
  const keep = document.createElement('button');
  keep.className = 'btn btn-small primary';
  keep.textContent = '收下';
  keep.addEventListener('click', () => confirmCard(card.id));
  const look = document.createElement('a');
  look.className = 'btn btn-small ghost';
  look.href = '/card/' + card.id;
  look.textContent = '全文';
  const drop = document.createElement('button');
  drop.className = 'draft-x';
  drop.title = '归档';
  drop.textContent = '×';
  drop.addEventListener('click', () => archiveCard(card.id));
  actions.append(keep, look, drop);
  wrap.append(title, essence, actions);
  return wrap;
}

function renderDrafts(drafts) {
  const panel = document.getElementById('drafts-panel');
  if (!panel) return;
  const counter = document.getElementById('draft-count');
  if (counter) counter.textContent = String(drafts.length);
  const foldSummary = document.getElementById('draft-fold-summary');
  if (foldSummary) {
    foldSummary.textContent = drafts.length
      ? `存疑 ${drafts.length} 张`
      : '本场暂无存疑卡';
  }
  const mobileCounter = document.getElementById('mobile-draft-count');
  if (mobileCounter) {
    mobileCounter.hidden = drafts.length === 0;
  }
  panel.innerHTML = '';
  if (!drafts.length) {
    const p = document.createElement('p');
    p.className = 'muted small';
    p.textContent = '没有存疑卡。';
    panel.appendChild(p);
    return;
  }
  drafts.forEach((card) => panel.appendChild(draftCard(card)));
  renderMath(panel);
}

async function undoAccept(cardId) {
  try {
    await postJSON('/api/cards/' + cardId + '/undo', {});
    window.location.reload();
  } catch (err) {
    alert('撤回失败：' + err.message);
  }
}

async function undoAllAccepts(sessionId) {
  if (!window.confirm('把本场 24 小时内自动收下的卡都撤回？')) return;
  try {
    await fetch('/api/cards/undo-accepted?session_id=' + sessionId, { method: 'POST' });
    window.location.reload();
  } catch (err) {
    alert('撤回失败：' + err.message);
  }
}

async function archiveCard(cardId) {
  if (!window.confirm('归档这张卡？归档后仍可搜索、可放回。')) return;
  try {
    await postJSON('/api/cards/' + cardId + '/archive', {});
    window.location.reload();
  } catch (err) {
    alert('归档失败：' + err.message);
  }
}

async function restoreCard(cardId) {
  try {
    await postJSON('/api/cards/' + cardId + '/restore', {});
    window.location.reload();
  } catch (err) {
    alert('放回失败：' + err.message);
  }
}

async function archiveDrafts(sessionId) {
  if (!window.confirm('把本场存疑卡都归档？归档后仍可搜索、可放回。')) return;
  try {
    await fetch('/api/cards/discard-drafts?session_id=' + sessionId, { method: 'POST' });
    window.location.reload();
  } catch (err) {
    alert('归档失败：' + err.message);
  }
}

async function setTier(tier) {
  try {
    await postJSON('/api/config/card_tier', { tier });
  } catch (err) {
    alert('设置失败：' + err.message);
  }
}

async function buildDigest(sessionId) {
  setHint('正在把本场收成几条线索…');
  try {
    const data = await postJSON('/api/sessions/' + sessionId + '/digest', {});
    const box = document.getElementById('session-digest');
    const items = data.items || [];
    if (box) {
      box.innerHTML = '';
      if (!items.length) {
        const note = document.createElement('p');
        note.className = 'muted small';
        note.textContent = '这场还没有已收下的卡，收不了尾。';
        box.appendChild(note);
      }
      items.slice(0, 4).forEach((item) => {
        const line = document.createElement('div');
        line.className = 'digest-line';
        const name = document.createElement('span');
        name.className = 'digest-name';
        name.textContent = item.name;
        const take = document.createElement('span');
        take.className = 'digest-takeaway';
        take.textContent = item.takeaway || '';
        line.append(name, take);
        box.appendChild(line);
      });
    }
    // 三态必须分开说：空场 / 兜底 / 真成功。以前一律「收好了」= 把失败说成成功。
    if (!items.length) {
      setHint('这场还没有已收下的卡，收不了尾', true);
    } else if (data.status === 'fallback') {
      setHint('收据没生成出来：模型没给出可用结果，已按知识点分组兜底'
        + (data.fallback_reason ? '（' + data.fallback_reason + '）' : ''), true);
    } else {
      setHint('收好了');
    }
  } catch (err) {
    setHint('收据失败：' + err.message, true);
  }
}

async function buildReceipt(sessionId2) {
  setHint('正在整理这一场的记录（预览，不会自动保存）…');
  try {
    await postJSON('/api/sessions/' + sessionId2 + '/receipt', {});
    location.href = '/session/' + sessionId2 + '/receipt';
  } catch (err) {
    setHint('记录生成失败：' + err.message, true);
  }
}

async function setCardMode(mode) {
  try {
    await postJSON('/api/config/card_mode', { mode });
    window.location.reload();
  } catch (err) {
    alert('切换失败：' + err.message);
  }
}

// ── 会话 / 卡片动作 ─────────────────────────────────────
async function newSession(subjectId, subjectSlug) {
  try {
    const data = await postJSON('/api/sessions', { subject_id: subjectId });
    window.location.href = '/chat?subject=' + encodeURIComponent(subjectSlug) + '&session_id=' + data.session_id;
  } catch (err) {
    alert('新建会话失败：' + err.message);
  }
}

async function confirmCard(cardId) {
  try {
    await postJSON('/api/cards/' + cardId + '/confirm', {});
    window.location.reload();
  } catch (err) {
    alert('确认失败：' + err.message);
  }
}

/* discardCard 已改名为 archiveCard（语义从「删除」变成「归档」）。 */

// ── 树 ─────────────────────────────────────────────────
async function buildTree(subjectId, materialIds, replace, pages) {
  setHint('正在生成知识树…可能要一分钟，别关页面');
  try {
    const data = await postJSON('/api/tree/build', {
      subject_id: subjectId,
      material_ids: materialIds || [],
      replace: !!replace,
      pages: pages || null,
    });
    setHint('生成完成：' + data.nodes + ' 个节点（' + data.mode + '）');
    setTimeout(() => { window.location.href = '/tree'; }, 600);
  } catch (err) {
    setHint('生成失败：' + err.message, true);
  }
}

// ── 材料上传 ───────────────────────────────────────────
async function uploadMaterial(event, subjectId) {
  event.preventDefault();
  const form = event.target;
  const fileInput = form.querySelector('input[type=file]');
  if (!fileInput || !fileInput.files.length) {
    setHint('先选一个文件', true);
    return;
  }
  const body = new FormData();
  body.append('file', fileInput.files[0]);
  body.append('subject_id', subjectId);
  body.append('kind', form.querySelector('select[name=kind]').value);
  body.append('title', form.querySelector('input[name=title]').value || '');
  setHint('上传并解析中…');
  try {
    const res = await fetch('/api/materials', { method: 'POST', body });
    if (!res.ok) throw new Error(await res.text());
    const data = await res.json();
    setHint('已入库：' + data.material.title + '（' + data.material.status + '）');
    setTimeout(() => window.location.reload(), 700);
  } catch (err) {
    setHint('上传失败：' + err.message, true);
  }
}

// ── 手动加子节点：树被压平后想补细的出口 ─────────────────
async function addChildNode(event, parentId, subjectId) {
  event.preventDefault();
  const input = event.target.querySelector('input[name=title]');
  const hint = document.getElementById('child-hint');
  const title = (input && input.value ? input.value : '').trim();
  if (!title) return;
  try {
    await postJSON('/api/nodes', { subject_id: subjectId, parent_id: parentId, title });
    window.location.reload();
  } catch (err) {
    if (hint) hint.textContent = '没加上：' + err.message;
  }
}

// ── 嵌入索引：点了之后轮询进度，别做成没反馈的长任务 ─────
async function reindexEmbed(subjectId) {
  const hint = document.getElementById('embed-hint');
  try {
    const started = await postJSON('/api/embed/reindex?subject_id=' + subjectId, {});
    if (hint) {
      hint.textContent = started.started === false
        ? '已有索引任务在进行，直接看进度'
        : '已开始建索引，进度自动刷新…';
    }
    let misses = 0;
    let ticks = 0;
    const timer = setInterval(async () => {
      ticks += 1;
      if (ticks > 400) {  // 最多盯 10 分钟，别无限轮询
        clearInterval(timer);
        if (hint) hint.textContent = '进度盯太久了，刷新页面看结果';
        return;
      }
      try {
        const data = await (await fetch('/api/embed/reindex')).json();
        misses = 0;
        if (hint) {
          hint.textContent = '建索引：' + data.status +
            (data.total ? ' ' + (data.done || 0) + '/' + data.total : '');
        }
        if (data.status === 'done' || data.status === 'error') {
          clearInterval(timer);
          if (data.status === 'done') setTimeout(() => window.location.reload(), 800);
        }
      } catch (err) {
        misses += 1;
        if (misses >= 5) {
          clearInterval(timer);
          if (hint) hint.textContent = '进度查询连续失败，稍后刷新页面';
        }
      }
    }, 1500);
  } catch (err) {
    alert('启动失败：' + err.message);
  }
}

document.addEventListener('DOMContentLoaded', () => {
  renderMath(document);
});

// ── 手机端会话抽屉 ─────────────────────────────────────
// 桌面端侧栏常驻；手机上它变成左滑抽屉，主画布只留当前会话。
function setupSessionDrawer() {
  const layout = document.querySelector('.chat-layout');
  if (!layout) return;
  const openLeft = document.getElementById('session-drawer-btn');
  const closeLeft = document.getElementById('session-drawer-close');
  const openRight = document.getElementById('draft-drawer-btn');
  const closeRight = document.getElementById('draft-drawer-close');
  const backdrop = document.getElementById('session-drawer-backdrop');
  const closeAll = () => {
    layout.classList.remove('drawer-open', 'drawer-open-right');
    document.body.classList.remove('drawer-lock');
  };
  const open = (which) => {
    layout.classList.toggle('drawer-open', which === 'left');
    layout.classList.toggle('drawer-open-right', which === 'right');
    document.body.classList.add('drawer-lock');
  };
  if (openLeft) {
    openLeft.addEventListener('click', () => {
      if (layout.classList.contains('drawer-open')) closeAll();
      else open('left');
    });
  }
  if (openRight) {
    openRight.addEventListener('click', () => {
      if (layout.classList.contains('drawer-open-right')) closeAll();
      else open('right');
    });
  }
  if (closeLeft) closeLeft.addEventListener('click', closeAll);
  if (closeRight) closeRight.addEventListener('click', closeAll);
  if (backdrop) backdrop.addEventListener('click', closeAll);
  document.addEventListener('keydown', (event) => {
    if (event.key === 'Escape') closeAll();
  });
}

// ── 从搜索结果跳回来的那一轮：滚到它、闪一下 ─────────────
function focusMessageFromQuery() {
  const id = window.STARMAP_FOCUS_MSG;
  if (!id) return;
  const el = document.querySelector('.msg[data-message-id="' + id + '"]');
  if (!el) return;
  el.scrollIntoView({ block: 'center' });
  el.classList.add('flash');
  setTimeout(() => el.classList.remove('flash'), 4000);
}

document.addEventListener('DOMContentLoaded', focusMessageFromQuery);

// ── 荧光笔：手动划重点的兜底通道 ─────────────────────────
// 不是靠坐标猜文字：笔划驱动浏览器原生选区，文字由 caretRangeFromPoint 给出，
// 高亮只是把选区的 rect 画出来。KaTeX 用它的 TeX annotation 还原，避免把渲染结果读成乱码。
function setupMarker(sessionId) {
  const btn = document.getElementById('marker-btn');
  const bar = document.getElementById('marker-bar');
  const messages = document.getElementById('messages');
  const noteInput = document.getElementById('marker-note');
  const widthLabel = document.getElementById('marker-width');
  if (!btn || !bar || !messages) return;

  let active = false;
  let erasing = false;
  let width = 16;
  let strokes = [];
  let draft = null;
  let layer = null;
  let preview = null;

  const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));

  function ensureLayer() {
    if (!layer) {
      layer = document.createElement('div');
      layer.className = 'marker-layer';
      layer.addEventListener('click', onLayerClick);
      messages.appendChild(layer);
    }
    return layer;
  }

  function ensurePreview() {
    ensureLayer();
    if (!preview) {
      preview = document.createElement('div');
      preview.className = 'marker-preview';
      layer.appendChild(preview);
    }
    return preview;
  }

  function rectsOf(range) {
    const base = messages.getBoundingClientRect();
    const offset = messages.scrollTop;
    return Array.from(range.getClientRects())
      .filter((r) => r.width > 1 && r.height > 1)
      .map((r) => ({ l: r.left - base.left, t: r.top - base.top + offset, w: r.width, h: r.height }));
  }

  function paint(host, rects, strokeIndex) {
    host.innerHTML = '';
    rects.forEach((r) => {
      const div = document.createElement('div');
      div.className = 'hl';
      div.style.left = r.l + 'px';
      div.style.top = r.t + 'px';
      div.style.width = r.w + 'px';
      div.style.height = r.h + 'px';
      if (strokeIndex !== undefined) div.dataset.stroke = String(strokeIndex);
      host.appendChild(div);
    });
  }

  function paintPreview(rects) {
    paint(ensurePreview(), rects);
  }

  function clearPreview() {
    if (preview) preview.innerHTML = '';
  }

  function repaintStrokes() {
    const host = ensureLayer();
    host.querySelectorAll('.marker-stroke').forEach((el) => el.remove());
    strokes.forEach((stroke, index) => {
      const wrap = document.createElement('div');
      wrap.className = 'marker-stroke';
      paint(wrap, stroke.rects, index);
      host.insertBefore(wrap, preview || null);
    });
  }

  function caretRange(x, y) {
    return document.caretRangeFromPoint ? document.caretRangeFromPoint(x, y) : null;
  }

  // 细笔按指针位置选字；粗笔吸附到整行（取同一行块的最左/最右）
  function pointFor(event) {
    if (width < 28) return { x: event.clientX, y: event.clientY };
    const el = document.elementFromPoint(event.clientX, event.clientY);
    const body = el && el.closest ? el.closest('.msg-body') : null;
    if (!body) return { x: event.clientX, y: event.clientY };
    const box = body.getBoundingClientRect();
    const x = event.clientX < box.left + box.width / 2 ? box.left + 1 : box.right - 1;
    return { x, y: event.clientY };
  }

  function extractSelection(range) {
    const holder = document.createElement('div');
    holder.appendChild(range.cloneContents());
    holder.querySelectorAll('.katex').forEach((el) => {
      const tex = el.querySelector('annotation[encoding="application/x-tex"]');
      if (tex && tex.textContent) {
        el.replaceWith(document.createTextNode(' $' + tex.textContent.trim() + '$ '));
      }
    });
    const images = Array.from(holder.querySelectorAll('img'))
      .map((img) => img.getAttribute('data-media-src') || img.getAttribute('src'))
      .filter(Boolean);
    const text = (holder.textContent || '')
      .replace(/[ \t]+\n/g, '\n')
      .replace(/\n{3,}/g, '\n\n')
      .trim();
    return { text, images };
  }

  function messageIdOf(node) {
    const el = node && node.nodeType === 1 ? node : node && node.parentElement;
    const msg = el && el.closest ? el.closest('.msg') : null;
    return msg ? Number(msg.dataset.messageId) || null : null;
  }

  // 工具条只在笔激活时出现；退出/取消即收起。
  // 注意：.marker-bar 自己写了 display:flex，会覆盖 HTML hidden 的 display:none，
  // 所以 app.css 里必须有 .marker-bar[hidden] { display: none; }。
  function updateStatus() {
    const chars = strokes.reduce((sum, s) => sum + s.text.length, 0);
    const has = strokes.length > 0;
    btn.classList.toggle('active', active);
    btn.title = active ? '退出划重点（Esc）' : '划重点：点一下，光标变笔；按住拖过高亮；滚轮调笔宽';
    bar.hidden = !active;
    const status = document.getElementById('marker-status');
    if (status) status.textContent = has ? '已划 ' + strokes.length + ' 段 / ' + chars + ' 字' : '';
  }

  function onDown(event) {
    if (!active || erasing || event.button !== 0) return;
    const msg = event.target.closest && event.target.closest('.msg');
    if (!msg) return;
    if (!msg.querySelector('.msg-body') && !msg.querySelector('.msg-images')) return;
    const point = pointFor(event);
    const range = caretRange(point.x, point.y);
    if (!range) return;
    event.preventDefault();
    draft = { anchorNode: range.startContainer, anchorOffset: range.startOffset, range: null, rects: [] };
    ensurePreview();
  }

  function onMove(event) {
    if (!draft) return;
    const point = pointFor(event);
    const range = caretRange(point.x, point.y);
    if (!range) return;
    const selection = window.getSelection();
    selection.setBaseAndExtent(draft.anchorNode, draft.anchorOffset, range.startContainer, range.startOffset);
    if (!selection.rangeCount) return;
    const live = selection.getRangeAt(0);
    if (live.collapsed) return;
    draft.range = live.cloneRange();
    draft.rects = rectsOf(live);
    paintPreview(draft.rects);
  }

  const normText = (text) => (text || '').replace(/\s+/g, '').trim();
  const areaOf = (rects) => rects.reduce((sum, r) => sum + r.w * r.h, 0);

  function overlapArea(a, b) {
    let total = 0;
    a.forEach((ra) => b.forEach((rb) => {
      const l = Math.max(ra.l, rb.l);
      const t = Math.max(ra.t, rb.t);
      const r = Math.min(ra.l + ra.w, rb.l + rb.w);
      const btm = Math.min(ra.t + ra.h, rb.t + rb.h);
      if (r > l && btm > t) total += (r - l) * (btm - t);
    }));
    return total;
  }

  // 同一段反复画只算一次：文字包含关系算重复，几何高度重叠也算重复；
  // 新的一笔如果覆盖得更全，就把旧的替换掉，而不是叠加。
  function addStroke(stroke) {
    const key = normText(stroke.text);
    for (let i = 0; i < strokes.length; i += 1) {
      const other = strokes[i];
      const otherKey = normText(other.text);
      if (key && otherKey && otherKey === key) return false;
      if (key && otherKey && otherKey.includes(key)) return false;
      if (key && otherKey && key.includes(otherKey)) {
        strokes[i] = stroke;
        repaintStrokes();
        return true;
      }
      const oldArea = areaOf(other.rects);
      const newArea = areaOf(stroke.rects);
      const inter = overlapArea(other.rects, stroke.rects);
      if (inter > 0 && inter / Math.min(oldArea, newArea) > 0.75) {
        if (newArea > oldArea) {
          strokes[i] = stroke;
          repaintStrokes();
        }
        return true;
      }
    }
    strokes.push(stroke);
    repaintStrokes();
    return true;
  }

  function onUp() {
    if (!draft) return;
    if (draft.range && draft.rects.length) {
      const selected = extractSelection(draft.range);
      if (selected.text || selected.images.length) {
        addStroke({
          text: selected.text,
          images: selected.images,
          messageId: messageIdOf(draft.range.commonAncestorContainer),
          rects: draft.rects,
        });
      }
    }
    draft = null;
    clearPreview();
    const selection = window.getSelection();
    if (selection) selection.removeAllRanges();
    updateStatus();
    setHint('');   // 划到东西了，入口提示可以收了
  }

  function onWheel(event) {
    if (!active) return;
    event.preventDefault();
    width = clamp(width + (event.deltaY > 0 ? 6 : -6), 8, 64);
    const mode = width < 28 ? '细·按字选' : '粗·整行';
    btn.title = '笔宽：' + mode + '（滚轮调）';
    if (widthLabel) widthLabel.textContent = mode;
  }

  function onLayerClick(event) {
    if (!erasing) return;
    const target = event.target.closest('.hl');
    if (!target) return;
    const index = Number(target.dataset.stroke);
    if (!Number.isNaN(index)) {
      strokes.splice(index, 1);
      repaintStrokes();
      updateStatus();
    }
  }

  function enter() {
    active = true;
    erasing = false;
    bar.hidden = false;
    messages.classList.add('marker-mode');
    ensureLayer();
    document.getElementById('marker-eraser').classList.remove('active');
    updateStatus();
    setHint(window.matchMedia('(max-width: 760px)').matches
      ? '按住拖过要记的内容 · 再点笔图标退出'
      : '按住拖过要记的内容 · 滚轮调笔宽');
  }

  function exit() {
    active = false;
    erasing = false;
    bar.hidden = true;
    messages.classList.remove('marker-mode');
    if (layer) {
      layer.remove();
      layer = null;
      preview = null;
    }
    strokes = [];
    draft = null;
    const selection = window.getSelection();
    if (selection) selection.removeAllRanges();
    updateStatus();
    if (noteInput) noteInput.value = '';
    setHint('');
  }

  async function confirm() {
    const texts = strokes.map((s) => s.text).filter(Boolean);
    const images = [...new Set(strokes.flatMap((s) => s.images || []))];
    if (!texts.length && !images.length) {
      setHint('还没划到内容', true);
      return;
    }
    const messageId = strokes.map((s) => s.messageId).find(Boolean) || null;
    setHint('正在根据你划的部分抽卡…');
    try {
      const result = await postJSON('/api/capture', {
        session_id: sessionId,
        text: texts.join('\n\n---\n\n'),
        note: noteInput.value.trim(),
        message_id: messageId,
        images,
      });
      const cards = result.cards || [];
      // 划重点抽出的卡同样自动收下（落进 new 而非 drafts）：
      // 再按 data.drafts 重渲染只会把面板清空，改成刷新页面让「刚收下」区出现。
      if (cards.length) {
        window.location.reload();
        return;
      }
      setHint('这段没抽出卡（可能和已有重复）');
      exit();
    } catch (err) {
      setHint('提交失败：' + err.message, true);
    }
  }

  btn.addEventListener('click', () => (active ? exit() : enter()));
  document.getElementById('marker-cancel').addEventListener('click', exit);
  document.getElementById('marker-confirm').addEventListener('click', confirm);
  document.getElementById('marker-undo').addEventListener('click', () => {
    strokes.pop();
    repaintStrokes();
    updateStatus();
  });
  document.getElementById('marker-eraser').addEventListener('click', (event) => {
    erasing = !erasing;
    event.currentTarget.classList.toggle('active', erasing);
    if (layer) layer.classList.toggle('erasing', erasing);
  });
  messages.addEventListener('mousedown', onDown);
  window.addEventListener('mousemove', onMove);
  window.addEventListener('mouseup', onUp);
  messages.addEventListener('wheel', onWheel, { passive: false });
  document.addEventListener('keydown', (event) => {
    if (event.key === 'Escape' && active) exit();
  });
}

// ── 添加到桌面（PWA） ───────────────────────────────────
// Android/Chrome：浏览器抛出 beforeinstallprompt，按钮点一下弹原生安装框。
// iOS Safari / 华为浏览器：没有这个事件，按钮改成「菜单里找添加到主屏幕」的图文提示。
// 已经以应用形态打开（standalone）就不显示按钮。STARMAP_INSTALL_READY 供冒烟脚本判断走哪条路。
let deferredInstallPrompt = null;
window.STARMAP_INSTALL_READY = false;

function isStandaloneMode() {
  return window.matchMedia('(display-mode: standalone)').matches ||
    window.navigator.standalone === true;
}

function isMobileClient() {
  const ua = navigator.userAgent || '';
  if (/android|iphone|ipad|ipod|mobile/i.test(ua)) return true;
  // iPadOS 13+ 装成 Mac：用触点数区分
  return navigator.maxTouchPoints > 1 && /mac/i.test(ua);
}

function setInstallButtons(show) {
  document.querySelectorAll('.install-btn').forEach((btn) => {
    btn.hidden = !show;
  });
}

function showInstallGuide() {
  const ios = /iphone|ipad|ipod/i.test(navigator.userAgent) ||
    (navigator.maxTouchPoints > 1 && /mac/i.test(navigator.userAgent));
  let text;
  if (ios) {
    text = '点 Safari 底部的「分享」按钮，往下翻，选「添加到主屏幕」。';
  } else if (window.isSecureContext === false) {
    text = '这个地址不是 HTTPS，浏览器多半不给装。换成 Tailscale 的 https 地址打开，再点这里。';
  } else {
    text = '打开浏览器菜单，找「添加到主屏幕」或「安装应用」。';
  }
  const overlay = document.createElement('div');
  overlay.className = 'install-guide';
  overlay.innerHTML =
    '<div class="install-guide-card" role="dialog" aria-modal="true" aria-label="添加到桌面">' +
    '<h3>把这个页面带到桌面</h3>' +
    '<p>' + text + '装好后从桌面图标打开，就是全屏的应用样子。</p>' +
    '<button type="button" class="btn btn-small primary" data-close>知道了</button>' +
    '</div>';
  const close = () => overlay.remove();
  overlay.addEventListener('click', (event) => {
    if (event.target === overlay || event.target.hasAttribute('data-close')) close();
  });
  document.body.appendChild(overlay);
}

async function triggerInstall() {
  if (deferredInstallPrompt) {
    deferredInstallPrompt.prompt();
    const choice = await deferredInstallPrompt.userChoice.catch(() => null);
    deferredInstallPrompt = null;
    window.STARMAP_INSTALL_READY = false;
    if (choice && choice.outcome === 'accepted') setInstallButtons(false);
    return;
  }
  showInstallGuide();
}

window.addEventListener('beforeinstallprompt', (event) => {
  event.preventDefault();
  deferredInstallPrompt = event;
  window.STARMAP_INSTALL_READY = true;
  setInstallButtons(true);
});

window.addEventListener('appinstalled', () => {
  deferredInstallPrompt = null;
  window.STARMAP_INSTALL_READY = false;
  setInstallButtons(false);
});

if ('serviceWorker' in navigator) {
  window.addEventListener('load', () => {
    navigator.serviceWorker.register('/sw.js', { scope: '/' }).catch(() => {
      // 拿不到 SW（比如用局域网 http 打开）就安静退化：按钮还能点，会给出图文提示。
    });
  });
}

document.addEventListener('DOMContentLoaded', () => {
  if (isStandaloneMode()) return;
  if (isMobileClient()) setInstallButtons(true);
  document.querySelectorAll('.install-btn').forEach((btn) => {
    btn.addEventListener('click', triggerInstall);
  });
});
