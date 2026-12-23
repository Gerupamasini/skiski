const $ = s => document.querySelector(s);
const video = $('#video'), canvas = $('#canvas'), chart = $('#chart');
const LABELS = {lean: '内傾（左右の傾き）', knee_left: '左膝', knee_right: '右膝', shoulder_tilt: '肩ラインの傾き', hip_tilt: '腰ラインの傾き'};
const FIELDS = [['exam', '検定種別', 'exams'], ['event', '種目', 'events'], ['score', '得点', 'n'], ['judge1', '検定員1', 'n'], ['judge2', '検定員2', 'n'], ['judge3', '検定員3', 'n'],
  ['skier', '滑走者ID（匿名可）'], ['venue', '会場'], ['session', '検定会名'], ['date', '開催日', 'date'], ['slope', '斜度'], ['snow', '雪質'],
  ['view', '撮影方法', 'views'], ['rights', '学習に使える根拠', 'rights'], ['source', '出典（URLなど）'], ['note', 'メモ']];
let meta, videos = [], current = null, pose = null, frame = 0;

async function api(url, opt) {
  const r = await fetch(url, opt);
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(typeof j.detail === 'string' ? j.detail : '処理に失敗しました');
  return j;
}
const json = (method, body) => ({method, headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});
function say(text, err = false) { $('#msg').textContent = text; $('#msg').className = err ? 'err' : ''; }
function el(tag, text, cls) { const e = document.createElement(tag); if (text != null) e.textContent = text; if (cls) e.className = cls; return e; }

async function upload(files) {
  const failed = [];
  let n = 0;
  for (const f of files) {
    say(`登録中 ${++n}/${files.length}: ${f.name}`);
    const d = new FormData(); d.append('file', f);
    try { await api('/api/videos', {method: 'POST', body: d}); } catch (e) { failed.push(`${f.name}: ${e.message}`); }
    await refresh();
  }
  say(failed.length ? failed.join(' / ') : `${n}本を登録しました`, failed.length > 0);
}

function renderList() {
  const q = $('#search').value.trim().toLowerCase();
  $('#list').replaceChildren(...videos.filter(v => !q || ['name', 'venue', 'event', 'exam', 'skier', 'session'].some(k => (v[k] || '').toLowerCase().includes(q))).map(v => {
    const b = el('button'); b.append(el('div', v.name));
    const info = [v.exam, v.event, v.score != null ? `${v.score}点` : null].filter(Boolean).join(' ');
    if (v.status === 'done') b.append(el('small', `${info || '検定情報は未入力'}・追跡 ${Math.round(v.coverage * 100)}%`));
    else if (v.status === 'error') b.append(el('small', v.error, 'err'));
    else { const p = el('progress'); p.value = v.progress; b.append(el('small', v.stage || '待機中'), p); }
    b.setAttribute('aria-current', v.id === current?.id);
    b.onclick = () => open(v.id);
    const li = el('li'); li.append(b); return li;
  }));
}

async function refresh() {
  videos = await api('/api/videos');
  const v = videos.find(x => x.id === current?.id);
  if (v && v.status !== current.status) { current = v; if (v.status === 'done') await open(v.id); }
  renderList();
}

async function open(id) {
  const v = videos.find(x => x.id === id);
  current = v; pose = null; frame = 0; video.pause();
  $('#empty').hidden = true; $('#detail').hidden = false;
  renderList(); renderForm();
  if (v.status !== 'done') { video.removeAttribute('src'); video.load(); draw(); return; }
  video.src = `/api/videos/${id}/file`;
  $('#export').href = `/api/videos/${id}/export`;
  const p = await api(`/api/videos/${id}/pose`);
  if (current?.id !== id) return;
  pose = p; $('#seek').max = p.kpts.length - 1; draw();
}

