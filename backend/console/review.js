const $ = id => document.getElementById(id);
const base = '/api/admin/kb';
const labels = {
  pending_screen: '待初筛', pending_review: '待审核', approved: '已批准', rejected: '已驳回',
  received: '已接收', parsing: '解析中', parsed: '已解析', screening: '初筛中', published: '已发布', failed: '处理失败',
};
const state = { token: '', doc: null, chunk: null, pdf: null, docs: 1, chunks: 1 };
function message(text, error = false) {
  $('message').textContent = text;
  $('message').classList.toggle('error', error);
}
function clearPdf() {
  $('pdf').removeAttribute('src');
  $('pdf').hidden = true;
  $('source-img').removeAttribute('src');
  $('source-img').hidden = true;
  $('source-link').removeAttribute('href');
  $('source-link').hidden = true;
  if (state.pdf) URL.revokeObjectURL(state.pdf);
  state.pdf = null;
  $('source').hidden = false;
}
function clearDetail() {
  clearPdf();
  state.chunk = null;
  $('detail').hidden = true;
  $('review-form').reset();
}
function logout() {
  clearDetail();
  Object.assign(state, { token: '', doc: null, docs: 1, chunks: 1 });
  $('workspace').hidden = $('logout').hidden = true;
  $('login-panel').hidden = false;
  $('doc-filter').hidden = true;
  $('status').value = 'pending_review';
  for (const id of ['content','record','locator','screen','docs-list','chunks-list','docs-pager','chunks-pager','releases-list','release-summary']) $(id).replaceChildren();
  $('upload-form').reset();
  $('publish-form').reset();
  $('login-form').reset();
  $('login-form').elements.phone.focus();
}
async function request(path, options = {}, pdf = false) {
  const url = new URL(path, location.origin);
  if (url.origin !== location.origin) throw new Error('原文地址必须位于本站。');
  const headers = new Headers(options.headers);
  if (state.token) headers.set('Authorization', 'Bearer ' + state.token);
  const res = await fetch(url, { ...options, headers, redirect: 'error', cache: 'no-store' });
  if (state.token && [401, 403].includes(res.status)) {
    logout();
    throw new Error(res.status === 403 ? '当前账号没有审核权限，请使用管理员账号登录。' : '登录已过期，请重新登录。');
  }
  if (pdf && res.ok) {
    const blob = await res.blob();
    const mime = blob.type.split(';')[0];
    const allowed = [
      'application/pdf', 'image/png', 'image/jpeg', 'image/webp',
      'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
    ];
    if (!allowed.includes(mime)) throw new Error('原件响应格式异常，请重新获取。');
    return blob;
  }
  const json = (res.headers.get('content-type') || '').includes('json') ? await res.json() : {};
  if (!res.ok) throw Object.assign(new Error(json.message || ({413:'上传文件过大。',415:'请上传有效的 PDF、图片或 DOCX 文件。'}[res.status]) || '请求失败（HTTP ' + res.status + '）'), { status: res.status, data: json.data });
  return { ...json, httpStatus: res.status };
}
function jsonPost(data) {
  return { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(data) };
}
// Serialize user actions so a late list or PDF response cannot replace a newer selection.
let busy = false;
async function run(action) {
  if (busy) return;
  busy = true;
  const focus = document.activeElement;
  const regions = ['workspace','login-form','logout'].map($);
  regions.forEach(el => { el.inert = true; });
  message('正在处理…');
  try { await action(); }
  catch (error) { message(error.message, true); }
  finally {
    regions.forEach(el => { el.inert = false; });
    busy = false;
    if (focus?.isConnected && focus.checkVisibility() && document.activeElement === document.body) focus.focus();
  }
}
function button(title, action, disabled = false) {
  const el = document.createElement('button');
  el.textContent = title;
  el.disabled = disabled;
  el.onclick = () => run(action);
  return el;
}
function view(tab) {
  $('queue').hidden = tab !== 'chunks';
  $('documents').hidden = tab !== 'docs';
  $('releases').hidden = tab !== 'releases';
  $('queue-tab').setAttribute('aria-pressed', String(tab === 'chunks'));
  $('docs-tab').setAttribute('aria-pressed', String(tab === 'docs'));
  $('releases-tab').setAttribute('aria-pressed', String(tab === 'releases'));
}
function date(value) { return value ? new Date(value).toLocaleString('zh-CN', {hour12:false}) : '—'; }
function audit(item) {
  if (!item.reviewed_at) return labels[item.review_status] || item.review_status;
  return [labels[item.review_status], '审核人 #' + item.reviewed_by, date(item.reviewed_at), item.review_note].filter(Boolean).join(' · ');
}
function detail(item) {
  clearDetail();
  state.chunk = item;
  $('detail').hidden = false;
  $('detail-title').textContent = '片段对照 · 序号 ' + item.seq;
  $('locator').textContent = '文档 #' + item.document_id + ' · ' + item.locator;
  $('content').textContent = item.content;
  $('screen').textContent = [item.screen_verdict, item.screen_category, item.screen_quality == null ? '' : '质量分 ' + item.screen_quality, item.screen_reason].filter(Boolean).join(' · ') || '暂无初筛意见';
  $('record').textContent = audit(item);
  $('review-form').hidden = item.review_status !== 'pending_review';
}
function selectDocument(item) {
  state.doc = item;
  $('doc-filter').hidden = !item;
  $('doc-filter').firstElementChild.textContent = item ? '当前文档：' + item.title : '';
  $('status').value = 'pending_review';
  return list('chunks', 1);
}
function row(kind,item) {
  const el = document.createElement('div'); el.className = 'row';
  const summary = document.createElement('div');
  const title = document.createElement('strong');
  const meta = document.createElement('small');
  const docs = kind === 'docs';
  title.textContent = docs ? item.title : (item.content.length > 100 ? item.content.slice(0,100) + '…' : item.content);
  meta.textContent = docs ? [labels[item.status] || item.status, item.pages ? item.pages + ' 页' : '页数待定', item.failure_reason ? '原因：' + item.failure_reason : '', date(item.created_at)].filter(Boolean).join(' · ') : ['文档 #' + item.document_id, '序号 ' + item.seq, item.locator, labels[item.review_status]].join(' · ');
  summary.append(title,meta);
  if (docs && item.status === 'failed' && item.allow_third_party) {
    el.append(summary, button('重试解析', async () => {
      await request(base + '/documents/' + item.id + '/retry', { method: 'POST' });
      await list('docs', state.docs);
      message('已重新加入解析队列。');
    }));
  } else {
    el.append(summary);
  }
  el.append(button(docs ? '查看片段' : '对照审核', async () => {
    if (docs) return selectDocument(item);
    detail(item);
    $('detail').scrollIntoView({block:'start'});
    message('');
  }));
  return el;
}
async function list(kind, page, keepDetail = false) {
  const docs = kind === 'docs';
  view(kind);
  if (!keepDetail) clearDetail();
  const container = $(kind + '-list');
  const pager = $(kind + '-pager');
  container.textContent = '加载中…';
  pager.replaceChildren();
  const params = new URLSearchParams({ page, per_page: 10 });
  if (!docs) {
    params.set('review_status', $('status').value);
    if (state.doc) params.set('document_id', state.doc.id);
  }
  try {
    const { data, pagination } = await request(base + (docs ? '/documents?' : '/chunks?') + params);
    if (!data.length && page > 1) return list(kind, Math.min(page - 1, Math.max(1,pagination.pages)), keepDetail);
    state[kind] = page;
    container.replaceChildren(...data.map(item => row(kind,item)));
    if (!data.length) container.textContent = docs ? '尚无文档。' : '当前条件下没有片段。';
    pager.append(button('上一页', () => list(kind,page-1), !pagination.hasPrev),
      '第 ' + page + ' / ' + Math.max(1,pagination.pages) + ' 页 · 共 ' + pagination.total + ' 条',
      button('下一页', () => list(kind,page+1), !pagination.hasNext));
    message('');
  } catch (error) {
    container.textContent = '列表加载失败。';
    pager.append(button('重新加载', () => list(kind,page,keepDetail)));
    throw error;
  }
}
$('login-form').onsubmit = event => {
  event.preventDefault();
  run(async () => {
    if (!window.isSecureContext) throw new Error('请通过 HTTPS 或本机回环地址登录。');
    const fields = event.target.elements;
    const { data } = await request('/api/auth/password/login', jsonPost({phone:fields.phone.value.trim(), password:fields.password.value}));
    state.token = data.token;
    fields.password.value = '';
    $('login-panel').hidden = true;
    $('workspace').hidden = $('logout').hidden = false;
    await list('chunks',1);
  });
};
$('logout').onclick = () => { logout(); message('已退出登录。'); };
$('docs-tab').onclick = () => run(() => list('docs',state.docs));
$('queue-tab').onclick = () => run(() => list('chunks',state.chunks));
$('releases-tab').onclick = () => run(() => loadReleases());
async function loadReleases() {
  view('releases');
  clearDetail();
  const container = $('releases-list');
  container.textContent = '加载中…';
  const { data } = await request(base + '/releases');
  $('release-summary').textContent = '审核台已批准 ' + data.approved_count + ' 条'
    + ' · 线上生效共 ' + (data.live_count ?? 0) + ' 条（含历史存量 ' + (data.legacy_count ?? 0) + ' 条）'
    + (data.active_release_id ? ' · 当前生效版本 #' + data.active_release_id : ' · 尚未发布新版本')
    + (data.has_unpublished_changes ? ' · 有未发布的审核变更' : ' · 审核台内容已同步线上');
  $('publish-btn').disabled = data.approved_count === 0;
  if (!data.releases.length) {
    container.textContent = '尚无发布记录。请先在“片段审核”中批准内容，再点击上方按钮发布。';
    message('');
    return;
  }
  container.replaceChildren(...data.releases.map(rel => {
    const el = document.createElement('div'); el.className = 'row';
    const summary = document.createElement('div');
    const title = document.createElement('strong');
    const meta = document.createElement('small');
    title.textContent = '版本 #' + rel.id + (rel.is_active ? '（当前生效）' : '') + (rel.note ? ' · ' + rel.note : '');
    meta.textContent = [rel.chunk_count + ' 条片段', '发布人 #' + rel.released_by, date(rel.released_at), '指纹 ' + rel.release_key.slice(0, 8)].join(' · ');
    summary.append(title, meta);
    el.append(summary);
    if (!rel.is_active) {
      el.append(button('回滚到此版本', async () => {
        await request(base + '/releases/' + rel.id + '/rollback', jsonPost({ mode: 'merge' }));
        await loadReleases();
        message('已回滚到版本 #' + rel.id + '（保留历史存量），线上检索已同步更新。');
      }));
    }
    return el;
  }));
  message('');
}
$('publish-form').onsubmit = event => {
  event.preventDefault();
  run(async () => {
    const note = event.target.elements.note.value.trim();
    const mode = event.target.elements.mode.value;
    const res = await request(base + '/releases', jsonPost({ note, mode }));
    event.target.reset();
    await loadReleases();
    const modeText = mode === 'replace' ? '（整包替换）' : '（保留历史存量增量合并）';
    message(res.httpStatus === 201 ? '版本 #' + res.data.id + ' 发布成功' + modeText + '，线上知识库已更新。' : '已按所选模式同步版本 #' + res.data.id + modeText + '。');
  });
};
$('status').onchange = () => run(() => list('chunks',1));
$('all-docs').onclick = () => run(() => selectDocument(null));
$('upload-form').onsubmit = event => {
  event.preventDefault();
  run(async () => {
    const form = event.target;
    const payload = new FormData(form);
    payload.set('allow_third_party', String(form.elements.allow_third_party.checked));
    const response = await request(base + '/documents', {method:'POST', body:payload});
    form.reset();
    const result = response.httpStatus === 201 ? '文档已接收，等待后台自动解析。' : '相同文件已存在，已复用原文档。';
    try { await list('docs',1); message(result); }
    catch (error) { throw new Error(result + error.message); }
  });
};
$('source').onclick = () => run(async () => {
  const { document_id, locator } = state.chunk;
  const { data } = await request(base + '/documents/' + document_id);
  const blob = await request(data.source_url, {}, true);
  const mime = blob.type.split(';')[0];
  const page = /^pdf:([1-9]\d*)(?::|$)/i.exec(locator)?.[1];
  clearPdf();
  state.pdf = URL.createObjectURL(blob);
  const url = mime === 'application/pdf' && page ? state.pdf + '#page=' + page : state.pdf;
  $('source-link').href = url;
  $('source-link').hidden = false;
  if (mime === 'application/pdf') {
    $('pdf').src = url;
    $('pdf').hidden = false;
    message(page ? '已打开原文第 ' + page + ' 页。' : '原文未标注页码，已从首页打开。');
  } else if (mime.startsWith('image/')) {
    $('source-img').src = url;
    $('source-img').hidden = false;
    message('已加载图片原件。');
  } else {
    message('当前原件为 Word 文档，请点击链接下载后对照查看。');
  }
  $('source').hidden = true;
});
$('review-form').onsubmit = event => {
  event.preventDefault();
  const decision = event.submitter?.value;
  if (!['approved','rejected'].includes(decision)) return;
  const field = event.target.elements.note;
  const note = field.value.trim();
  run(async () => {
    let result, conflict = false;
    try {
      const response = await request(base + '/chunks/' + encodeURIComponent(state.chunk.id) + '/review', jsonPost({decision,note}));
      result = response.data;
    } catch (error) {
      if (error.status === 404) { clearDetail(); await list('chunks',state.chunks); throw error; }
      if (error.status !== 409 || !error.data) throw error;
      result = error.data;
      conflict = true;
    }
    detail(result);
    const feedback = (conflict ? '此片段已被处理，当前记录：' : '审核已保存：') + audit(result);
    try { await list('chunks',state.chunks,true); message(feedback,conflict); }
    catch (error) { throw new Error(feedback + '。' + error.message); }
  });
};
