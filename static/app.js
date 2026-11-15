// 学习星图 · 前端只有这点东西：提交、确认、生成。没有构建步骤。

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
  if (!res.ok) {
    const text = await res.text();
    throw new Error(text || ('HTTP ' + res.status));
  }
  return res.json();
}

function bindComposer(sessionId) {
  const form = document.getElementById('composer');
  if (!form) return;
  const textarea = form.querySelector('textarea');
  const fileInput = document.getElementById('image-input');
  const names = document.getElementById('attach-names');
  let files = [];

  const showFiles = () => {
    if (names) names.textContent = files.map((f) => f.name || '剪贴板图片').join('、');
  };
  fileInput?.addEventListener('change', () => {
    files = files.concat(Array.from(fileInput.files || []));
    fileInput.value = '';
    showFiles();
  });
  // 直接粘图：图片和文字对模型是等价的输入，不必先存成文件再描述
  textarea.addEventListener('paste', (event) => {
    const items = Array.from(event.clipboardData?.items || []);
    const pasted = items.filter((i) => i.type.startsWith('image/')).map((i) => i.getAsFile()).filter(Boolean);
    if (pasted.length) {
      files = files.concat(pasted);
      showFiles();
    }
  });

  form.addEventListener('submit', async (event) => {
    event.preventDefault();
    const text = (textarea.value || '').trim();
    if (!text && !files.length) return;
    textarea.disabled = true;
    try {
      const imagePaths = [];
      for (const file of files) {
        setHint('上传图片…');
        const fd = new FormData();
        fd.append('file', file);
        const res = await fetch('/api/images', { method: 'POST', body: fd });
        if (!res.ok) throw new Error(await res.text());
        imagePaths.push((await res.json()).path);
      }
      setHint('正在回答，随后会自动判断这轮值不值得记卡（可能要几十秒）…');
      await postJSON('/api/chat/' + sessionId + '/turn', { text: text, extract: true, image_paths: imagePaths });
      window.location.reload();
    } catch (err) {
      setHint('出错了：' + err.message, true);
      textarea.disabled = false;
    }
  });
  textarea.addEventListener('keydown', (event) => {
    if ((event.ctrlKey || event.metaKey) && event.key === 'Enter') {
      event.preventDefault();
      form.requestSubmit();
    }
  });
  textarea.focus();
}

async function newSession(subjectId, subjectSlug) {
  try {
    const data = await postJSON('/api/sessions', { subject_id: subjectId });
    const query = 'subject=' + encodeURIComponent(subjectSlug) + '&session_id=' + data.session_id;
    window.location.href = '/chat?' + query;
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
    const res = await fetch('/api/materials', { method: 'POST', body: body });
    if (!res.ok) throw new Error(await res.text());
    const data = await res.json();
    setHint('已入库：' + data.material.title + '（' + data.material.status + '）');
    setTimeout(() => window.location.reload(), 700);
  } catch (err) {
    setHint('上传失败：' + err.message, true);
  }
}