function renderForm() {
  const f = $('#form');
  f.replaceChildren(...FIELDS.map(([k, name, kind]) => {
    const l = el('label', name); let i;
    if (meta[kind]) { i = el('select'); i.append(new Option('不明', ''), ...meta[kind].map(o => new Option(o, o))); }
    else { i = el('input'); if (kind === 'n') { i.type = 'number'; i.min = 0; i.max = 100; } if (kind === 'date') i.type = 'date'; i.placeholder = '不明'; }
    i.name = k; i.value = current[k] ?? ''; l.append(i); return l;
  }));
  const row = el('div', null, 'row'), re = el('button', '解析し直す'), del = el('button', '削除', 'danger');
  re.type = del.type = 'button'; row.append(el('button', '検定情報を保存'), re, del); f.append(row);
  re.onclick = () => act(() => api(`/api/videos/${current.id}/analyze`, json('POST', {})), '解析を始めました');
  del.onclick = () => confirm(`「${current.name}」と解析結果を削除しますか？`) && act(async () => {
    video.removeAttribute('src'); video.load();
    await api(`/api/videos/${current.id}`, {method: 'DELETE'});
    current = null; pose = null; $('#detail').hidden = true; $('#empty').hidden = false;
  }, '削除しました');
}
async function act(fn, ok) { try { await fn(); await refresh(); say(ok); } catch (e) { say(e.message, true); } }
$('#form').onsubmit = e => {
  e.preventDefault();
  act(async () => { current = await api(`/api/videos/${current.id}`, json('PATCH', Object.fromEntries(new FormData(e.target)))); }, '保存しました');
};

