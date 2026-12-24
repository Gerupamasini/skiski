const $ = s => document.querySelector(s);
const video = $('#video'), canvas = $('#canvas'), chart = $('#chart');
const LABELS = {lean: '内傾（左右の傾き）', knee_left: '左膝', knee_right: '右膝', shoulder_tilt: '肩ラインの傾き', hip_tilt: '腰ラインの傾き'};
const RUN_FIELDS = [['kind', '区分', 'kinds'], ['exam', '検定', 'exams'], ['event', '種目', 'events'], ['score', '得点', 'n'], ['judge1', '検定員1', 'n'], ['judge2', '検定員2', 'n'], ['judge3', '検定員3', 'n'],
  ['skier', '滑走者ID'], ['note', 'メモ']];
const COPY = ['kind', 'exam', 'event']; // 「上と同じ」で写す項目。得点と滑走者IDは人ごとに違うため写さない
const FIELDS = [['venue', '会場'], ['session', '検定会名'], ['date', '開催日', 'date'], ['slope', '斜度'], ['snow', '雪質'],
  ['view', '撮影方法', 'views'], ['rights', '学習に使える根拠', 'rights'], ['source', '出典（URLなど）'], ['note', 'メモ']];
// frameは常に動画全体でのコマ番号。runがnullのときは動画全体を表示する
let meta, videos = [], current = null, runs = [], tracks = [], run = null, pose = null, frame = 0;
let scores = []; // 画面から読み取った得点の候補。確認して入れるまで保存しない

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
  $('#list').replaceChildren(...videos.filter(v => !q || ['name', 'venue', 'session'].some(k => (v[k] || '').toLowerCase().includes(q))).map(v => {
    const b = el('button'); b.append(el('div', v.name));
    if (v.status === 'done') b.append(el('small', `${v.n_runs}滑走`));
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
  if (v) { const was = current.status; current = v; if (v.status !== was) await open(v.id, run?.id); }
  renderList(); renderSummary();
}

async function open(id, runId) {
  const v = videos.find(x => x.id === id);
  current = v; run = pose = null; runs = []; tracks = []; scores = []; frame = 0; video.pause();
  $('#empty').hidden = true; $('#detail').hidden = false;
  renderList(); renderForm(); renderRuns(); renderScores();
  $('#read').hidden = !meta.ocr || v.status !== 'done';
  if (v.status !== 'done') { video.removeAttribute('src'); video.load(); draw(); return; }
  video.src = `/api/videos/${id}/file`;
  const [r, t] = await Promise.all([api(`/api/videos/${id}/runs`), api(`/api/videos/${id}/tracks`)]);
  if (current?.id !== id) return;
  runs = r; tracks = t.tracks; renderRuns();
  await openRun(runs.find(x => x.id === runId) || runs[0]);
}

// rがなければ動画全体を表示する
async function openRun(r) {
  video.pause(); run = r || null; pose = null;
  $('#export').hidden = !run; $('#whole').disabled = !run;
  if (run) $('#export').href = `/api/runs/${run.id}/export`; else $('#showBox').checked = true;
  [$('#seek').min, $('#seek').max] = range();
  for (const tr of $('#runs').children) {
    const on = +tr.dataset.id === run?.id, box = $('.runs'), top = tr.offsetTop - $('.runs thead').offsetHeight;
    tr.setAttribute('aria-current', on);
    if (on && (top < box.scrollTop || tr.offsetTop + tr.offsetHeight > box.scrollTop + box.clientHeight)) box.scrollTop = top; // 選んだ行を見える位置へ
  }
  seek(run ? run.start : frame);
  if (!run) return;
  const p = await api(`/api/runs/${r.id}/pose`);
  if (run === r) { pose = p; draw(); }
}
const range = () => run ? [run.start, run.end] : [0, Math.max((current?.frames || 1) - 1, 0)];
const ready = () => current?.status === 'done';
const clock = f => { const s = Math.floor(f / current.fps); return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`; };

function control(k, name, kind, value) {
  let i;
  if (meta[kind]) { i = el('select'); i.append(new Option('不明', ''), ...meta[kind].map(o => new Option(o, o))); }
  else { i = el('input'); i.type = kind === 'n' ? 'number' : kind === 'date' ? 'date' : 'text'; if (kind === 'n') { i.min = 0; i.max = 100; } i.placeholder = '不明'; }
  i.name = k; i.value = value ?? ''; return i;
}
function renderRuns() {
  $('#runs').replaceChildren(...runs.map((r, n) => {
    const tr = el('tr'), b = el('button', null, 'pick'), img = el('img');
    const td = (...x) => { const d = el('td'); d.append(...x); tr.append(d); };
    tr.dataset.id = r.id; b.type = 'button'; b.onclick = () => openRun(r).catch(e => say(e.message, true));
    img.src = `/api/runs/${r.id}/thumb?t=${r.track_id}`; img.alt = ''; img.loading = 'lazy'; b.append(img, `${n + 1}`); td(b);
    td(r.track_id == null ? '人物が見つかりません' : `${clock(r.start)}〜${clock(r.end)}`);
    const up = el('button', '↑同じ'); up.type = 'button'; up.title = '区分、検定、種目に、一つ上の滑走と同じものを入れます';
    up.setAttribute('aria-label', `滑走${n + 1}の区分、検定、種目を、一つ上と同じにする`);
    up.onclick = async () => {
      const v = Object.fromEntries(COPY.filter(k => runs[n - 1][k] != null).map(k => [k, runs[n - 1][k]])); // 空欄は写さず、入力済みの値を消さない
      if (!Object.keys(v).length) return say(`滑走${n}の区分、検定、種目が未入力です`, true);
      try {
        Object.assign(r, await api(`/api/runs/${r.id}`, json('PATCH', v)));
        for (const k of COPY) tr.querySelector(`[name=${k}]`).value = r[k] ?? '';
        mark(); say(`滑走${n + 1}に、滑走${n}と同じ内容を入れました`); await refresh();
      } catch (e) { say(e.message, true); }
    };
    td(n ? up : '');
    for (const [k, name, kind] of RUN_FIELDS) {
      const i = control(k, name, kind, r[k]); i.setAttribute('aria-label', `滑走${n + 1}の${name}`);
      i.onchange = async () => {
        try {
          if (!i.checkValidity()) throw new Error(`${name}は0〜100の整数で入力してください`);
          Object.assign(r, await api(`/api/runs/${r.id}`, json('PATCH', {[k]: i.value}))); say(`滑走${n + 1}の${name}を保存しました`); mark(); renderScores();
          await refresh();
        } catch (e) { i.value = r[k] ?? ''; say(e.message, true); }
      };
      td(i);
    }
    const mark = () => tr.classList.toggle('off', r.kind != null && r.kind !== '受験者');
    mark(); return tr;
  }));
  renderSummary();
}
async function readScores() {
  const id = current.id, b = $('#read');
  b.disabled = true; say('画面の得点を読み取っています。10分の動画で10秒ほどかかります');
  try {
    const s = await api(`/api/videos/${id}/scores`, json('POST', {}));
    if (current?.id !== id) return;
    scores = s; renderScores();
    say(scores.some(x => x.found.length) ? '読み取りました。一覧で確認してください' : '得点の表示が見つかりませんでした。手で入力してください', !scores.some(x => x.found.length));
  } catch (e) { say(e.message, true); } finally { b.disabled = false; }
}
async function putScore(x) {
  const r = runs.find(r => r.id === x.run);
  Object.assign(r, await api(`/api/runs/${r.id}`, json('PATCH', {score: x.score})));
  $(`#runs tr[data-id="${r.id}"] [name=score]`).value = r.score;
}
function renderScores() {
  const rows = scores.map(x => ({x, r: runs.find(r => r.id === x.run)})).filter(o => o.r);
  const state = ({x, r}) => x.score == null ? 'none' : r.score == null ? 'new' : r.score === x.score ? 'same' : 'diff';
  const by = s => rows.filter(o => state(o) === s), blank = by('new');
  $('#scores').hidden = !rows.length;
  $('#scoreNote').textContent = `入力と違う${by('diff').length}、未入力${blank.length}、読めない${by('none').length}、入力と同じ${by('same').length}`;
  $('#fill').hidden = !blank.length; $('#fill').textContent = `未入力の${blank.length}件に入れる`;
  $('#fill').onclick = () => act(async () => { try { for (const o of blank) await putScore(o.x); } finally { renderScores(); } }, `${blank.length}件の得点を入れました`);
  $('#scoreList').replaceChildren(...['diff', 'none', 'new', 'same'].flatMap(s => by(s).map(({x, r}) => { // 確認が必要なものから並べる
    const li = el('li', null, s), no = runs.indexOf(r) + 1, text = {
      diff: `入力は${r.score}、画面は${x.score}`, new: `画面は${x.score}（未入力）`, same: `${r.score}で一致`,
      none: x.found.length ? `値が割れました（${x.found.join('、')}）` : '読めませんでした'}[s];
    li.append(el('b', `滑走${no}`));
    if (x.image) {
      const b = el('button', null, 'shot'), i = el('img'); i.src = x.image; i.alt = `滑走${no}の画面の得点表示`; b.type = 'button'; b.append(i);
      b.onclick = () => { openRun(r).catch(e => say(e.message, true)); seek(x.frame); }; li.append(b);
    }
    li.append(el('span', text));
    if (x.votes) li.append(el('small', `${x.frames}コマ中${x.votes}コマ`));
    if (s === 'diff' || s === 'new') {
      const b = el('button', `${x.score}を入れる`); b.type = 'button';
      b.onclick = () => act(async () => { await putScore(x); renderScores(); }, `滑走${no}の得点を${x.score}にしました`); li.append(b);
    }
    return li;
  })));
}
function renderSummary() {
  const n = runs.filter(r => r.kind === '受験者').length, u = runs.filter(r => r.kind == null).length;
  $('#summary').textContent = runs.length ? `${runs.length}件（受験者${n}、区分が未確認${u}）・学習に必要な入力がそろった滑走 ${current.ready}${current.rights ? '' : '（「学習に使える根拠」が未入力）'}` : '';
}

function renderForm() {
  const f = $('#form');
  f.replaceChildren(...FIELDS.map(([k, name, kind]) => {
    const l = el('label', name); l.append(control(k, name, kind, current[k])); return l;
  }));
  const row = el('div', null, 'row'), re = el('button', '解析し直す'), del = el('button', '削除', 'danger');
  re.type = del.type = 'button'; row.append(el('button', '検定情報を保存'), re, del); f.append(row);
  re.onclick = () => confirm('追跡からやり直します。長い動画では10分以上かかります。入力した得点などは同じ人物に引き継ぎます。始めますか？')
    && act(() => api(`/api/videos/${current.id}/analyze`, json('POST', {})), '解析を始めました');
  del.onclick = () => confirm(`「${current.name}」と解析結果を削除しますか？`) && act(async () => {
    video.removeAttribute('src'); video.load();
    await api(`/api/videos/${current.id}`, {method: 'DELETE'});
    current = run = pose = null; runs = []; tracks = []; $('#detail').hidden = true; $('#empty').hidden = false;
  }, '削除しました');
}
async function act(fn, ok) { try { await fn(); await refresh(); say(ok); } catch (e) { say(e.message, true); } }
$('#form').onsubmit = e => {
  e.preventDefault();
  act(async () => { current = await api(`/api/videos/${current.id}`, json('PATCH', Object.fromEntries(new FormData(e.target)))); }, '保存しました');
};

const css = n => getComputedStyle(document.documentElement).getPropertyValue(n);
function boxesNow() { return tracks.filter(t => t.frames[0] <= frame && frame <= t.frames.at(-1)).map(t => [t.id, t.boxes[t.frames.indexOf(frame)]]).filter(x => x[1]); }
function draw() {
  const g = canvas.getContext('2d');
  canvas.width = current?.width || 16; canvas.height = current?.height || 9;
  g.clearRect(0, 0, canvas.width, canvas.height);
  const at = run ? frame - run.start : 0;
  $('#metrics').replaceChildren(...Object.entries(LABELS).map(([k, n]) => {
    const x = pose?.metrics[k][at], d = el('div', n); d.append(el('b', x == null ? '—' : `${Math.round(x)}°`)); return d;
  }));
  if (!pose) chart.width = chart.width;
  if (!ready()) { $('#time').textContent = ''; return; }
  const w = Math.max(2, canvas.height / 400);
  if ($('#showBox').checked) for (const [id, b] of boxesNow()) {
    g.lineWidth = w * 1.5; g.strokeStyle = (run ? id === run.track_id : runs.some(r => r.track_id === id)) ? '#ffc83c' : '#fff';
    g.strokeRect(b[0], b[1], b[2] - b[0], b[3] - b[1]);
  }
  const k = pose?.kpts[at];
  if ($('#showPose').checked && k) {
    g.lineWidth = w * 1.5; g.strokeStyle = '#ffc83c'; g.lineCap = 'round';
    for (const [a, b] of meta.skeleton) if (Math.min(k[a][2], k[b][2]) >= meta.min_conf) { g.beginPath(); g.moveTo(k[a][0], k[a][1]); g.lineTo(k[b][0], k[b][1]); g.stroke(); }
    g.fillStyle = '#1e78ff';
    for (const p of k) if (p[2] >= meta.min_conf) { g.beginPath(); g.arc(p[0], p[1], w * 1.6, 0, 7); g.fill(); }
  }
  $('#seek').value = frame; $('#time').textContent = `${(frame / current.fps).toFixed(2)}秒 / コマ ${frame}`;
  if (pose) drawChart();
}
function drawChart() {
  const r = devicePixelRatio, W = chart.width = chart.clientWidth * r, H = chart.height = 150 * r, g = chart.getContext('2d');
  const s = pose.metrics.lean, x = i => i / Math.max(s.length - 1, 1) * W, y = v => H / 2 - v / 90 * H / 2;
  g.strokeStyle = css('--line'); g.lineWidth = r; g.beginPath(); g.moveTo(0, H / 2); g.lineTo(W, H / 2); g.stroke();
  g.strokeStyle = css('--main'); g.lineWidth = 2 * r; g.beginPath(); let on = false;
  s.forEach((v, i) => { if (v == null) { on = false; return; } on ? g.lineTo(x(i), y(v)) : g.moveTo(x(i), y(v)); on = true; }); g.stroke();
  g.strokeStyle = css('--bad'); g.beginPath(); g.moveTo(x(frame - run.start), 0); g.lineTo(x(frame - run.start), H); g.stroke();
  g.fillStyle = css('--sub'); g.font = `${12 * r}px sans-serif`; g.fillText('画面上の内傾角（上：画面右へ傾く、下：左へ傾く）', 8 * r, 16 * r);
}
const clamp = f => { const [a, b] = range(); return Math.max(a, Math.min(b, f)); };
function show(t) {
  if (!ready()) return;
  const f = Math.round(t * current.fps); frame = clamp(f); draw();
  if (run && f >= run.end && !video.paused) video.pause(); // 次の滑走へ進まないよう、この滑走の終わりで止める
}
// コマの中央の時刻を指定し、前後のコマへの丸めを防ぐ
function seek(f) { if (!ready()) return; video.pause(); frame = clamp(f); video.currentTime = (frame + .5) / current.fps; draw(); }
function onFrame(_, m) { if (!video.paused) show(m.mediaTime); video.requestVideoFrameCallback(onFrame); }
if (video.requestVideoFrameCallback) video.requestVideoFrameCallback(onFrame);
else video.ontimeupdate = () => { if (!video.paused) show(video.currentTime); };
video.onplay = video.onpause = () => { $('#play').textContent = video.paused ? '再生' : '停止'; if (video.paused && ready()) show(Math.max(0, video.currentTime - .5 / current.fps)); };
video.onloadedmetadata = () => { video.playbackRate = +$('#rate').value; };
$('#play').onclick = () => {
  if (!video.paused) return video.pause();
  if (run && frame >= run.end) seek(run.start);
  video.play();
};
$('#read').onclick = readScores;
$('#closeScores').onclick = () => { scores = []; renderScores(); };
$('#whole').onclick = () => openRun(null);
$('#rate').onchange = e => { video.playbackRate = +e.target.value; };
$('#seek').oninput = e => seek(+e.target.value);
document.querySelectorAll('[data-step]').forEach(b => b.onclick = () => seek(frame + +b.dataset.step));
$('#showPose').onchange = $('#showBox').onchange = () => draw();
chart.onclick = e => pose && seek(run.start + Math.round(e.offsetX / chart.clientWidth * (pose.kpts.length - 1)));
canvas.onclick = e => {
  if (!ready() || !$('#showBox').checked) return;
  const s = Math.min(canvas.clientWidth / canvas.width, canvas.clientHeight / canvas.height);
  const x = (e.offsetX - (canvas.clientWidth - canvas.width * s) / 2) / s, y = (e.offsetY - (canvas.clientHeight - canvas.height * s) / 2) / s;
  const hit = boxesNow().find(([, b]) => x >= b[0] && x <= b[2] && y >= b[1] && y <= b[3]);
  if (!hit) return;
  const owner = runs.find(r => r.track_id === hit[0]);
  if (owner) { if (owner !== run) openRun(owner).catch(e => say(e.message, true)); return; }
  if (run) confirm('この滑走の人物を、クリックした人に変えますか？ 入力済みの得点などはそのまま残ります。')
    && act(() => api(`/api/runs/${run.id}/track`, json('POST', {track_id: hit[0]})), '選んだ人物で解析し直しています');
  else confirm('クリックした人を、新しい滑走として追加しますか？')
    && act(() => api(`/api/videos/${current.id}/runs`, json('POST', {track_id: hit[0]})), '滑走を追加し、骨格を解析しています');
};
document.addEventListener('keydown', e => {
  if (/INPUT|SELECT|BUTTON|TEXTAREA/.test(e.target.tagName) || !ready()) return;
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
