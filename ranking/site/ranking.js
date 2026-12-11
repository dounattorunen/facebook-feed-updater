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
      return '<li><a href="' + esc(it.url) + '"><img src="' + esc(it.image) + '" alt="' + esc(it.top_name) + '" loading="lazy" width="600" height="600" /></a>' +
        '<p class="top-ranking-number">' + it.rank + '</p>' +
        '<p>' + esc(it.top_name) + '</p></li>';
    });
    var $ = window.jQuery;
    if ($ && $(list).hasClass('slick-initialized')) {
      $(list).slick('removeSlide', null, null, true);
      items.forEach(function (h) { $(list).slick('slickAdd', h); });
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
    data.categories.forEach(function (c) { fill('rk-' + c.key, c.items, false); });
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

  function run() {
    var top = document.getElementById('top-ranking');
    var rk = document.getElementById('rk-all');
    if (!top && !rk) return;
    fetch(JSON_URL, { cache: 'no-cache' })
      .then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); })
      .then(function (data) {
        if (!data || !data.all || !data.all.length) return;
        if (top) renderTop(top, data);
        if (rk) renderRankingPage(data);
      })
      .catch(function () { /* 読み込めないときはHTMLの内容のまま */ });
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', run); else run();
})();
