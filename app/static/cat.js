// Mục 7: cắt cảnh hay từ video dài. Dùng chung S, api, post, toast, fill, saveSoon, scan của trang chính.
let cutPolling = null;

function fmtTime(t) {
  t = Math.floor(t);
  const h = Math.floor(t / 3600), m = Math.floor(t % 3600 / 60), s = t % 60;
  return (h ? h + ':' + String(m).padStart(2, '0') : m) + ':' + String(s).padStart(2, '0');
}

async function cutPick(key) {
  toast('Đang mở hộp chọn thư mục (có thể nằm sau trình duyệt)...');
  try {
    const r = await post('/api/pick-folder', { start: S[key] });
    if (r.path) { S[key] = r.path; fill(); saveSoon(); cutScan(); }
  } catch (e) { toast(e.message, 1); }
}

async function cutScan() {
  const el = $('#cutFound');
  try {
    const r = await post('/api/scan', { folder: S.cat_thu_muc_vao });
    el.textContent = '';
    if (!r.exists) { el.textContent = '⚠ Thư mục này không tồn tại.'; return; }
    if (!r.count) { el.textContent = '⚠ Chưa có video nào. Chép phim dài vào thư mục này.'; return; }
    const b = document.createElement('b'); b.textContent = `Có ${r.count} video dài: `;
    el.append(b, r.names.slice(0, 3).join(', ') + (r.count > 3 ? '…' : ''));
  } catch (e) { el.textContent = e.message; }
}

async function cutRun() {
  if (+S.cat_min > +S.cat_max) return toast('Độ dài tối thiểu đang lớn hơn tối đa', 1);
  try {
    await post('/api/cut/run', { settings: S });
    toast('Bắt đầu tìm cảnh hay...');
    $('#cutLog').style.display = '';
    cutStartPolling();
  } catch (e) { toast(e.message, 1); }
}
async function cutStop() { await post('/api/cut/stop'); toast('Đang dừng...'); }

function cutStartPolling() { if (!cutPolling) cutPolling = setInterval(cutPoll, 1500); cutPoll(); }
async function cutPoll() {
  let p; try { p = await api('/api/cut/progress'); } catch { return; }
  $('#cutRun').disabled = p.running; $('#cutStop').disabled = !p.running;
  const all = p.total ? (p.done / p.total) * 100 : 0;
  $('#cutAll').style.width = all + '%'; $('#cutCur').style.width = (p.running ? p.current_pct : 0) + '%';
  $('#cutStatus').textContent = p.running
    ? `Video ${Math.min(p.done + 1, p.total)}/${p.total}: ${p.current || 'đang chuẩn bị'} ${p.current_pct ? '(' + p.current_pct.toFixed(0) + '%)' : ''}`
    : (p.total ? `Đã xong ${p.done}/${p.total} video` + (p.failed ? ` (${p.failed} lỗi, xem nhật ký)` : '') : 'Sẵn sàng.');
  if (p.logs.length) { const lg = $('#cutLog'); lg.style.display = ''; lg.textContent = p.logs.join('\n'); lg.scrollTop = lg.scrollHeight; }
  if (!p.running && cutPolling) { clearInterval(cutPolling); cutPolling = null; if (p.total) { toast('Cắt xong!'); cutLoadResults(); } }
}

