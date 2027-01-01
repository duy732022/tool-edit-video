// Mục 9: tải video Facebook cả loạt. Dùng chung S, api, post, toast, openDir, $ của trang chính.
let taiPolling = null;

// Nút dấu trang: chạy trên trang Facebook người dùng đang xem, chép hết link video/reels
(function setupBookmarklet() {
  const code = `(()=>{const s=new Set();document.querySelectorAll('a[href]').forEach(a=>{const h=a.href;` +
    `if(/\\/reel\\/\\d+/.test(h))s.add(h.split('?')[0]);else if(/\\/videos\\/\\d+/.test(h))s.add(h.split('?')[0]);` +
    `else if(/\\/watch\\/?\\?v=\\d+/.test(h))s.add(h.split('&')[0]);});const t=[...s].join('\\n');` +
    `if(!s.size){alert('Chưa thấy video nào. Mở trang Reels hoặc Video của kênh rồi kéo xuống cho hiện video.');return;}` +
    `navigator.clipboard.writeText(t).then(()=>alert('Đã chép '+s.size+' link video. Quay lại tool, bấm vào ô link rồi Ctrl+V.'),` +
    `()=>prompt('Chép đoạn dưới đây (Ctrl+C) rồi dán vào tool:',t));})()`;
  const a = document.getElementById('bmLink');
  if (a) { a.href = 'javascript:' + encodeURIComponent(code); a.onclick = e => { e.preventDefault(); toast('Kéo nút này lên thanh dấu trang của Chrome, đừng bấm ở đây.'); }; }
})();

function taiCount() {
  const size = Number(S.tai_moi_nhom) || 4;
  const links = (S.tai_link || '').match(/https?:\/\/\S+/g) || [];
  const videoRe = /\/reel\/\d|\/videos\/(?:[^/?]+\/)?\d|\/watch|\/share\/[vr]\/|fb\.watch\/|story_fbid|\/posts\//;
  const chans = links.filter(u => u.includes('facebook.com') && !videoRe.test(u)).length;
  const vids = links.length - chans;
  $('#taiCount').textContent = (vids ? `Có ${vids} link video → khoảng ${Math.floor(vids / size) || 1} video bán hàng (mỗi video gộp ${size}). ` : '') +
    (chans ? `⚠ ${chans} link là link KÊNH, tool không tải được. Mở kênh trên Chrome, bấm nút "📋 Lấy link video" rồi dán link video vào đây.` : '');
}
document.getElementById('taiLinks')?.addEventListener('input', taiCount);
document.querySelector('[data-k="tai_moi_nhom"]')?.addEventListener('input', taiCount);

async function taiRun() {
  S.tai_link = $('#taiLinks').value;
  try {
    await post('/api/tai/run', { settings: S });
    toast('Bắt đầu tải...'); $('#taiLog').style.display = ''; taiStartPolling();
  } catch (e) { toast(e.message, 1); }
}

function taiStartPolling() { if (!taiPolling) taiPolling = setInterval(taiPoll, 1500); taiPoll(); }
async function taiPoll() {
  let p; try { p = await api('/api/tai/progress'); } catch { return; }
  $('#taiRun').disabled = p.running; $('#taiStop').disabled = !p.running;
  $('#taiAll').style.width = (p.total ? p.done / p.total * 100 : 0) + '%';
  $('#taiCur').style.width = (p.running ? p.current_pct : 0) + '%';
  $('#taiStatus').textContent = p.running ? (p.current || 'Đang chuẩn bị') + (p.current_pct ? ` (${p.current_pct.toFixed(0)}%)` : '')
    : (p.total ? `Đã xử lý ${p.done}/${p.total} link` + (p.failed ? ` (${p.failed} lỗi, xem nhật ký)` : '') : 'Sẵn sàng.');
  if (p.logs.length) { const lg = $('#taiLog'); lg.style.display = ''; lg.textContent = p.logs.join('\n'); lg.scrollTop = lg.scrollHeight; }
  if (!p.running && taiPolling) {
    clearInterval(taiPolling); taiPolling = null;
    if (p.total) {
      toast('Tải xong!'); if (typeof bhKenhLoad === 'function') bhKenhLoad();
      if (S.tai_ghep_luon && typeof bhStartPolling === 'function') { bhStartPolling(); $('#bhRun').scrollIntoView({ behavior: 'smooth', block: 'center' }); }
    }
  }
}

(async function taiInit() {
  if (!S || S.tai_moi_nhom === undefined) return setTimeout(taiInit, 300);
  taiCount();
  try { const p = await api('/api/tai/progress'); if (p.running) taiStartPolling(); else if (p.logs.length) taiPoll(); } catch {}
})();
