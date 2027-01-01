// Mục 8: ghép video bán hàng. Dùng chung S, api, post, toast, fill, saveSoon, scan, openDir của trang chính.
let bhPolling = null;

async function bhPick(key) {
  toast('Đang mở hộp chọn thư mục (có thể nằm sau trình duyệt)...');
  try {
    const r = await post('/api/pick-folder', { start: S[key] });
    if (r.path) { S[key] = r.path; fill(); saveSoon(); bhScan(); }
  } catch (e) { toast(e.message, 1); }
}

async function bhScan() {
  const el = $('#bhFound');
  try {
    const r = await post('/api/bh/scan', { folder: S.bh_thu_muc_vao });
    el.textContent = '';
    bhKenhLoad();
    if (!r.exists) { el.textContent = '⚠ Thư mục này không tồn tại.'; return; }
    if (!r.products.length) { el.textContent = '⚠ Chưa có video nào. Chép các video của sản phẩm vào đây.'; return; }
    const b = document.createElement('b'); b.textContent = `Có ${r.products.length} sản phẩm: `;
    el.append(b, r.products.slice(0, 4).map(p => `${p.name} (${p.count} video)`).join(', ') + (r.products.length > 4 ? '…' : ''));
    if (r.products.some(p => p.count < 2)) el.append(' · ⚠ sản phẩm chỉ có 1 video thì không có gì để ghép thêm.');
  } catch (e) { el.textContent = e.message; }
}

async function bhKenhLoad() {
  const sel = $('#bhKenh'); if (!sel) return;
  let list = []; try { list = await post('/api/bh/kenh', { folder: S.bh_thu_muc_vao }); } catch {}
  const old = sel.value; sel.innerHTML = '';
  if (!list.length) { sel.add(new Option('Chưa có kênh nào đã tải video', '')); $('#bhTronBtn').disabled = true; return; }
  list.forEach(k => sel.add(new Option(`${k.name} (${k.count} video)`, k.name)));
  if (list.some(k => k.name === old)) sel.value = old;
  $('#bhTronBtn').disabled = false;
}

async function bhTron() {
  const kenh = $('#bhKenh').value; if (!kenh) return;
  try {
    await post('/api/bh/tron', { settings: S, kenh, size: Number($('#bhTronSize').value) });
    toast('Đang trộn lại và ghép bản mới...'); $('#bhLog').style.display = ''; bhStartPolling();
  } catch (e) { toast(e.message, 1); }
}

async function bhRun() {
  try {
    await post('/api/bh/run', { settings: S });
    toast('Bắt đầu ghép video bán hàng...');
    $('#bhLog').style.display = '';
    bhStartPolling();
  } catch (e) { toast(e.message, 1); }
}
async function bhStop() { await post('/api/bh/stop'); toast('Đang dừng...'); }

function bhStartPolling() { if (!bhPolling) bhPolling = setInterval(bhPoll, 1500); bhPoll(); }
async function bhPoll() {
  let p; try { p = await api('/api/bh/progress'); } catch { return; }
  $('#bhRun').disabled = p.running; $('#bhStop').disabled = !p.running;
  $('#bhAll').style.width = (p.total ? p.done / p.total * 100 : 0) + '%';
  $('#bhCur').style.width = (p.running ? p.current_pct : 0) + '%';
  $('#bhStatus').textContent = p.running
    ? `Sản phẩm ${Math.min(p.done + 1, p.total)}/${p.total}: ${p.current || 'đang chuẩn bị'} ${p.current_pct ? '(' + p.current_pct.toFixed(0) + '%)' : ''}`
    : (p.total ? `Đã xong ${p.done}/${p.total} sản phẩm` + (p.failed ? ` (${p.failed} lỗi, xem nhật ký)` : '') : 'Sẵn sàng.');
  if (p.logs.length) { const lg = $('#bhLog'); lg.style.display = ''; lg.textContent = p.logs.join('\n'); lg.scrollTop = lg.scrollHeight; }
  if (!p.running && bhPolling) { clearInterval(bhPolling); bhPolling = null; if (p.total) { toast('Ghép xong!'); bhLoadResults(); } }
}

async function bhLoadResults() {
  const box = $('#bhResults'); box.innerHTML = '';
  let list; try { list = await api('/api/bh/results'); } catch { return; }
  if (!list.length) return;
  const grid = document.createElement('div');
  grid.style.cssText = 'display:grid;grid-template-columns:repeat(auto-fill,minmax(230px,1fr));gap:10px';
  list.forEach(r => {
    const card = document.createElement('div');
    card.style.cssText = 'border:1px solid var(--line);border-radius:10px;overflow:hidden;background:var(--soft)';
    const media = document.createElement('div'); media.style.cssText = 'position:relative;cursor:pointer;background:#000';
    const img = document.createElement('img'); img.src = `/bh-thumb/${encodeURIComponent(r.stem)}?t=${Date.now()}`;
    img.style.cssText = 'width:100%;display:block;height:320px;object-fit:contain';
    const play = document.createElement('span'); play.textContent = '▶';
    play.style.cssText = 'position:absolute;inset:0;display:grid;place-items:center;font-size:34px;color:#fff;text-shadow:0 2px 8px #000';
    media.append(img, play);
    media.onclick = () => {
      const v = document.createElement('video'); v.controls = true; v.autoplay = true;
      v.src = `/bh-video/${encodeURIComponent(r.stem)}?t=${Date.now()}`;
      v.style.cssText = 'width:100%;display:block;height:320px;background:#000';
      media.replaceWith(v);
    };
    const info = document.createElement('div'); info.style.cssText = 'padding:8px 10px;font-size:13px';
    const title = document.createElement('div'); title.style.fontWeight = '600';
    title.textContent = `🛍 ${r.san_pham} · ${Math.round(r.thoi_luong)} giây` + (r.cach === 'ai' ? '' : ' (ghép theo cách đoán, không có AI)');
    const ol = document.createElement('ol'); ol.style.cssText = 'margin:6px 0 0;padding-left:18px;overflow-wrap:anywhere';
    r.doan.forEach(d => {
      const li = document.createElement('li');
      li.textContent = `${d.mo_ta || d.ten} (${d.start.toFixed(1)}–${d.end.toFixed(1)}s)`;
      li.title = d.ten; ol.appendChild(li);
    });
    const row = document.createElement('div'); row.className = 'row'; row.style.cssText = 'margin-top:8px;flex-wrap:wrap;gap:6px';
    const use = document.createElement('button'); use.className = 'blue'; use.textContent = 'Ghép nhạc, logo (mục 1)';
    use.onclick = () => { S.thu_muc_vao = S.bh_thu_muc_ra; fill(); saveSoon(); scan(); toast('Đã chọn thư mục video bán hàng làm video gốc ở mục 1.'); };
    const op = document.createElement('button'); op.textContent = '📂 Mở thư mục';
    op.onclick = () => openDir(S.bh_thu_muc_ra);
    row.append(use, op);
    info.append(title, ol, row);
    card.append(media, info);
    grid.appendChild(card);
  });
  box.appendChild(grid);
}

async function bhInit() {
  if (!S || S.bh_do_dai === undefined) return setTimeout(bhInit, 300);
  bhScan();
  bhLoadResults();
  try { const p = await api('/api/bh/progress'); if (p.running) bhStartPolling(); } catch {}
}
bhInit();