async function cutLoadResults() {
  const box = $('#cutResults'); box.innerHTML = '';
  let list; try { list = await api('/api/cut/results'); } catch { return; }
  list.forEach(r => {
    const head = document.createElement('div'); head.className = 'row'; head.style.cssText = 'margin:14px 0 8px;flex-wrap:wrap';
    const t = document.createElement('b'); t.textContent = `🎬 ${r.video} → ${r.doan.length} đoạn`;
    const use = document.createElement('button'); use.className = 'blue'; use.textContent = 'Dùng các đoạn này làm video gốc (mục 1) để ghép nhạc, logo';
    use.onclick = () => { S.thu_muc_vao = r.thu_muc_ra; fill(); saveSoon(); scan(); toast('Đã chọn làm video gốc. Kéo lên mục 1 để xem.'); };
    const op = document.createElement('button'); op.textContent = '📂 Mở thư mục';
    op.onclick = () => openDir(r.thu_muc_ra);
    head.append(t, use, op);
    const grid = document.createElement('div');
    grid.style.cssText = 'display:grid;grid-template-columns:repeat(auto-fill,minmax(200px,1fr));gap:10px';
    r.doan.forEach(c => {
      const card = document.createElement('div');
      card.style.cssText = 'border:1px solid var(--line);border-radius:10px;overflow:hidden;background:var(--soft)';
      const media = document.createElement('div'); media.style.cssText = 'position:relative;cursor:pointer;background:#000';
      const img = document.createElement('img'); img.src = `/cut-thumb/${encodeURIComponent(r.stem)}/${c.anh}`;
      img.style.cssText = 'width:100%;display:block;height:260px;object-fit:contain';
      const play = document.createElement('span'); play.textContent = '▶';
      play.style.cssText = 'position:absolute;inset:0;display:grid;place-items:center;font-size:34px;color:#fff;text-shadow:0 2px 8px #000';
      media.append(img, play);
      media.onclick = () => {
        const v = document.createElement('video'); v.controls = true; v.autoplay = true;
        v.src = `/cut-clip/${encodeURIComponent(r.stem)}/${encodeURIComponent(c.file)}`;
        v.style.cssText = 'width:100%;display:block;height:260px;background:#000';
        media.replaceWith(v);
      };
      const info = document.createElement('div'); info.style.cssText = 'padding:8px 10px;font-size:13px';
      const title = document.createElement('div'); title.style.fontWeight = '600'; title.textContent = c.tieu_de;
      const meta = document.createElement('div'); meta.style.color = 'var(--muted)';
      meta.textContent = `${fmtTime(c.start)} → ${fmtTime(c.end)} · ${Math.round(c.thoi_luong)} giây · ${'★'.repeat(Math.max(1, Math.min(5, Math.round(c.diem / 2))))}`;
      const why = document.createElement('div'); why.style.cssText = 'margin-top:4px;overflow-wrap:anywhere'; why.textContent = c.ly_do;
      info.append(title, meta, why);
      card.append(media, info);
      grid.appendChild(card);
    });
    box.append(head, grid);
  });
}

function cutFitShow() { $('#cutFit').style.display = S.cat_khung_hinh === 'goc' ? 'none' : ''; }

async function cutAiCheck() {
  try {
    const c = await api('/api/cut/check');
    const note = $('#cutAiNote');
    const parts = [];
    if (c.claude) parts.push('Máy này có cài Claude (cần đăng nhập mới dùng được).');
    if (c.co_khoa) parts.push('✅ Đã lưu khoá API: nếu Claude trên máy không chạy, tool tự dùng khoá này.');
    if (!c.claude && !c.co_khoa) parts.push('⚠ Máy này chưa có AI: chế độ Thông minh sẽ tự chuyển sang cách Nhanh, đoạn cắt KHÔNG có tiêu đề. Dán khoá API bên dưới để bật AI.');
    if (c.claude && !c.co_khoa) parts.push('Nên dán khoá API bên dưới để dự phòng khi Claude chưa đăng nhập.');
    note.textContent = parts.join(' ');
    note.style.color = c.co_khoa ? '' : '#c0392b';
    $('#cutKeyRow').style.display = '';
    $('#cutKeyDel').style.display = c.co_khoa ? '' : 'none';
    $('#cutKey').placeholder = c.co_khoa ? 'Đã lưu khoá. Dán khoá mới vào đây nếu muốn đổi' : 'Dán khoá API (sk-ant-...) vào đây';
  } catch {}
}

async function cutSaveKey(remove) {
  const k = remove ? '' : $('#cutKey').value.trim();
  if (!remove && !k.startsWith('sk-ant-')) return toast('Khoá API phải bắt đầu bằng sk-ant-. Mã dạng TVN100-... là mã nạp credit, phải nhập trên trang fableaiapi.com để đổi lấy khoá.');
  try {
    await post('/api/connect', { anthropic_api_key: k });
    $('#cutKey').value = '';
    toast(remove ? 'Đã xoá khoá API' : 'Đã lưu khoá API. Chế độ Thông minh đã bật.');
    cutAiCheck();
  } catch (e) { toast('Lưu khoá không được: ' + e.message); }
}

async function cutInit() {
  if (!S || S.cat_min === undefined) return setTimeout(cutInit, 300);
  cutScan(); cutFitShow();
  document.querySelector('[data-k="cat_khung_hinh"]').addEventListener('input', cutFitShow);
  cutAiCheck();
  cutLoadResults();
  try { const p = await api('/api/cut/progress'); if (p.running) cutStartPolling(); } catch {}
}
cutInit();
