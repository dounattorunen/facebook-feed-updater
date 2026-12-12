/*!
 * bath-ec.com 人気ランキング表示
 * /ranking/ranking.json（毎週月曜に GitHub Actions が自動更新）を読み込んで表示します。
 * 読み込めなかったときは、HTMLに書いてある内容がそのまま表示されます。
 */
(function () {
  'use strict';
  var JSON_URL = 'https://www.bath-ec.com/ranking/ranking.json';

  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }
  function yen(n) { return '&yen;' + Number(n).toLocaleString('ja-JP'); }
  function stars(r) {
    var n = Math.round(r - 0.01), s = '';  // 4.5→★4つ、4.6→★5つ（今のページと同じ）
    for (var i = 1; i <= 5; i++) s += i <= n ? '★' : '☆';
    return s;
  }
  function jpDate(iso) {
    var d = iso.split('-');
    return Number(d[0]) + '年' + Number(d[1]) + '月' + Number(d[2]) + '日';
  }

  /* ---------- トップページ ---------- */
  function renderTop(list, data) {
    var items = data.all.map(function (it) {
      return '<li><a href="' + esc(it.url) + '"><img src="' + esc(it.image) + '" alt="' + esc(it.top_name) + '" loading="lazy" width="600" height="600" style="height:auto" /></a>' +
        '<p class="top-ranking-number">' + it.rank + '</p>' +
        '<p>' + esc(it.top_name) + '</p></li>';
    });
    var $ = window.jQuery;
    if ($ && $(list).hasClass('slick-initialized')) {
      // スライダー（slick）を同じ設定のまま作り直す（slickAdd だと li の中身が崩れるため）
      var opts = $.extend(true, {}, $(list).slick('getSlick').originalSettings);
      $(list).slick('unslick');
      list.innerHTML = items.join('');
      $(list).slick(opts);
    } else {
      list.innerHTML = items.join('');
    }
  }

  /* ---------- ランキングページ ---------- */
  function card(it, isAll) {
    var noCls = it.rank <= 3 ? 'rk-no' + it.rank : 'rk-nox';
    var liCls = isAll && it.rank <= 3 ? 'rk-card rk-top' : 'rk-card';
    var tags = it.tags && it.tags.length ? '<ul class="rk-tags">' + it.tags.map(function (t) { return '<li>' + esc(t) + '</li>'; }).join('') + '</ul>' : '';
    var rev = it.rating ? '<p class="rk-stars"><a href="https://www.bath-ec.com/fs/bath/ReviewListGoods.html?goods=' + esc(it.id) + '"><span>' + stars(it.rating) + '</span> ' + it.rating.toFixed(1) + '（' + it.review_count + '件）</a></p>' : '';
    return '<li class="' + liCls + '">' +
      '<a class="rk-img" href="' + esc(it.url) + '"><span class="rk-no ' + noCls + '">' + it.rank + '<small>位</small></span>' +
      '<img src="' + esc(it.image) + '" alt="' + esc(it.brand + ' ' + it.name) + '" loading="lazy" width="600" height="600"></a>' +
      '<div class="rk-body"><p class="rk-brand">' + esc(it.brand) + '</p>' +
      '<p class="rk-name"><a href="' + esc(it.url) + '">' + esc(it.name) + '</a></p>' +
      '<p class="rk-code">' + esc(it.code) + '</p>' + tags + rev +
      '<p class="rk-price gaihan-price" data-price="' + it.price + '"><strong>' + yen(it.price) + '(消費税込)</strong></p>' +
      '<a class="rk-btn" href="' + esc(it.url) + '">商品を見る</a></div></li>';
  }
  function renderRankingPage(data) {
    var fill = function (id, items, isAll) {
      var ul = document.querySelector('#' + id + ' .rk-list');
      if (ul && items.length) ul.innerHTML = items.map(function (it) { return card(it, isAll); }).join('');
    };
    fill('rk-all', data.all, true);
    data.categories.forEach(function (c) { fill('rk-' + c.key, c.items.slice(0, 5), false); });
    var meta = document.querySelector('.rk-meta');
    if (meta) {
      var e = data.period.end.split('-');
      meta.textContent = jpDate(data.updated) + '更新　／　集計期間：' + jpDate(data.period.start) + '〜' + Number(e[1]) + '月' + Number(e[2]) + '日（オンラインショップでのご購入数）';
    }
    var ld = document.getElementById('rk-itemlist-ld') || document.createElement('script');
    ld.type = 'application/ld+json'; ld.id = 'rk-itemlist-ld';
    ld.text = JSON.stringify({
      '@context': 'https://schema.org', '@type': 'ItemList', name: '人気ランキング 総合TOP' + data.all.length,
      url: 'https://www.bath-ec.com/ranking/', numberOfItems: data.all.length,
      itemListElement: data.all.map(function (it) { return { '@type': 'ListItem', position: it.rank, url: it.url, name: it.brand + ' ' + it.name }; })
    });
    if (!ld.parentNode) document.head.appendChild(ld);
  }


  /* ---------- カテゴリページ（futureshop の商品一覧の上に差し込む） ---------- */
  // カテゴリのURLコード → ranking.json のカテゴリ。ここに無いカテゴリは総合TOP10を出す
  var CATEGORY_MAP = {
    pumps: 'pumps', flatshoes: 'pumps',
    moccasins: 'moccasin',
    sneaker: 'sneaker',
    boots: 'boots'
  };
  // ランキングを出さないカテゴリ
  var CATEGORY_HIDE = ['mens', 'kids', 'goods', 'bag', 'order', 'po', 'co'];

  var CSS = '' +
    '.bxrk{max-width:1000px;margin:40px auto 48px;padding:0 4px;box-sizing:border-box;color:#222}' +
    '.bxrk *{box-sizing:border-box}' +
    '.bxrk-head{text-align:center;margin:0 0 22px}' +
    '.bxrk-en{margin:0;font-size:26px;font-weight:bold;letter-spacing:.14em;line-height:1.3}' +
    '.bxrk-ja{margin:8px 0 0;font-size:13px;color:#666;letter-spacing:.08em}' +
    '.bxrk-ja:before{content:"";display:block;width:40px;height:1px;background:#222;margin:0 auto 8px}' +
    '.bxrk-wrap{position:relative}' +
    '.bxrk-list{display:flex;gap:16px;margin:0;padding:2px 2px 10px;list-style:none;overflow-x:auto;scroll-snap-type:x mandatory;scroll-behavior:smooth;-webkit-overflow-scrolling:touch;scrollbar-width:none}' +
    '.bxrk-list::-webkit-scrollbar{display:none}' +
    '.bxrk-item{flex:0 0 calc((100% - 64px)/5);scroll-snap-align:start;margin:0;padding:0;list-style:none}' +
    '.bxrk-item a{display:block;color:inherit;text-decoration:none}' +
    '.bxrk-img{position:relative;display:block;aspect-ratio:1/1;overflow:hidden;background:#f4f4f4}' +
    '.bxrk-img img{display:block;width:100%;height:100%;max-width:none;object-fit:cover;transition:transform .4s}' +
    '.bxrk-item a:hover .bxrk-img img{transform:scale(1.04)}' +
    '.bxrk-no{position:absolute;top:0;left:0;min-width:32px;height:32px;padding:0 6px;display:flex;align-items:center;justify-content:center;background:rgba(34,34,34,.85);color:#fff;font-size:14px;font-weight:bold;line-height:1}' +
    '.bxrk-no1{background:#b8952e}.bxrk-no2{background:#8e979e}.bxrk-no3{background:#a5713f}' +
    '.bxrk-brand{margin:9px 0 2px;font-size:11px;color:#888;line-height:1.4}' +
    '.bxrk-name{margin:0;font-size:13px;line-height:1.5;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}' +
    '.bxrk-price{margin:4px 0 0;font-size:13px;font-weight:bold}' +
    '.bxrk-price small{font-size:10px;font-weight:normal;color:#888}' +
    '.bxrk-btn{position:absolute;top:calc((100% - 70px)/2);width:40px;height:40px;margin-top:-20px;border:0;border-radius:50%;background:#fff;box-shadow:0 2px 8px rgba(0,0,0,.18);cursor:pointer;z-index:2;transition:opacity .2s}' +
    '.bxrk-btn:after{content:"";position:absolute;top:50%;left:50%;width:9px;height:9px;border-top:2px solid #333;border-right:2px solid #333}' +
    '.bxrk-prev{left:-14px}.bxrk-prev:after{transform:translate(-30%,-50%) rotate(-135deg)}' +
    '.bxrk-next{right:-14px}.bxrk-next:after{transform:translate(-70%,-50%) rotate(45deg)}' +
    '.bxrk-btn[hidden]{display:block;opacity:0;pointer-events:none}' +
    '.bxrk-more{margin:14px 0 0;text-align:center;font-size:13px}' +
    '.bxrk-more a{display:inline-block;padding:9px 28px;border:1px solid #222;color:#222;text-decoration:none;letter-spacing:.06em}' +
    '.bxrk-more a:hover{background:#222;color:#fff}' +
    '#mattrz-cx-campaign-element-campaign-130632{display:none!important}' +  /* 旧：MATTRZ CX のランキング差し込み */
    '@media (max-width:767px){' +
      '.bxrk{margin:28px auto 32px;padding:0 0 0 12px}' +
      '.bxrk-en{font-size:22px}' +
      '.bxrk-list{gap:12px;padding-right:12px}' +
      '.bxrk-item{flex-basis:40%}' +
      '.bxrk-btn{display:none!important}' +
      '.bxrk-more{padding-right:12px}' +
    '}';

  function categoryCode() {
    var m = location.pathname.match(/\/fs\/bath\/c\/([^\/?#]+)/);
    return m ? decodeURIComponent(m[1]).toLowerCase() : null;
  }

  function renderCategory(data) {
    var code = categoryCode();
    if (!code || CATEGORY_HIDE.indexOf(code) >= 0) return;
    // 差し込む位置：PC は商品一覧の枠の前、スマホは「カテゴリ名」見出しの前
    var anchor = document.querySelector('.system_content > .FS2_GroupLayout') ||
                 document.querySelector('.FS2_CategoryItemList > h1.FS2_PageTitle') ||
                 document.getElementById('FS2_pagination_top');
    if (!anchor || document.querySelector('.bxrk')) return;

    var key = CATEGORY_MAP[code];
    var cat = null;
    data.categories.forEach(function (c) { if (c.key === key && c.items.length >= 3) cat = c; });
    var items = cat ? cat.items : data.all;
    var sub = cat ? cat.label + ' 人気ランキング' : '人気アイテムランキング';

    if (!document.getElementById('bxrk-css')) {
      var st = document.createElement('style'); st.id = 'bxrk-css'; st.textContent = CSS;
      document.head.appendChild(st);
    }
    var box = document.createElement('section');
    box.className = 'bxrk';
    box.setAttribute('aria-label', sub);
    box.innerHTML =
      '<div class="bxrk-head"><p class="bxrk-en">ITEM RANKING</p><p class="bxrk-ja">' + esc(sub) + '</p></div>' +
      '<div class="bxrk-wrap">' +
        '<button type="button" class="bxrk-btn bxrk-prev" aria-label="前へ" hidden></button>' +
        '<ul class="bxrk-list">' + items.map(function (it) {
          var no = it.rank <= 3 ? ' bxrk-no' + it.rank : '';
          return '<li class="bxrk-item"><a href="' + esc(it.url) + '">' +
            '<span class="bxrk-img"><span class="bxrk-no' + no + '">' + it.rank + '</span>' +
            '<img src="' + esc(it.image) + '" alt="' + esc(it.brand + ' ' + it.name) + '" loading="lazy" width="600" height="600"></span>' +
            '<p class="bxrk-brand">' + esc(it.brand) + '</p>' +
            '<p class="bxrk-name">' + esc(it.name) + '</p>' +
            '<p class="bxrk-price">' + yen(it.price) + '<small>（税込）</small></p></a></li>';
        }).join('') + '</ul>' +
        '<button type="button" class="bxrk-btn bxrk-next" aria-label="次へ"></button>' +
      '</div>' +
      '<p class="bxrk-more"><a href="https://www.bath-ec.com/ranking/">ランキングをもっと見る</a></p>';
    anchor.parentNode.insertBefore(box, anchor);

    var list = box.querySelector('.bxrk-list'), prev = box.querySelector('.bxrk-prev'), next = box.querySelector('.bxrk-next');
    function step() { var li = list.querySelector('.bxrk-item'); return li ? (li.getBoundingClientRect().width + 16) * 2 : 300; }
    function sync() {
      prev.hidden = list.scrollLeft <= 4;
      next.hidden = list.scrollLeft + list.clientWidth >= list.scrollWidth - 4;
    }
    prev.addEventListener('click', function () { list.scrollBy({ left: -step(), behavior: 'smooth' }); });
    next.addEventListener('click', function () { list.scrollBy({ left: step(), behavior: 'smooth' }); });
    list.addEventListener('scroll', sync, { passive: true });
    window.addEventListener('resize', sync);
    sync();

    // 外部ツール（MATTRZ CX）のランキング差し込みが残っていたら隠す（二重表示を防ぐ）
    Array.prototype.forEach.call(document.querySelectorAll('[id^="mattrz-cx-campaign-element"]'), function (el) {
      if (/ITEM RANKING/.test(el.textContent || '')) el.style.display = 'none';
    });
  }

  function run() {
    var top = document.getElementById('top-ranking');
    var rk = document.getElementById('rk-all');
    var cat = categoryCode();
    if (!top && !rk && !cat) return;
    fetch(JSON_URL, { cache: 'no-cache' })
      .then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); })
      .then(function (data) {
        if (!data || !data.all || !data.all.length) return;
        if (top) renderTop(top, data);
        if (rk) renderRankingPage(data);
        if (cat) renderCategory(data);
      })
      .catch(function () { /* 読み込めないときはHTMLの内容のまま */ });
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', run); else run();
})();
