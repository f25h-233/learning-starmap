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

// ── 行内标记：**加粗** / `代码`。纯 DOM 构造，不碰 innerHTML ──────────
function applyInlineMarkdown(el) {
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
const MATH_TARGETS = '.msg-body, .field, .summary, .draft-title, .draft-trigger, .node-title, .card-item-head a';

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
  let files = [];
  let busy = false;

  function renderThumbs() {
    if (!thumbs) return;
    thumbs.innerHTML = '';
    files.forEach((file, index) => {
      const wrap = document.createElement('div');
      wrap.className = 'thumb';
      const img = document.createElement('img');
      img.src = URL.createObjectURL(file);
      const remove = document.createElement('button');
      remove.type = 'button';
      remove.textContent = '×';
      remove.title = '移除';
      remove.addEventListener('click', () => {
        URL.revokeObjectURL(img.src);
        files.splice(index, 1);
        renderThumbs();
      });
      wrap.append(img, remove);
      thumbs.appendChild(wrap);
    });
  }

  fileInput?.addEventListener('change', () => {
    files = files.concat(Array.from(fileInput.files || []));
    fileInput.value = '';
    renderThumbs();
  });

  textarea.addEventListener('paste', (event) => {
    const items = Array.from(event.clipboardData?.items || []);
    const pasted = items
      .filter((item) => item.type.startsWith('image/'))
      .map((item) => item.getAsFile())
      .filter(Boolean);
    if (pasted.length) {
      files = files.concat(pasted);
      renderThumbs();
    }
  });

  const nearBottom = () => {
    const box = messagesEl;
    return box.scrollHeight - box.scrollTop - box.clientHeight < 120;
  };
  const scrollDown = (force) => {
    if (force || nearBottom()) messagesEl.scrollTop = messagesEl.scrollHeight;
  };

  function appendUser(text, localFiles) {
    const article = document.createElement('article');
    article.className = 'msg user';
    if (localFiles.length) {
      const box = document.createElement('div');
      box.className = 'msg-images';
      localFiles.forEach((file) => {
        const img = document.createElement('img');
        img.src = URL.createObjectURL(file);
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
      body: JSON.stringify({ text, image_paths: imagePaths, extract: false }),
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
        const drafts = data.drafts || [];
        if (drafts.length > baseline) {
          renderDrafts(drafts);
          setHint('');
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

    busy = true;
    sendBtn.disabled = true;
    let ui = null;
    const localFiles = files.slice();
    const baseline = window.STARMAP_DRAFT_COUNT || 0;

    try {
      const imagePaths = [];
      for (const file of localFiles) {
        setHint('上传图片…');
        const fd = new FormData();
        fd.append('file', file);
        const res = await fetch('/api/images', { method: 'POST', body: fd });
        if (!res.ok) throw new Error(await res.text());
        imagePaths.push((await res.json()).path);
      }

      appendUser(text, localFiles);
      files = [];
      renderThumbs();
      textarea.value = '';
      setHint('');

      ui = appendAssistantSkeleton();
      let finished = false;
      let errMessage = '';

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
        } else if (evt.type === 'done') {
          settle();
          finished = true;
          const seconds = Math.max(1, Math.round((evt.elapsed_ms || 0) / 1000));
          if (ui.reasoningBody.textContent.trim()) {
            ui.details.hidden = false;
            ui.details.open = false;
            ui.summary.textContent = '已思考（用时 ' + seconds + ' 秒）';
          } else {
            ui.details.remove();
          }
          delete ui.body.dataset.streaming;
          applyInlineMarkdown(ui.body);
          renderMath(ui.body);
          if (evt.model) {
            const meta = document.createElement('div');
            meta.className = 'msg-meta';
            meta.textContent = evt.model + ' · ' + seconds + 's';
            ui.article.appendChild(meta);
          }
          scrollDown(false);
        } else if (evt.type === 'error') {
          errMessage = evt.message || '出错了';
        }
      });

      if (errMessage) throw new Error(errMessage);
      if (!finished) throw new Error('连接提前断开');

      fetch('/api/sessions/' + sessionId + '/extract', { method: 'POST' }).catch(() => {});
      pollDrafts(sessionId, baseline);
    } catch (err) {
      setHint('出错了：' + err.message, true);
    } finally {
      if (ui && ui.ticker) clearInterval(ui.ticker);
      busy = false;
      sendBtn.disabled = false;
      textarea.focus();
    }
  });

  textarea.addEventListener('keydown', (event) => {
    if ((event.ctrlKey || event.metaKey) && event.key === 'Enter') {
      event.preventDefault();
      form.requestSubmit();
    }
  });
  textarea.focus();
  scrollDown(true);
}

// ── 待确认卡片 ──────────────────────────────────────────
function draftCard(card) {
  const wrap = document.createElement('div');
  wrap.className = 'draft-card';
  const title = document.createElement('div');
  title.className = 'draft-title';
  title.textContent = card.title;
  const essence = document.createElement('div');
  essence.className = 'draft-essence';
  essence.textContent = card.trigger_text || card.intuition || card.boundary || '';
  const actions = document.createElement('div');
  actions.className = 'draft-actions';
  const keep = document.createElement('button');
  keep.className = 'btn btn-small primary';
  keep.textContent = '记下';
  keep.addEventListener('click', () => confirmCard(card.id));
  const look = document.createElement('a');
  look.className = 'btn btn-small ghost';
  look.href = '/card/' + card.id;
  look.textContent = '全文';
  const drop = document.createElement('button');
  drop.className = 'draft-x';
  drop.title = '丢弃';
  drop.textContent = '×';
  drop.addEventListener('click', () => discardCard(card.id));
  actions.append(keep, look, drop);
  wrap.append(title, essence, actions);
  return wrap;
}

function renderDrafts(drafts) {
  const panel = document.getElementById('drafts-panel');
  if (!panel) return;
  const counter = document.getElementById('draft-count');
  if (counter) counter.textContent = String(drafts.length);
  panel.innerHTML = '';
  if (!drafts.length) {
    const p = document.createElement('p');
    p.className = 'muted small';
    p.textContent = '还没有待确认的卡。';
    panel.appendChild(p);
    return;
  }
  drafts.forEach((card) => panel.appendChild(draftCard(card)));
  renderMath(panel);
}

async function discardAllDrafts(subjectId) {
  if (!window.confirm('把所有待确认的卡都丢弃？')) return;
  try {
    await fetch('/api/cards/discard-drafts?subject_id=' + subjectId, { method: 'POST' });
    window.location.reload();
  } catch (err) {
    alert('操作失败：' + err.message);
  }
}

async function setTier(tier) {
  try {
    await postJSON('/api/config/card_tier', { tier });
  } catch (err) {
    alert('设置失败：' + err.message);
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

async function discardCard(cardId) {
  if (!window.confirm('丢弃这张卡？')) return;
  try {
    await postJSON('/api/cards/' + cardId + '/discard', {});
    window.location.reload();
  } catch (err) {
    alert('丢弃失败：' + err.message);
  }
}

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

document.addEventListener('DOMContentLoaded', () => {
  renderMath(document);
});
