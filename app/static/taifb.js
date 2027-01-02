// Mục 9: tải video Facebook cả loạt. Dùng chung S, api, post, toast, openDir, $ của trang chính.
let taiPolling = null;

// Nút dấu trang "⬇ Tải kênh này": chạy trên trang Facebook người dùng đang xem trong Chrome.
// Hỏi số video, tự kéo trang xuống cho tới khi đủ, rồi mở tool với danh sách link để tải luôn.
// Hàm này được chép nguyên vào dấu trang nên không được dùng biến nào bên ngoài.
function fbGrab(tool) {
  if (window.__tvTai) return;
  // Nhớ video đã lấy của từng kênh (lưu ngay trong Chrome) để lần sau chỉ lấy video MỚI
  const u = new URL(location.href);
  const seg = u.pathname.split('/').filter(Boolean);
  const chan = u.searchParams.get('id') || (seg[0] === 'people' ? seg[2] || seg[1] : seg[0]) || 'kenh';
  const key = 'tvDaLay:' + chan;
  let seen = new Set();
  try { seen = new Set(JSON.parse(localStorage.getItem(key) || '[]')); } catch (e) {}
  const want = parseInt(prompt((seen.size ? 'Kênh này bạn đã lấy ' + seen.size + ' video rồi, lần này nút chỉ lấy video MỚI.\n' : '') +
    'Tải bao nhiêu video mới của kênh này? (ví dụ 20, 30, 40)', '30'), 10);
  if (!want || want < 1) return;
  window.__tvTai = 1;
  const rules = [[/\/reel\/(\d+)/, m => 'https://www.facebook.com/reel/' + m[1] + '/'],
                 [/\/videos\/(?:[^/?#]+\/)?(\d{6,})/, m => 'https://www.facebook.com/watch/?v=' + m[1]],
                 [/\/watch\/?\?v=(\d+)/, m => 'https://www.facebook.com/watch/?v=' + m[1]]];
  const found = new Map(), old = new Set();
  const grab = () => document.querySelectorAll('a[href]').forEach(a => {
    for (const [r, f] of rules) { const m = a.href.match(r); if (m) { if (seen.has(m[1])) old.add(m[1]); else if (!found.has(m[1])) found.set(m[1], f(m)); break; } }
  });
  const box = document.createElement('div');
  box.style.cssText = 'position:fixed;top:14px;right:14px;z-index:2147483647;background:#e8473c;color:#fff;padding:14px 18px;' +
    'border-radius:12px;font:600 15px/1.4 Segoe UI,sans-serif;box-shadow:0 6px 24px #0006;cursor:pointer;max-width:340px';
  document.body.appendChild(box);
  let still = 0, last = -1, turns = 0, timer = 0;
  const finish = () => {
    clearInterval(timer);
    const ids = [...found.keys()].slice(0, want), links = ids.map(i => found.get(i));
    if (!links.length) { box.remove(); window.__tvTai = 0; alert(old.size ? 'Kênh này không còn video mới: ' + old.size + ' video đang hiện bạn đều đã lấy rồi.' : 'Chưa thấy video nào. Mở trang Reels hoặc Video của kênh rồi bấm lại.'); return; }
    const ten = ((document.title || '').replace(/^\(\d+\)\s*/, '').replace(/\s*[|\-–]\s*Facebook.*$/i, '').trim()
      || (document.querySelector('h1') || {}).innerText || '').trim();
    box.style.background = '#16a34a';
    box.textContent = '✅ Đã lấy ' + links.length + ' video mới' + (old.size ? ' (bỏ qua ' + old.size + ' video đã lấy lần trước)' : '') + (links.length < want ? ', kênh chỉ còn chừng này' : '') +
      '. BẤM VÀO ĐÂY để mở tool và tải.';
    box.onclick = () => {
      ids.forEach(i => seen.add(i));
      try { localStorage.setItem(key, JSON.stringify([...seen].slice(-5000))); } catch (e) {}
      window.open(tool + '/#banhang&ten=' + encodeURIComponent(ten) + '&tai=' + encodeURIComponent(links.join('\n')), '_blank');
      box.remove(); window.__tvTai = 0;
    };
  };
  box.onclick = finish;
  timer = setInterval(() => {
    grab();
    box.textContent = '⬇ Đang lấy video mới: ' + Math.min(found.size, want) + '/' + want + (old.size ? ' (bỏ qua ' + old.size + ' đã lấy)' : '') + ' … (bấm để dừng sớm)';
    if (found.size >= want || ++turns > 300) return finish();
    const all = found.size + old.size;
    if (all === last) { if (++still >= 8) return finish(); } else { still = 0; last = all; }
    window.scrollTo(0, document.documentElement.scrollHeight);
  }, 1200);
}

(function setupBookmarklet() {
  const a = document.getElementById('bmLink');
  if (!a) return;
  a.href = 'javascript:' + encodeURIComponent(`(${fbGrab.toString()})(${JSON.stringify(location.origin)})`);
  a.onclick = e => { e.preventDefault(); toast('Kéo nút này lên thanh dấu trang của Chrome, đừng bấm ở đây.'); };
})();

// Mở từ nút "Tải kênh này": link nằm trong địa chỉ trang → điền sẵn rồi tải luôn
function taiFromHash() {
  const h = location.hash.slice(1); if (!h.includes('tai=')) return;
  const q = new URLSearchParams(h.slice(h.indexOf('&') + 1));
  history.replaceState(null, '', '#banhang');
  const links = q.get('tai') || ''; if (!links) return;
  S.tai_link = links; if (q.get('ten')) S.tai_ten_kenh = q.get('ten');
  fill(); taiCount();
  toast(`Đã nhận ${links.split('\n').length} video từ Facebook, bắt đầu tải...`);
  setTimeout(taiRun, 600);
}

function taiCount() {
  const size = Number(S.tai_moi_nhom) || 4;
  const links = (S.tai_link || '').match(/https?:\/\/\S+/g) || [];
  const videoRe = /\/reel\/\d|\/videos\/(?:[^/?]+\/)?\d|\/watch|\/share\/[vr]\/|fb\.watch\/|story_fbid|\/posts\//;
  const chans = links.filter(u => u.includes('facebook.com') && !videoRe.test(u)).length;
  const vids = links.length - chans;
  $('#taiCount').textContent = (vids ? `Có ${vids} link video → khoảng ${Math.floor(vids / size) || 1} video bán hàng (mỗi video gộp ${size}). ` : '') +
    (chans ? `⚠ ${chans} link là link KÊNH, tool không tải được. Mở kênh trên Chrome rồi bấm nút "⬇ Tải kênh này" trên thanh dấu trang.` : '');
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
  taiCount(); taiFromHash();
  try { const p = await api('/api/tai/progress'); if (p.running) taiStartPolling(); else if (p.logs.length) taiPoll(); } catch {}
})();