const css = n => getComputedStyle(document.documentElement).getPropertyValue(n);
function boxesNow() { return pose.tracks.map(t => [t.id, t.boxes[t.frames.indexOf(frame)]]).filter(x => x[1]); }
function draw() {
  const g = canvas.getContext('2d');
  canvas.width = current?.width || 16; canvas.height = current?.height || 9;
  g.clearRect(0, 0, canvas.width, canvas.height);
  $('#metrics').replaceChildren(...Object.entries(LABELS).map(([k, n]) => {
    const x = pose?.metrics[k][frame], d = el('div', n); d.append(el('b', x == null ? '—' : `${Math.round(x)}°`)); return d;
  }));
  if (!pose) { $('#time').textContent = ''; chart.width = chart.width; return; }
  const w = Math.max(2, canvas.height / 400);
  if ($('#showBox').checked) for (const [id, b] of boxesNow()) {
    g.lineWidth = w * 1.5; g.strokeStyle = id === pose.track_id ? '#ffc83c' : '#fff';
    g.strokeRect(b[0], b[1], b[2] - b[0], b[3] - b[1]);
  }
  const k = pose.kpts[frame];
  if ($('#showPose').checked && k) {
    g.lineWidth = w * 1.5; g.strokeStyle = '#ffc83c'; g.lineCap = 'round';
    for (const [a, b] of meta.skeleton) if (Math.min(k[a][2], k[b][2]) >= meta.min_conf) { g.beginPath(); g.moveTo(k[a][0], k[a][1]); g.lineTo(k[b][0], k[b][1]); g.stroke(); }
    g.fillStyle = '#1e78ff';
    for (const p of k) if (p[2] >= meta.min_conf) { g.beginPath(); g.arc(p[0], p[1], w * 1.6, 0, 7); g.fill(); }
  }
  $('#seek').value = frame; $('#time').textContent = `${(frame / pose.fps).toFixed(2)}秒 / コマ ${frame}`;
  drawChart();
}
function drawChart() {
  const r = devicePixelRatio, W = chart.width = chart.clientWidth * r, H = chart.height = 150 * r, g = chart.getContext('2d');
  const s = pose.metrics.lean, x = i => i / Math.max(s.length - 1, 1) * W, y = v => H / 2 - v / 90 * H / 2;
  g.strokeStyle = css('--line'); g.lineWidth = r; g.beginPath(); g.moveTo(0, H / 2); g.lineTo(W, H / 2); g.stroke();
  g.strokeStyle = css('--main'); g.lineWidth = 2 * r; g.beginPath(); let on = false;
  s.forEach((v, i) => { if (v == null) { on = false; return; } on ? g.lineTo(x(i), y(v)) : g.moveTo(x(i), y(v)); on = true; }); g.stroke();
  g.strokeStyle = css('--bad'); g.beginPath(); g.moveTo(x(frame), 0); g.lineTo(x(frame), H); g.stroke();
  g.fillStyle = css('--sub'); g.font = `${12 * r}px sans-serif`; g.fillText('画面上の内傾角（上：画面右へ傾く、下：左へ傾く）', 8 * r, 16 * r);
}
function show(t) { if (pose) { frame = Math.max(0, Math.min(pose.kpts.length - 1, Math.round(t * pose.fps))); draw(); } }
// コマの中央の時刻を指定し、前後のコマへの丸めを防ぐ
function seek(f) { if (!pose) return; video.pause(); frame = Math.max(0, Math.min(pose.kpts.length - 1, f)); video.currentTime = (frame + .5) / pose.fps; draw(); }
function onFrame(_, m) { if (!video.paused) show(m.mediaTime); video.requestVideoFrameCallback(onFrame); }
if (video.requestVideoFrameCallback) video.requestVideoFrameCallback(onFrame);
else video.ontimeupdate = () => { if (!video.paused) show(video.currentTime); };
video.onplay = video.onpause = () => { $('#play').textContent = video.paused ? '再生' : '停止'; if (video.paused && pose) show(Math.max(0, video.currentTime - .5 / pose.fps)); };
video.onloadedmetadata = () => { video.playbackRate = +$('#rate').value; };
$('#play').onclick = () => video.paused ? video.play() : video.pause();
$('#rate').onchange = e => { video.playbackRate = +e.target.value; };
$('#seek').oninput = e => seek(+e.target.value);
document.querySelectorAll('[data-step]').forEach(b => b.onclick = () => seek(frame + +b.dataset.step));
$('#showPose').onchange = $('#showBox').onchange = () => draw();
chart.onclick = e => pose && seek(Math.round(e.offsetX / chart.clientWidth * (pose.kpts.length - 1)));
canvas.onclick = e => {
  if (!pose || !$('#showBox').checked) return;
  const s = Math.min(canvas.clientWidth / canvas.width, canvas.clientHeight / canvas.height);
  const x = (e.offsetX - (canvas.clientWidth - canvas.width * s) / 2) / s, y = (e.offsetY - (canvas.clientHeight - canvas.height * s) / 2) / s;
  const hit = boxesNow().find(([, b]) => x >= b[0] && x <= b[2] && y >= b[1] && y <= b[3]);
  if (hit && hit[0] !== pose.track_id) act(() => api(`/api/videos/${current.id}/analyze`, json('POST', {track_id: hit[0]})), '選んだ人物で解析し直しています');
};
document.addEventListener('keydown', e => {
  if (/INPUT|SELECT|BUTTON|TEXTAREA/.test(e.target.tagName) || !pose) return;
  if (e.key === 'ArrowLeft') seek(frame - 1); else if (e.key === 'ArrowRight') seek(frame + 1); else if (e.key === ' ') { e.preventDefault(); $('#play').click(); }
});
$('#files').onchange = e => { upload([...e.target.files]); e.target.value = ''; };
const drop = $('#drop');
drop.ondragover = e => { e.preventDefault(); drop.classList.add('over'); };
drop.ondragleave = () => drop.classList.remove('over');
drop.ondrop = e => { e.preventDefault(); drop.classList.remove('over'); upload([...e.dataTransfer.files]); };
$('#search').oninput = renderList;
addEventListener('resize', () => pose && drawChart());

meta = await api('/api/meta');
await refresh();
setInterval(() => refresh().catch(() => say('サーバーに接続できません。起動画面を確認してください', true)), 1500);
