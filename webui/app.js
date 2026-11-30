/* KO Takip — web arayüzü (tek dosya, kütüphanesiz). Sunucu: web/sunucu.py; durum saniyede bir /api/durum'dan çekilir,
   komutlar /api/komut'a gider (uygulamanın kendi iş parçacığında, düğmeye basılmış gibi çalışır).
   Sayfa hiçbir dış adrese istek atmaz. Okunan her metin (eşya / oyuncu adı OCR'dan gelir) ekrana kaçışlanarak yazılır. */
(() => {
'use strict';

// ------------------------------------------------------------------ anahtar
// Anahtar adresle gelir (?k=...); saklanır ve adres çubuğundan kaldırılır (yer imine / geçmişe düşmesin).
const P = new URLSearchParams(location.search);
let KEY = P.get('k') || '';
try { if (KEY) sessionStorage.setItem('kt', KEY); else KEY = sessionStorage.getItem('kt') || ''; } catch (e) { /* özel pencere */ }
if (P.get('k')) history.replaceState(null, '', location.pathname + location.hash);

// ------------------------------------------------------------------ yardımcılar
const $ = (s, el) => (el || document).querySelector(s);
const esc = s => String(s == null ? '' : s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const iki = n => String(n).padStart(2, '0');
const fInt = n => Math.round(n || 0).toString().replace(/\B(?=(\d{3})+(?!\d))/g, '.');
// masaüstündeki yazımla aynı: 2M 230K / 296K / 1428
const fCoin = n => {
  n = Math.trunc(n || 0);
  if (n < 0) return '−' + fCoin(-n);
  const m = Math.floor(n / 1e6), k = Math.floor(n % 1e6 / 1e3);
  return m ? (k ? m + 'M ' + k + 'K' : m + 'M') : n >= 10000 ? Math.floor(n / 1000) + 'K' : String(n);
};
const fTL = v => {
  v = Number(v || 0);
  if (Math.abs(v) >= 100) return (v < 0 ? '−' : '') + fInt(Math.abs(Math.round(v)));
  const t = Math.abs(v).toFixed(2).replace('.', ',');
  return (v < 0 && t !== '0,00' ? '−' : '') + t;
};
const hms = s => { s = Math.max(0, Math.floor(s || 0)); return iki(Math.floor(s / 3600)) + ':' + iki(Math.floor(s % 3600 / 60)) + ':' + iki(s % 60); };
const kalan = s => { const m = Math.max(1, Math.round((s || 0) / 60)); return m >= 60 ? Math.floor(m / 60) + ' sa ' + iki(m % 60) + ' dk' : m + ' dk'; };
const saat = t => { const d = new Date(t * 1000); return iki(d.getHours()) + ':' + iki(d.getMinutes()) + ':' + iki(d.getSeconds()); };
const gunSaat = t => { const d = new Date(t * 1000); return iki(d.getDate()) + '.' + iki(d.getMonth() + 1) + ' ' + iki(d.getHours()) + ':' + iki(d.getMinutes()); };
const once = t => { const s = Math.max(0, Math.floor(Date.now() / 1000 - t)); return s < 60 ? s + ' sn' : s < 3600 ? Math.floor(s / 60) + ' dk' : Math.floor(s / 3600) + ' sa ' + Math.floor(s % 3600 / 60) + ' dk'; };
const isaretli = v => (v >= 0 ? '+' : '−') + fCoin(Math.abs(v));

let D = null;                 // son durum (/api/durum)
let yol = '';                 // açık sayfa
let kapsam = 'ben';           // 'ben' | 'parti'
let bagli = true, yetkisiz = false;
const yazilan = new WeakMap();
function yaz(el, h) { if (el && yazilan.get(el) !== h) { yazilan.set(el, h); el.innerHTML = h; } }
const tlOran = () => (D && D.oturum && D.oturum.tl) || (D && D.tl) || null;
const tl = coin => { const r = tlOran(); return r && Math.abs(coin * r) >= 0.005 ? '≈ ' + fTL(coin * r) + ' ₺' : ''; };
// Fare bir listenin üstündeyken o liste yeniden çizilmez (satırlar tıklanırken kaymasın); fare çıkınca güncellenir.
const ustunde = el => !!el && el.matches(':hover');

// ------------------------------------------------------------------ sunucu
async function al(adres) {
  const r = await fetch(adres, { headers: { 'X-KT': KEY }, cache: 'no-store' });
  if (!r.ok) { const e = new Error('sunucu ' + r.status); e.status = r.status; throw e; }
  return r.json();
}
async function komut(a, veri) {
  const r = await fetch('/api/komut', { method: 'POST', headers: { 'X-KT': KEY, 'Content-Type': 'application/json' }, body: JSON.stringify(Object.assign({ a }, veri || {})) });
  let j;
  try { j = await r.json(); } catch (e) { j = { hata: 'sunucu ' + r.status }; }
  if (j && j.hata) throw new Error(j.hata);
  return j || {};
}
// Komutu çalıştırır; hata olursa bildirir (false döner), olmazsa durumu hemen yeniler (sonucu döner).
async function yap(a, veri, tamam) {
  try {
    const j = await komut(a, veri);
    if (tamam) bildir(tamam, 'iyi');
    cek();
    return j;
  } catch (e) { bildir(e.message || 'İşlem başarısız', 'hata'); return false; }
}

// ------------------------------------------------------------------ bildirim, pencere
function bildir(metin, tur) {
  const b = document.createElement('div');
  b.className = 'bil ' + (tur || '');
  b.textContent = metin;
  $('#bildirim').appendChild(b);
  setTimeout(() => b.remove(), tur === 'hata' ? 6000 : 3200);
}
let pencereKapaninca = null;
function pencereAc(h, kapaninca) {
  const p = $('#pencere');
  p.innerHTML = '<div class="pn" role="dialog" aria-modal="true">' + h + '</div>';
  p.hidden = false;
  pencereKapaninca = kapaninca || null;
  const ilk = $('input:not([type=hidden]),select,textarea', p) || $('button', p);
  if (ilk) ilk.focus();
}
function pencereKapat() {
  const p = $('#pencere');
  if (p.hidden) return;
  p.hidden = true;
  p.innerHTML = '';
  const f = pencereKapaninca;
  pencereKapaninca = null;
  if (f) f();
}
const pHata = m => { const h = $('#pencere .hata'); if (h) h.textContent = m || ''; };
const pDeger = ad => { const el = $('#pencere [name="' + ad + '"]'); return el ? el.value.trim() : ''; };

// ------------------------------------------------------------------ ortak parçalar
const karo = (k, v, s, cls, ek) => '<div class="karo ' + (cls || '') + '"' + (ek || '') + '><div class="k">' + esc(k) + '</div><div class="v">' + v + '</div><div class="s">' + (s || '&nbsp;') + '</div></div>';
const karoDugme = (is, k, v, s, baslik) => '<button type="button" class="karo" data-is="' + is + '" title="' + esc(baslik || '') + '"><div class="k">' + esc(k) + '</div><div class="v">' + v + '</div><div class="s">' + (s || '&nbsp;') + '</div></button>';
const hap = (et, deger, cls, baslik) => '<span class="hap"' + (baslik ? ' title="' + esc(baslik) + '"' : '') + '><span class="et">' + esc(et) + '</span><b class="' + (cls || '') + '">' + deger + '</b></span>';
const secici = (is, secili, sec) => '<span class="secici" role="group">' + sec.map(([k, t]) => '<button type="button" data-is="' + is + '" data-v="' + k + '" class="' + (secili === k ? 'acik' : '') + '">' + esc(t) + '</button>').join('') + '</span>';
// eşya adı + seviye rozeti: [etiket, tür, asıl eşya, seviye]
function esyaAdi(etiket, tur, asil, sv) {
  if (asil && etiket !== asil) return esc(asil) + '<span class="sv">+' + esc(sv) + '</span>';
  return esc(etiket) + (tur === 'unknown' ? '<span class="et-k">listede yok</span>' : tur === 'noearn' ? '<span class="et-k">kazanç dışı</span>' : '');
}
const benim = () => kapsam === 'ben';
const KAPSAM = [['ben', 'Ben'], ['parti', 'Parti']];

// ------------------------------------------------------------------ sayfalar
const SEKMELER = [['canli', 'Canlı'], ['droplar', "Drop'lar"], ['olaylar', 'Olaylar'], ['esyalar', 'Eşyalar'], ['gecmis', 'Geçmiş'], ['ayarlar', 'Ayarlar']];
const SAYFA = {};
let AKIS = [];                // Canlı akışında çizilen droplar (satıra tıklanınca buradan bulunur)
let akisSuz = 'hepsi';        // 'hepsi' | 'degerli'
let gorulenDrop = 0;          // en son çizilen dropun zamanı (yenisi bir kez parlar)

// ---------------------------------------------------------------- Canlı
SAYFA.canli = {
  kur(el) {
    el.innerHTML = '<div id="c-bos"></div><div id="c-ana" hidden>' +
      '<div class="cubuk"><span class="durumyazi" id="c-durum"></span><span id="c-dugmeler" style="display:flex;flex-wrap:wrap;gap:8px"></span><div class="bosluk"></div><span id="c-kapsam"></span></div>' +
      '<div class="karolar"><div id="c-k1"></div><div id="c-k2"></div><div id="c-k3"></div><div id="c-k4"></div><div id="c-k5"></div><div id="c-k6"></div></div>' +
      '<div class="kart" id="c-hedef" style="margin-bottom:12px;padding:11px 16px"></div>' +
      '<div class="haplar" id="c-haplar"></div>' +
      '<div id="c-sorular"></div>' +
      '<div class="iki"><div class="kart bitisik"><div id="c-akisbas"></div><div class="akis" id="c-akis"></div></div>' +
      '<div class="sutun"><div class="kart" id="c-kisiler"></div><div class="kart" id="c-saatler"></div><div class="kart" id="c-potlar"></div></div></div></div>';
  },
  ciz() {
    const o = D.oturum;
    if (!$('#c-ana')) return;
    $('#c-bos').hidden = !!o;
    $('#c-ana').hidden = !o;
    if (!o) return yaz($('#c-bos'), bosEkran());
    const st = o.durum, ben = benim();
    // ---- oturum çubuğu
    const durum = o.duraklatildi ? ['Duraklatıldı', 'var(--kehribar)', ''] : o.aktif.length ? ['Uyarı: ' + o.aktif[0], 'var(--kirmizi)', ' canli'] : ['Çalışıyor', 'var(--yesil)', ' canli'];
    yaz($('#c-durum'), '<span class="nokta' + durum[2] + '" style="background:' + durum[1] + '"></span><span style="color:' + durum[1] + '">' + esc(durum[0]) + '</span>');
    yaz($('#c-dugmeler'), '<button type="button" class="dugme" data-is="duraklat">' + (o.duraklatildi ? '▶ Devam et' : '❚❚ Duraklat') + '</button>' +
      '<button type="button" class="dugme" data-is="tur" title="Eşyaları sattım: ekran yeni turdan devam eder (oturum toplamı kalır)">↺ Yeni tur</button>' +
      (o.tur.geri ? '<button type="button" class="dugme bos" data-is="tur_geri">↶ Turu geri al</button>' : '') +
      '<button type="button" class="dugme kirmizi" data-is="durdur">■ Durdur ve rapor al</button>');
    yaz($('#c-kapsam'), secici('kapsam', kapsam, KAPSAM));
    // ---- sorular (ortak loot, yeni / fiyatsız eşya)
    yaz($('#c-sorular'), sorular(o));
    // ---- gösterge karoları
    const kaz = ben ? o.kazanc : o.kazanc_parti, coin = ben ? o.coin : o.coin_parti, saatlik = kaz * 3600 / Math.max(1, o.sure);
    const t0 = new Date((o.basladi || 0) * 1000);
    yaz($('#c-k1'), karo('Süre', hms(D.saat || o.sure), 'başlangıç ' + iki(t0.getHours()) + ':' + iki(t0.getMinutes()) + (o.tur.biten ? ' · tur ' + o.tur.n : '')));
    yaz($('#c-k2'), karo(ben ? 'Tahmini kazancın' : 'Partinin kazancı', fCoin(kaz), 'coin ' + fCoin(coin) + ' · eşya ' + fCoin(kaz - coin), 'ana', ' title="' + fInt(kaz) + ' coin"'));
    yaz($('#c-k3'), karoDugme('gb', 'TL karşılığı', tlOran() && kaz > 0 ? tl(kaz) : '—',
      D.gb_tl ? '1 GB = ' + esc(D.gb_tl) + ' ₺ ▾' : '<span class="dikkat">GB fiyatını gir ▾</span>', 'GB fiyatı (TL): coin tutarlarının TL karşılığı bununla hesaplanır'));
    yaz($('#c-k4'), karo('Saatte', o.sure >= 120 && kaz ? '~' + fCoin(saatlik) : '—',
      o.sure >= 120 ? ['yalnız coin ~' + fCoin(coin * 3600 / o.sure), tlOran() && kaz ? tl(saatlik) : '',
        ben && D.kiyas && D.kiyas.pct != null ? 'spot ort. ' + (D.kiyas.pct >= 0 ? '+' : '−') + Math.abs(D.kiyas.pct) + '%' : ''].filter(Boolean).join(' · ') : 'ilk 2 dakikadan sonra',
      '', ben && D.kiyas && D.kiyas.pct != null ? ' title="Bu spotun geçmiş ortalaması ~' + fCoin(D.kiyas.avg) + ' / saat (' + D.kiyas.n + ' oturum)"' : ''));
    yaz($('#c-k5'), karo('Kesilen mob', fInt(o.mob.n), [o.mob.saatlik ? '~' + fInt(o.mob.saatlik) + '/sa' : '', esc(o.mob.ad)].filter(Boolean).join(' · ') || 'coin satırlarından sayılır'));
    yaz($('#c-k6'), o.pot_masraf ? karo('Net kazanç', fCoin(o.net), 'pot −' + fCoin(o.pot_masraf) + (tlOran() ? ' · ' + tl(o.net) : ''))
      : karo('Altın net', o.altin.net == null ? '—' : isaretli(o.altin.net), o.altin.net == null ? 'envanteri aç' : 'envanterdeki gerçek değişim'));
    // ---- oturum hedefi
    yaz($('#c-hedef'), hedefKart(o));
    // ---- durum hapları
    yaz($('#c-haplar'), haplar(o, st));
    // ---- akış
    const hepsi = o.droplar.filter(d => !ben || d[1] === o.ana);
    const dg = hepsi.filter(d => d[4] === 'valuable');
    const donuk = ustunde($('#c-akis')) && AKIS.length > 0;
    if (!donuk) AKIS = (akisSuz === 'degerli' ? dg : hepsi).slice(0, 120);
    yaz($('#c-akisbas'), '<div class="kb"><div class="kt">Son droplar</div>' + secici('akissuz', akisSuz, [['hepsi', 'Tümü'], ['degerli', '◆ Değerli']]) +
      '<div class="bosluk"></div><span class="soluk" style="font-size:13px">' + (dg.length ? dg.length + ' değerli · ' + fCoin(dg.reduce((a, d) => a + d[3], 0)) : 'satıra tıkla: + seviyesi, satış fiyatı, düzeltme') + '</span></div>' +
      (AKIS.length ? '<div class="sat bas' + (tlOran() ? '' : ' notl') + '"><span>Saat</span><span>Drop</span><span>Kim</span><span class="dg">Değer</span>' + (tlOran() ? '<span class="tl">TL</span>' : '') + '</div>' : ''));
    const enYeni = AKIS.length ? AKIS[0][0] : 0;
    if (!donuk) yaz($('#c-akis'), AKIS.length ? AKIS.map((d, i) =>
      '<div class="sat tik t-' + d[4] + (tlOran() ? '' : ' notl') + (gorulenDrop && d[0] > gorulenDrop ? ' yeni' : '') + '" data-is="drop" data-i="' + i + '"><span class="z">' + saat(d[0]) + '</span><span class="ad">' +
      esyaAdi(d[2], d[4], d[5], d[6]) + '</span><span class="kim">' + esc(d[1]) + '</span><span class="dg">' + (d[3] ? fCoin(d[3]) : '<span class="soluk">—</span>') + '</span>' +
      (tlOran() ? '<span class="tl">' + (d[3] ? tl(d[3]) : '') + '</span>' : '') + '</div>').join('')
      : '<div class="yok">' + (akisSuz === 'degerli' ? 'Bu takipte henüz değerli drop yok.' : 'Henüz drop yok. Eşya satırları okundukça burada görünür.') + '</div>');
    if (enYeni > gorulenDrop) gorulenDrop = enYeni;
    // ---- kişiler, saatlik, potlar
    const ks = o.kisiler.filter(k => k.adet || k.ben);
    yaz($('#c-kisiler'), '<div class="kt" style="margin-bottom:8px">Kişiler</div><table class="tb"><tr><th>Kişi</th><th class="n">Drop</th><th class="n">Değer</th></tr>' +
      ks.map(k => '<tr><td' + (k.ben ? ' style="font-weight:700"' : '') + '>' + esc(k.ad) + (k.ben ? ' <span class="soluk" style="font-weight:400">(sen)</span>' : '') + (o.parti.takilan[k.ad] != null ? ' <span class="dikkat" title="takılmış olabilir">⚠ ' + o.parti.takilan[k.ad] + ' dk</span>' : '') +
        '</td><td class="n">' + k.adet + '</td><td class="n">' + fCoin(k.deger) + '</td></tr>').join('') + '</table>');
    yaz($('#c-saatler'), saatlikGrafik(o.saatler));
    const pt = o.potlar.filter(p => p.adet != null);
    $('#c-potlar').hidden = !pt.length;
    yaz($('#c-potlar'), '<div class="kt" style="margin-bottom:6px">Potlar</div><div class="liste">' + pt.map(p =>
      '<div class="l"><span>' + esc(p.ad) + (p.harcanan ? ' <span class="soluk">· ' + p.harcanan + ' harcandı</span>' : '') + '</span><span>' + p.adet + (p.kalan_sn ? ' <span class="soluk">· ~' + kalan(p.kalan_sn) + '</span>' : '') + '</span></div>').join('') + '</div>');
  }
};

function bosEkran() {
  let h = '';
  if (D.devam) {
    h += '<div class="kart soru" style="max-width:760px"><div class="kt">Yarım kalan takip var</div><p style="margin:8px 0 2px;font-weight:600">' + esc(D.devam.baslik) + '</p>' +
      '<p class="soluk" style="margin:0">' + esc(D.devam.neden) + '. Devam edersen kapalı kalınan süre duraklama sayılır; “Raporla ve bitir” son kayıttaki hâlini rapora ve geçmişe yazar.</p>' +
      '<div class="dugmeler"><button type="button" class="dugme buyuk yesil" data-is="devam">▶ Kaldığı yerden devam</button><button type="button" class="dugme buyuk bos" data-is="devam_bitir">Raporla ve bitir</button></div></div>';
  }
  h += '<div class="kart" style="max-width:760px;padding:22px 24px"><div class="kt" style="font-size:18px">Takip çalışmıyor</div>' +
    '<p class="soluk" style="margin:8px 0 16px">Oyun açık olmalı; önüne pencere gelebilir ama oyunu simge durumuna küçültme. İlk kullanımda bölgeleri masaüstü penceresindeki “Bölgeleri Ayarla” ile ayarla.</p>' +
    '<div style="display:flex;flex-wrap:wrap;gap:8px"><button type="button" class="dugme buyuk yesil" data-is="baslat">▶ Takibi başlat</button>' +
    '<button type="button" class="dugme buyuk bos" data-is="masaustu">Masaüstü penceresi</button>' +
    (D.son_rapor ? '<button type="button" class="dugme buyuk bos" data-is="rapor" data-id="' + esc(D.son_rapor) + '">Son raporu aç</button>' : '') + '</div></div>';
  return h;
}

function sorular(o) {
  let h = '';
  const or = o.ortak;
  if (or.soru) {
    h += '<div class="kart soru"><div class="kt">🤝 Partide ortak loot mu kasıyorsunuz?' + (or.slot ? ' · ' + esc(or.slot) : '') + '</div>' +
      '<div class="soluk" style="margin-top:4px">Evet dersen bu slotta düşen değerli eşyalar o an partideki kişilere eşit pay edilir (slotun başından beri düşenler dahil). Partide ' + or.kisiler.length + ' kişi: ' +
      esc(or.kisiler.map(k => k === or.sen ? k + ' (sen)' : k).join(', ')) + '</div>' +
      '<div class="dugmeler"><button type="button" class="dugme altin" data-is="ortak" data-v="1" data-b="1">Evet, ortak</button><button type="button" class="dugme bos" data-is="ortak" data-v="0" data-b="1">Hayır</button></div></div>';
  }
  const q = o.sorular[0];
  if (q) {
    const cok = o.sorular.length > 1 ? ' <span class="soluk" style="font-weight:400">(+' + (o.sorular.length - 1) + ' soru daha)</span>' : '';
    const kim = q.kim ? ' · ' + esc(q.kim) : '';
    h += '<div class="kart soru" data-soru="' + esc(q.ad) + '"><div class="kt">' + (q.tur === 'new' ? '🆕 ' + esc(q.ad) + ' — listede yok' : '💎 ' + esc(q.ad) + ' — fiyatı yok') + kim + cok + '</div>' +
      '<div class="soluk" style="margin-top:4px">' + (q.tur === 'new' ? 'Değerli mi? Fiyatını biliyorsan yaz (ör. 5m; boş da olur).' : 'Fiyatı olmadan ortak loot payı ve kazanç hesaplanamaz. Tanesinin fiyatını yaz (ör. 5m).') + '</div>' +
      '<div class="dugmeler"><input class="girdi" style="width:140px" name="sorufiyat" placeholder="fiyat (ör. 5m)" autocomplete="off">' +
      (q.tur === 'new' ? '<button type="button" class="dugme altin" data-is="cevap" data-v="valuable">★ Değerli</button><button type="button" class="dugme" data-is="cevap" data-v="normal">Normal</button><button type="button" class="dugme" data-is="cevap" data-v="junk">Değersiz</button>'
        : '<button type="button" class="dugme altin" data-is="cevap" data-v="price">Fiyatı yaz</button>') +
      '<button type="button" class="dugme bos" data-is="cevap" data-v="later">Sonra</button></div></div>';
  }
  return h;
}

function hedefKart(o) {
  const g = o.hedef.v, kaz = o.kazanc;
  if (!g) return '<div style="display:flex;align-items:center;gap:10px"><span class="soluk" style="font-size:13px">Oturum hedefi yok. Bir hedef belirlersen ilerleme ve kalan süre burada görünür.</span><div class="bosluk"></div><button type="button" class="bag" data-is="hedef">Hedef belirle</button></div>';
  const yuzde = Math.min(100, kaz / g * 100), tamam = kaz >= g;
  return '<div style="display:flex;flex-wrap:wrap;align-items:center;gap:8px 12px;margin-bottom:8px"><span class="kt">🎯 Oturum hedefi</span><div class="bosluk"></div>' +
    '<span class="soluk sayi" style="font-size:13px"><b style="color:var(--yazi);font-weight:600">' + fCoin(kaz) + '</b> / ' + fCoin(g) + (tlOran() ? ' <span>(' + tl(g).replace('≈ ', '') + ')</span>' : '') + ' · %' + Math.floor(yuzde) + ' · ' +
    (tamam ? '<b class="iyi">hedefe ulaşıldı</b>' : o.sure >= 300 && kaz > 0 ? 'bu hızla ~' + kalan((g - kaz) * o.sure / kaz) : 'süre hesabı için bekleniyor') + '</span>' +
    '<button type="button" class="bag" data-is="hedef">Değiştir</button></div><div class="ilerleme' + (tamam ? ' tamam' : '') + '"><i style="width:' + yuzde.toFixed(1) + '%"></i></div>';
}

function haplar(o, st) {
  const h = [], p = o.parti, e = o.envanter, g = o.genie;
  h.push(st.game ? hap('Bağlantı', 'OYUN KAPALI', 'kotu') : st.frozen ? hap('Bağlantı', 'OYUN DONDU', 'kotu') : hap('Bağlantı', st.dc ? 'KOPTU' : 'bağlı', st.dc ? 'kotu' : 'iyi'));
  h.push(hap('Karakter', esc(o.ana) + (st.dead ? ' · ÖLDÜ' : ''), st.dead ? 'kotu' : ''));
  if (p.solo && p.simdi != null) h.push(hap('Parti', 'solo', 'soluk'));
  else if (p.simdi == null) h.push(hap('Parti', 'okunuyor…', 'soluk'));
  else h.push(hap('Parti', p.simdi + (p.ref ? '/' + p.ref : '') + ' üye' + (p.kaynak === 'panel' ? ' (panelden)' : ''), st.party_low || Object.keys(p.takilan).length ? 'dikkat' : 'iyi', [o.ana].concat(p.adlar).join(' · ')));
  h.push(hap('Genie', g.durum === 'acik' ? 'açık' : g.durum === 'kapali' ? 'KAPALI · ' + g.dk + ' dk' : 'bilinmiyor', g.durum === 'acik' ? 'iyi' : g.durum === 'kapali' ? (g.uyari ? 'kotu' : 'dikkat') : 'soluk'));
  if (e.gorunur && e.toplam) h.push(hap('Envanter', e.dolu + '/' + e.toplam + (e.kalan_sn ? ' · ~' + kalan(e.kalan_sn) + ' içinde dolar' : ''), st.inv ? 'kotu' : ''));
  else h.push(hap('Envanter', e.okundu ? 'görünmüyor' : 'okunuyor…', 'soluk'));
  if (o.agirlik) h.push(hap('Ağırlık', '%' + Math.floor(100 * o.agirlik.simdi / o.agirlik.en_cok), st.weight ? 'kotu' : ''));
  if (o.can) h.push(hap('Can', '%' + Math.floor(100 * o.can[0] / o.can[1]) + (o.mana ? ' · mana %' + Math.floor(100 * o.mana[0] / o.mana[1]) : ''), st.self_mp ? 'dikkat' : ''));
  if (o.pot_masraf && o.altin.net != null) h.push(hap('Altın net', isaretli(o.altin.net), o.altin.net >= 0 ? 'iyi' : 'kotu'));
  if (o.son30.drop) h.push(hap('Son 30 dk', o.son30.drop + ' drop' + (o.sure >= 1800 ? ' · ~' + fCoin(o.son30.deger * 2) + '/sa' : ''), ''));
  if (o.slot) h.push(hap('Slot', esc(o.slot), ''));
  if (o.yakin.yabanci.length) h.push(hap('Yakında yabancı', esc(o.yakin.yabanci.join(', ')), 'dikkat'));
  const or = o.ortak;
  if (!or.soru && (or.acik || or.karar || or.parti)) {
    h.push('<span class="hap"><span class="et">Ortak loot</span><b class="' + (or.acik ? 'iyi' : 'soluk') + '">' + (or.acik ? 'AÇIK · ' + or.kisiler.length + ' kişi' : 'kapalı') + '</b>' +
      (or.n ? '<span class="soluk">· ' + or.n + ' drop · payın ' + fCoin(or.pay) + (or.net > 0 ? ' · alacak ' + fCoin(or.net) : or.net < 0 ? ' · borç ' + fCoin(-or.net) : '') + '</span>' : '') +
      (or.parti || or.acik ? '<button type="button" class="bag" data-is="ortak" data-v="' + (or.acik ? 0 : 1) + '" data-b="0">' + (or.acik ? 'Kapat' : 'Aç') + '</button>' : '') + '</span>');
  }
  return h.join('');
}

function saatlikGrafik(v) {
  const son = v.slice(-12), ilk = v.length - son.length, enb = Math.max.apply(null, son.concat([1]));
  if (!son.some(x => x > 0)) return '<div class="kt" style="margin-bottom:6px">Saatlik kazanç</div><div class="soluk" style="font-size:13px">Henüz kazanç yok.</div>';
  return '<div style="display:flex;align-items:baseline;gap:8px;margin-bottom:4px"><span class="kt">Saatlik kazanç</span><div class="bosluk"></div><span class="soluk" style="font-size:12.5px">en çok ' + fCoin(enb) + '</span></div>' +
    '<div class="cubuklar">' + son.map((x, i) => '<div class="c' + (i === son.length - 1 ? ' son' : '') + '" style="height:100%" title="' + (ilk + i + 1) + '. saat: ' + fCoin(x) + '"><i style="height:' + (100 * x / enb).toFixed(1) + '%"></i></div>').join('') + '</div>' +
    '<div class="eksen"><span>' + (ilk + 1) + '. sa</span><span>' + (son.length > 1 ? 'bu saat (' + v.length + '.)' : 'bu saat') + '</span></div>';
}

// ---------------------------------------------------------------- Drop'lar
let dropAra = '';
SAYFA.droplar = {
  kur(el) {
    el.innerHTML = '<div class="cubuk"><span id="d-kapsam"></span><input class="ara" id="d-ara" placeholder="Eşya ya da kişi ara…" autocomplete="off"><div class="bosluk"></div><span class="soluk" id="d-ozet" style="font-size:13px"></span></div><div id="d-liste"></div>';
    $('#d-ara').value = dropAra;
  },
  ciz() {
    if (!$('#d-liste')) return;
    yaz($('#d-kapsam'), secici('kapsam', kapsam, KAPSAM));
    const o = D.oturum;
    if (!o) { yaz($('#d-ozet'), ''); return yaz($('#d-liste'), '<div class="kart yok">Takip çalışmıyor. Droplar takip sürerken burada kişi kişi görünür.</div>'); }
    const q = dropAra.toLocaleLowerCase('tr');
    const ks = o.kisiler.filter(k => (!benim() || k.ben) && (k.adet || k.ben));
    let toplam = 0, adet = 0, h = '';
    for (const k of ks) {
      const rows = k.esya.filter(e => !q || e.ad.toLocaleLowerCase('tr').includes(q) || k.ad.toLocaleLowerCase('tr').includes(q));
      if (q && !rows.length) continue;
      toplam += k.deger; adet += k.adet;
      h += '<div class="kart bitisik kisi"><div class="kb"><div class="kt">' + esc(k.ad) + (k.ben ? ' <span class="soluk" style="font-weight:400;font-size:13px">(sen)</span>' : '') + '</div><span class="soluk" style="font-size:13px">' + k.adet + ' drop' + (k.coin ? ' · coin ' + fCoin(k.coin) : '') + '</span><div class="bosluk"></div><span class="deg">' + fCoin(k.deger) + '</span>' +
        (tlOran() && k.deger ? '<span class="cam" style="font-size:13px">' + tl(k.deger) + '</span>' : '') + '</div>' +
        (rows.length ? '<table class="tb"><tr><th>Eşya</th><th class="n">Adet</th><th class="n">Birim değer</th><th class="n">Toplam</th></tr>' + rows.map(e =>
          '<tr class="tik t-' + e.tur + '" data-is="esyasat" data-kim="' + esc(k.ad) + '" data-ad="' + esc(e.ad) + '"><td><span class="ad">' + esyaAdi(e.ad, e.tur, e.asil, e.sv) + '</span>' + (o.satis[e.ad] ? '<span class="et-k">satış fiyatı</span>' : '') + '</td><td class="n">' + e.adet +
          '</td><td class="n">' + (e.birim ? fCoin(e.birim) : '<span class="soluk">—</span>') + '</td><td class="n">' + (e.birim ? fCoin(e.birim * e.adet) : '<span class="soluk">—</span>') + '</td></tr>').join('') + '</table>'
          : '<div class="yok">Henüz eşya dropu yok.</div>') + '</div>';
    }
    yaz($('#d-ozet'), adet + ' drop · ' + fCoin(toplam) + (tlOran() && toplam ? ' · ' + tl(toplam) : '') + ' · satıra tıkla: + seviyesi, satış fiyatı, düzeltme');
    if (!ustunde($('#d-liste')) || !$('#d-liste').firstChild || dropAra !== SAYFA.droplar.cizilen) yaz($('#d-liste'), h || '<div class="kart yok">Aramaya uyan drop yok.</div>');
    SAYFA.droplar.cizilen = dropAra;
  }
};

// ---------------------------------------------------------------- Olaylar
let olaySuz = 'olay';
SAYFA.olaylar = {
  kur(el) { el.innerHTML = '<div class="cubuk"><span id="o-suz"></span><div class="bosluk"></div><button type="button" class="dugme kucuk bos" data-is="klasor" data-v="goruntuler">Görüntüler klasörü</button></div><div class="kart bitisik"><div id="o-liste"></div></div>'; },
  ciz() {
    if (!$('#o-liste')) return;
    yaz($('#o-suz'), secici('olaysuz', olaySuz, [['olay', 'Olaylar'], ['uyari', 'Yalnız uyarılar'], ['hepsi', 'Droplar dahil']]));
    const L = D.olaylar.filter(e => olaySuz === 'hepsi' || (olaySuz === 'olay' ? e[2] !== 'drop' : e[2] === 'alarm' || e[2] === 'warn' || e[2] === 'valuable'));
    yaz($('#o-liste'), L.length ? L.map(e => '<div class="olay ' + esc(e[2]) + '"><span class="z">' + saat(e[0]) + '</span><span class="m">' + esc(e[1]) + '</span></div>').join('')
      : '<div class="yok">Henüz olay yok.</div>');
  }
};

// ---------------------------------------------------------------- Eşyalar
let E = null, esyaSuz = 'hepsi', esyaAra = '';
const TUR_AD = { valuable: '★ Değerli', normal: 'Normal', junk: 'Değersiz' };
async function esyaCek() {
  try { E = await al('/api/esyalar'); } catch (e) { E = E || { esyalar: [], pazar: {} }; }
  if (yol === 'esyalar') SAYFA.esyalar.ciz();
}
const pazarYazi = m => !m ? '<span class="soluk">—</span>' : m.elle ? fCoin(m.s) + ' <span class="soluk">(elle)</span>' : [m.s ? 'S ' + fCoin(m.s) : '', m.a ? 'A ' + fCoin(m.a) : ''].filter(Boolean).join(' · ') + (m.ek ? ' <span class="soluk">(' + esc(m.ek) + ')</span>' : '');
SAYFA.esyalar = {
  kur(el) {
    el.innerHTML = '<div class="cubuk"><span id="e-suz"></span><input class="ara" id="e-ara" placeholder="Eşya ara…" autocomplete="off"><div class="bosluk"></div>' +
      '<button type="button" class="dugme kucuk bos" data-is="pazar">↻ Pazardan şimdi çek</button><button type="button" class="dugme kucuk altin" data-is="esya" data-ad="">+ Yeni eşya</button></div>' +
      '<div class="soluk" id="e-pazar" style="font-size:13px;margin-bottom:10px"></div><div class="kart bitisik"><div id="e-liste"></div></div>';
    $('#e-ara').value = esyaAra;
    esyaCek();
  },
  ciz() {
    if (!$('#e-liste') || !E) return;
    const say = { hepsi: E.esyalar.length, valuable: 0, normal: 0, junk: 0 };
    E.esyalar.forEach(x => { say[x.tur]++; });
    yaz($('#e-suz'), secici('esyasuz', esyaSuz, [['hepsi', 'Hepsi ' + say.hepsi], ['valuable', 'Değerli ' + say.valuable], ['normal', 'Normal ' + say.normal], ['junk', 'Değersiz ' + say.junk]]));
    const p = E.pazar || {};
    yaz($('#e-pazar'), !p.acik ? 'Pazar fiyatı kapalı ya da sunucu yazılmadı (masaüstü penceresi: Ayarlar → Karakter durumu).'
      : 'Pazar (' + esc(p.sunucu) + ')' + (p.mesgul ? ': çekiliyor…' : p.t ? ' · son çekim ' + gunSaat(p.t) : ': henüz çekilmedi') + ' · S = en düşük satış, A = en yüksek alış · yalnız ★ Değerli eşyalar pazardan çekilir');
    const q = esyaAra.toLocaleLowerCase('tr');
    const L = E.esyalar.filter(x => (esyaSuz === 'hepsi' || x.tur === esyaSuz) && (!q || x.ad.toLocaleLowerCase('tr').includes(q)));
    yaz($('#e-liste'), L.length ? '<table class="tb"><tr><th>Eşya</th><th>Tür</th><th>Kazanç</th><th class="n">Listedeki fiyat</th><th>+ Seviyeler</th><th>Pazar</th></tr>' + L.map(x => {
      const sv = Object.keys(x.seviye).map(k => '+' + esc(k) + ' ' + (x.pazar_sv[k] && (x.pazar_sv[k].s || x.pazar_sv[k].a) ? fCoin(x.pazar_sv[k].s || x.pazar_sv[k].a) + ' <span class="soluk">(pazar)</span>' : x.seviye[k] ? fCoin(x.seviye[k]) : '<span class="soluk">?</span>')).join(' · ');
      return '<tr class="tik t-' + (x.tur === 'valuable' ? 'valuable' : x.haric || x.tur === 'junk' ? 'noearn' : 'normal') + '" data-is="esya" data-ad="' + esc(x.ad) + '"><td><span class="ad">' + esc(x.ad) + '</span>' + (x.dusen === 0 ? '<span class="et-k" title="işaretlenmemiş drop +0 sayılır">+0 düşer</span>' : '') + '</td><td>' + TUR_AD[x.tur] +
        '</td><td>' + (x.tur === 'junk' ? '<span class="soluk">—</span>' : x.haric ? '<span class="soluk">✗ dahil değil</span>' : '✓ dahil') + '</td><td class="n">' + (x.fiyat ? fCoin(x.fiyat) : '<span class="soluk">—</span>') + '</td><td>' + (sv || '<span class="soluk">—</span>') + '</td><td>' + pazarYazi(x.pazar) + '</td></tr>';
    }).join('') + '</table>' : '<div class="yok">Aramaya uyan eşya yok.</div>');
  }
};

// ---------------------------------------------------------------- Geçmiş
let G = null, gDonem = '7', gSecili = null, gAyrinti = null;
async function gecmisCek() {
  try { G = await al('/api/gecmis'); } catch (e) { G = G || { oturumlar: [], tl: null }; }
  if (yol === 'gecmis') SAYFA.gecmis.ciz();
}
async function ayrintiCek(id) {
  gSecili = id; gAyrinti = null;
  SAYFA.gecmis.ciz();
  try { const a = await al('/api/oturum?id=' + encodeURIComponent(id)); if (gSecili === id) gAyrinti = a; } catch (e) { if (gSecili === id) gAyrinti = { satirlar: [], hata: true }; }
  if (yol === 'gecmis') SAYFA.gecmis.ciz();
}
SAYFA.gecmis = {
  kur(el) {
    el.innerHTML = '<div class="cubuk"><span id="g-donem"></span><div class="bosluk"></div><span class="soluk" id="g-ozet" style="font-size:13px"></span><button type="button" class="dugme kucuk bos" data-is="klasor" data-v="raporlar">Raporlar klasörü</button></div>' +
      '<div class="iki"><div class="kart bitisik"><div id="g-liste" style="max-height:calc(100vh - 250px);overflow:auto"></div></div><div class="kart" id="g-ayrinti"></div></div>';
    gecmisCek();
  },
  ciz() {
    if (!$('#g-liste') || !G) return;
    yaz($('#g-donem'), secici('gdonem', gDonem, [['1', 'Bugün'], ['7', 'Son 7 gün'], ['30', 'Son 30 gün'], ['hepsi', 'Tümü']]));
    const simdi = Date.now() / 1000, bugun = new Date(); bugun.setHours(0, 0, 0, 0);
    const sinir = gDonem === 'hepsi' ? 0 : gDonem === '1' ? bugun.getTime() / 1000 : simdi - Number(gDonem) * 86400;
    const L = G.oturumlar.filter(s => (s.bas || 0) >= sinir);
    const top = L.reduce((a, s) => ({ sure: a.sure + s.sure, kazanc: a.kazanc + s.kazanc, pot: a.pot + s.pot, net: a.net + s.net, mob: a.mob + s.mob }), { sure: 0, kazanc: 0, pot: 0, net: 0, mob: 0 });
    yaz($('#g-ozet'), L.length ? L.length + ' oturum · ' + hms(top.sure) + ' · net ' + isaretli(top.net) + (top.sure ? ' (saatte ' + isaretli(top.net * 3600 / top.sure) + ')' : '') + (G.tl ? ' · ≈ ' + fTL(top.net * G.tl) + ' ₺' : '') : '');
    yaz($('#g-liste'), L.length ? '<table class="tb"><tr><th>Tarih</th><th>Spot</th><th class="n">Süre</th><th class="n">Kazanç</th><th class="n">Pot</th><th class="n">Net</th><th class="n">Saatte</th>' + (G.tl ? '<th class="n">TL</th>' : '') + '</tr>' +
      L.map(s => '<tr class="tik' + (s.id === gSecili ? ' secili' : '') + '" data-is="oturum" data-id="' + esc(s.id) + '"><td class="sayi">' + gunSaat(s.bas) + '</td><td>' + (esc(s.spot) || '<span class="soluk">(adsız)</span>') + '</td><td class="n">' + hms(s.sure) + '</td><td class="n">' + fCoin(s.kazanc) +
        '</td><td class="n">' + (s.pot ? '−' + fCoin(s.pot) : '<span class="soluk">—</span>') + '</td><td class="n ' + (s.net >= 0 ? 'iyi' : 'kotu') + '">' + isaretli(s.net) + '</td><td class="n">' + fCoin(s.net * 3600 / Math.max(1, s.sure)) + '</td>' +
        (G.tl ? '<td class="n cam">' + fTL(s.net * G.tl) + '</td>' : '') + '</tr>').join('') +
      '<tr class="toplam"><td>Toplam</td><td>' + L.length + ' oturum</td><td class="n">' + hms(top.sure) + '</td><td class="n">' + fCoin(top.kazanc) + '</td><td class="n">' + (top.pot ? '−' + fCoin(top.pot) : '—') + '</td><td class="n">' + isaretli(top.net) + '</td><td class="n">' +
      (top.sure ? fCoin(top.net * 3600 / top.sure) : '—') + '</td>' + (G.tl ? '<td class="n cam">' + fTL(top.net * G.tl) + '</td>' : '') + '</tr></table>'
      : '<div class="yok">Bu dönemde kayıtlı takip yok.</div>');
    const a = gAyrinti;
    yaz($('#g-ayrinti'), !gSecili ? '<div class="soluk">Bir oturum seç: droplar, en değerli eşyalar, potlar ve olaylar burada görünür.</div>'
      : !a ? '<div class="soluk">Yükleniyor…</div>' : a.hata ? '<div class="soluk">Oturum okunamadı.</div>'
      : '<div class="ayrinti">' + a.satirlar.map(r => r.p.length ? '<div class="r ' + esc(r.d) + '">' + r.p.map(p => '<span class="e-' + esc(p[1] || 'x') + '">' + esc(p[0]) + '</span>').join('') + '</div>' : '<div style="height:8px"></div>').join('') + '</div>' +
        (a.rapor ? '<div style="margin-top:14px"><button type="button" class="dugme" data-is="rapor" data-id="' + esc(a.id) + '">Raporu aç</button></div>' : ''));
  }
};

// ---------------------------------------------------------------- Ayarlar
SAYFA.ayarlar = {
  kur(el) {
    el.innerHTML = '<div style="max-width:720px;display:flex;flex-direction:column;gap:12px">' +
      '<div class="kart"><div class="kt" style="margin-bottom:10px">Fiyat ve hedef</div><div id="a-fiyat"></div></div>' +
      '<div class="kart"><div class="kt" style="margin-bottom:6px">Masaüstü penceresi</div><p class="soluk" style="margin:0 0 12px">Bölgeleri ayarla, Test Et, Telegram, uyarı eşikleri ve diğer ayarların tamamı masaüstü penceresinde. Web arayüzü aynı takibi gösterir; ikisi birlikte açık kalabilir.</p>' +
      '<div style="display:flex;flex-wrap:wrap;gap:8px"><button type="button" class="dugme" data-is="masaustu">Masaüstü penceresini öne getir</button><button type="button" class="dugme bos" data-is="klasor" data-v="raporlar">Raporlar klasörü</button><button type="button" class="dugme bos" data-is="klasor" data-v="goruntuler">Görüntüler klasörü</button></div></div>' +
      '<div class="kart"><div class="kt" style="margin-bottom:6px">Bu sayfa hakkında</div><p class="soluk" style="margin:0">Sayfa yalnız bu bilgisayardan açılır (127.0.0.1) ve program her açıldığında yeni bir anahtar üretir; başka cihazlar ya da siteler erişemez. Program kapanınca sayfa da çalışmaz.</p></div></div>';
  },
  ciz() {
    if (!$('#a-fiyat')) return;
    yaz($('#a-fiyat'), '<div class="liste"><div class="l"><span>Oturum hedefi <span class="soluk">· kazancın bu tutara ulaşınca bir kez haber verilir</span></span><span>' + (D.hedef ? fCoin(D.hedef) : '<span class="soluk">yok</span>') + ' &nbsp;<button type="button" class="bag" data-is="hedef">Değiştir</button></span></div>' +
      '<div class="l"><span>1 GB kaç TL <span class="soluk">· coin tutarlarının TL karşılığı için (elle girilir)</span></span><span>' + (D.gb_tl ? esc(D.gb_tl) + ' ₺' : '<span class="soluk">girilmedi</span>') + ' &nbsp;<button type="button" class="bag" data-is="gb">Değiştir</button></span></div>' +
      '<div class="l"><span>Uyarı sesi <span class="soluk">· ses masaüstü programından çıkar</span></span><span>' + (D.sessiz ? '<span class="soluk">kapalı</span>' : 'açık') + ' &nbsp;<button type="button" class="bag" data-is="ses">' + (D.sessiz ? 'Aç' : 'Kapat') + '</button></span></div></div>');
  }
};

// ------------------------------------------------------------------ pencereler
function hedefPencere() {
  pencereAc('<div class="pb"><div class="kt">Oturum hedefi</div></div><div class="pi"><label class="alan"><span>Hedef (coin)</span><input name="hedef" value="' + (D.hedef ? esc(fCoin(D.hedef).replace(' ', '').toLowerCase()) : '') +
    '" placeholder="ör. 20m, 1.5m, 800k" autocomplete="off"><small>Bu takipte ulaşmak istediğin kazanç. Ulaşınca bir kez haber verilir (olaylar + Telegram). Boş = hedef yok.</small></label><div class="hata"></div></div>' +
    '<div class="pa"><button type="button" class="dugme altin" data-is="hedef_kaydet">Kaydet</button><button type="button" class="dugme bos" data-is="kapat">Vazgeç</button></div>');
}
function gbPencere() {
  pencereAc('<div class="pb"><div class="kt">1 GB kaç TL?</div></div><div class="pi"><label class="alan"><span>GB fiyatı (TL)</span><input name="gb" value="' + esc(D.gb_tl || '') +
    '" placeholder="ör. 380 ya da 380,50" autocomplete="off"><small>Coin tutarlarının TL karşılığı bununla hesaplanır (1 GB = ' + fCoin(D.gb_coin) + ' coin). Pazar servisi GB’nin TL fiyatını vermez; elle girilir. Boş = TL gösterilmez.</small></label><div class="hata"></div></div>' +
    '<div class="pa"><button type="button" class="dugme altin" data-is="gb_kaydet">Kaydet</button><button type="button" class="dugme bos" data-is="kapat">Vazgeç</button></div>');
}
let SECILI = null;            // açık drop penceresindeki drop: {t, kim, etiket, birim, tur, asil, sv}
function dropPencere(d) {
  SECILI = d;
  const o = D.oturum, ad = d.asil || d.etiket;
  let h = '<div class="pb"><div><div class="kt">' + esyaAdi(d.etiket, d.tur, d.asil, d.sv) + '</div><div class="soluk" style="font-size:13px">' + esc(d.kim) + (d.t ? ' · ' + saat(d.t) + ' (' + once(d.t) + ' önce)' : ' · son drop') +
    ' · ' + (d.birim ? 'tanesi ' + fCoin(d.birim) + (tlOran() ? ' (' + tl(d.birim) + ')' : '') : 'fiyatı yok') + '</div></div></div><div class="pi">';
  if (d.asil) {
    h += '<h4>+ seviyesi</h4><div class="soluk" style="font-size:13px;margin-bottom:8px">Oyunun mesajında seviye yazmaz; drop varsayılan seviyede sayılır. Farklı düştüyse seviyesine bas: kazanç o seviyenin fiyatıyla hesaplanır.</div><div class="svd">';
    for (let i = 0; i <= 10; i++) h += '<button type="button" data-is="seviye" data-v="' + i + '" class="' + (i === d.sv ? 'acik' : '') + '">+' + i + '</button>';
    h += '</div>';
  } else h += '<div class="soluk" style="font-size:13px">Bu ad eşya listesinde yok: + seviyesi işaretlemek için önce Eşyalar sayfasından listeye ekle.</div>';
  h += '<h4>Satış fiyatı</h4><div class="satir"><input class="girdi" name="satis" placeholder="tanesi (ör. 12m)" value="' + (o && o.satis[d.etiket] ? esc(fCoin(o.satis[d.etiket]).replace(' ', '').toLowerCase()) : '') + '" autocomplete="off">' +
    '<button type="button" class="dugme" data-is="satis_kaydet">Kaydet</button>' + (o && o.satis[d.etiket] ? '<button type="button" class="dugme bos" data-is="satis_sil">Kaldır</button>' : '') + '</div>' +
    '<div class="soluk" style="font-size:12.5px;margin-top:4px">Sattıysan gerçek fiyatı yaz: bu takipte ' + esc(d.etiket) + ' için kazanç, ortak loot payı ve rapor bu fiyatla.</div>' +
    '<h4>Yanlış okundu</h4><div class="satir"><input class="girdi" name="hedefesya" list="esyaadlari" placeholder="aslında… (doğru eşyanın adı)" autocomplete="off"><button type="button" class="dugme" data-is="duzelt">Düzelt</button></div>' +
    '<datalist id="esyaadlari">' + (E ? E.esyalar.filter(x => x.tur !== 'junk').map(x => '<option value="' + esc(x.ad) + '">').join('') : '') + '</datalist>' +
    '<div class="hata"></div></div><div class="pa"><button type="button" class="dugme bos" data-is="kapat">Kapat</button>' + (d.asil ? '<button type="button" class="dugme bos" data-is="esya" data-ad="' + esc(ad) + '">Eşyayı düzenle</button>' : '') + '</div>';
  pencereAc(h, () => { SECILI = null; });
  if (!E) esyaCek();
}
function esyaPencere(ad) {
  const x = (E && E.esyalar.find(e => e.ad === ad)) || null;
  const sv = x ? Object.keys(x.seviye).map(k => x.seviye[k] ? k + '=' + fCoin(x.seviye[k]).replace(' ', '').toLowerCase() : k).join(', ') : '';
  const sec = (ad2, deger, sec2) => '<select name="' + ad2 + '">' + sec2.map(([k, t]) => '<option value="' + k + '"' + (String(deger) === String(k) ? ' selected' : '') + '>' + esc(t) + '</option>').join('') + '</select>';
  let pz = '';
  if (x && x.pazar) pz = 'Pazar: ' + pazarYazi(x.pazar);
  if (x) Object.keys(x.seviye).forEach(k => { if (x.pazar_sv[k]) pz += (pz ? ' · ' : 'Pazar: ') + '+' + esc(k) + ' ' + pazarYazi(x.pazar_sv[k]); });
  pencereAc('<div class="pb"><div class="kt">' + (x ? 'Eşyayı düzenle' : 'Yeni eşya') + '</div></div><div class="pi"><input type="hidden" name="eski" value="' + esc(x ? x.ad : '') + '">' +
    '<label class="alan"><span>Eşya adı</span><input name="ad" value="' + esc(x ? x.ad : ad || '') + '" autocomplete="off"></label>' +
    '<label class="alan"><span>Birim fiyat</span><input name="fiyat" value="' + (x && x.fiyat ? x.fiyat : '') + '" placeholder="50000 · 50k · 1.5m · 1m 350k" autocomplete="off">' + (pz ? '<small class="cam">' + pz + '</small>' : '') + '</label>' +
    '<div style="display:grid;grid-template-columns:1fr 1fr;gap:12px"><label class="alan"><span>Tür</span>' + sec('tur', x ? x.tur : 'normal', [['normal', 'Normal'], ['valuable', '★ Değerli'], ['junk', 'Değersiz']]) + '</label>' +
    '<label class="alan"><span>Kazanca</span>' + sec('haric', x && x.haric ? '1' : '0', [['0', '✓ Dahil'], ['1', '✗ Dahil değil']]) + '</label></div>' +
    '<div style="display:grid;grid-template-columns:1.6fr 1fr;gap:12px"><label class="alan"><span>+ seviye fiyatları</span><input name="seviye" value="' + esc(sv) + '" placeholder="ör. 5=27m, 7=120m" autocomplete="off"></label>' +
    '<label class="alan"><span>Düşen seviye</span>' + sec('dusen', x ? x.dusen : 1, [['1', '+1 (silah / zırh)'], ['0', '+0 (takı)']]) + '</label></div>' +
    '<div class="soluk" style="font-size:12.5px">★ Değerli: ayrı ses + ekran görüntüsü + Telegram, fiyatı pazardan çekilir. Değersiz: listede ve raporda görünmez. Dahil değil: sayılır ama kazanca katılmaz.</div><div class="hata"></div></div>' +
    '<div class="pa"><button type="button" class="dugme altin" data-is="esya_kaydet">Kaydet</button><button type="button" class="dugme bos" data-is="kapat">Vazgeç</button><div class="bosluk"></div>' + (x ? '<button type="button" class="dugme kirmizi" data-is="esya_sil">Sil</button>' : '') + '</div>');
}
function durdurPencere() {
  pencereAc('<div class="pb"><div class="kt">Takip durdurulsun mu?</div></div><div class="pi"><p class="soluk" style="margin:0">Rapor yazılır ve oturum Geçmiş’e eklenir. Yalnızca ara vereceksen “Duraklat”ı kullan: oturum sürer, süre sayılmaz.</p></div>' +
    '<div class="pa"><button type="button" class="dugme kirmizi" data-is="durdur_evet">■ Durdur ve rapor al</button><button type="button" class="dugme bos" data-is="kapat">Vazgeç</button></div>');
}
const raporAc = id => window.open('/api/rapor?id=' + encodeURIComponent(id) + '&k=' + encodeURIComponent(KEY), '_blank', 'noopener');

// ------------------------------------------------------------------ işler (tıklamalar)
let mesgul = false;
async function tekSefer(f) { if (mesgul) return; mesgul = true; try { await f(); } finally { mesgul = false; } }
const ISLER = {
  kapat: () => pencereKapat(),
  kapsam: el => { kapsam = el.dataset.v; AKIS = []; ciz(); },
  akissuz: el => { akisSuz = el.dataset.v; AKIS = []; ciz(); },
  olaysuz: el => { olaySuz = el.dataset.v; ciz(); },
  esyasuz: el => { esyaSuz = el.dataset.v; ciz(); },
  gdonem: el => { gDonem = el.dataset.v; ciz(); },
  baslat: () => tekSefer(async () => { bildir('Takip başlatılıyor…'); const j = await yap('baslat'); if (j && !j.ok) bildir(j.mesaj || 'Takip başlatılamadı (ayrıntı: Olaylar).', 'hata'); }),
  devam: () => tekSefer(async () => { bildir('Takip sürdürülüyor…'); const j = await yap('devam'); if (j && !j.ok) bildir(j.mesaj || 'Takip başlatılamadı (ayrıntı: Olaylar).', 'hata'); }),
  devam_bitir: () => tekSefer(async () => { const j = await yap('devam_bitir'); if (j) bildir(j.ok ? 'Yarım kalan takip raporlandı.' : 'Raporlanamadı (ayrıntı: Olaylar).', j.ok ? 'iyi' : 'hata'); if (j && j.rapor) raporAc(j.rapor); }),
  duraklat: () => yap('duraklat'),
  tur: () => yap('tur', null, 'Yeni tur başladı'),
  tur_geri: () => yap('tur_geri', null, 'Yeni tur geri alındı'),
  durdur: () => durdurPencere(),
  durdur_evet: () => tekSefer(async () => { pencereKapat(); bildir('Takip durduruluyor, rapor yazılıyor…'); const j = await yap('durdur'); if (j && j.rapor) { bildir('Rapor hazır.', 'iyi'); raporAc(j.rapor); } else if (j) bildir('Takip durdu (kısa takipte rapor oluşmaz).'); }),
  uyari_kapat: () => yap('uyari_kapat'),
  ses: () => yap('ses'),
  masaustu: () => yap('pencere', null, 'Masaüstü penceresi öne getirildi'),
  klasor: el => yap('klasor', { ne: el.dataset.v }),
  pazar: () => yap('pazar', null, 'Pazar fiyatları çekiliyor… (birkaç dakika sürebilir)').then(() => setTimeout(esyaCek, 4000)),
  rapor: el => raporAc(el.dataset.id),
  hedef: () => hedefPencere(),
  gb: () => gbPencere(),
  hedef_kaydet: async () => { try { await komut('hedef', { v: pDeger('hedef') || '0' }); pencereKapat(); cek(); } catch (e) { pHata(e.message); } },
  gb_kaydet: async () => { try { await komut('gb', { v: pDeger('gb') }); pencereKapat(); cek(); } catch (e) { pHata(e.message); } },
  ortak: el => yap('ortak', { acik: el.dataset.v === '1', bastan: el.dataset.b === '1' }),
  cevap: async el => {
    const kart = el.closest('[data-soru]'), fiyat = $('[name=sorufiyat]', kart).value.trim();
    const j = await yap('esya_cevap', { ad: kart.dataset.soru, tur: el.dataset.v, fiyat });
    if (j && j.mesaj) bildir(j.mesaj, 'iyi');
    if (j) E = null;
  },
  drop: el => { const d = AKIS[Number(el.dataset.i)]; if (d) dropPencere({ t: d[0], kim: d[1], etiket: d[2], birim: d[3], tur: d[4], asil: d[5], sv: d[6] }); },
  esyasat: el => {
    const o = D.oturum; if (!o) return;
    const kim = el.dataset.kim, ad = el.dataset.ad, d = o.droplar.find(x => x[1] === kim && x[2] === ad);
    const k = o.kisiler.find(x => x.ad === kim), e = k && k.esya.find(x => x.ad === ad);
    if (d) dropPencere({ t: d[0], kim, etiket: ad, birim: d[3], tur: d[4], asil: d[5], sv: d[6] });
    else if (e) dropPencere({ t: null, kim, etiket: ad, birim: e.birim, tur: e.tur, asil: e.asil, sv: e.sv });
  },
  seviye: async el => {
    const d = SECILI; if (!d) return;
    try {
      const j = await komut('seviye', { kim: d.kim, ad: d.etiket, sv: Number(el.dataset.v), t: d.t });
      pencereKapat(); bildir('+ seviyesi işaretlendi: ' + j.ad, 'iyi'); E = null; cek();
    } catch (e) { pHata(e.message); }
  },
  satis_kaydet: async () => { const d = SECILI; if (!d) return; try { await komut('satis', { ad: d.etiket, v: pDeger('satis') }); pencereKapat(); bildir('Satış fiyatı kaydedildi', 'iyi'); cek(); } catch (e) { pHata(e.message); } },
  satis_sil: async () => { const d = SECILI; if (!d) return; try { await komut('satis', { ad: d.etiket, v: 0 }); pencereKapat(); bildir('Satış fiyatı kaldırıldı'); cek(); } catch (e) { pHata(e.message); } },
  duzelt: async () => { const d = SECILI; if (!d) return; try { await komut('duzelt', { kim: d.kim, ad: d.etiket, hedef: pDeger('hedefesya'), adet: 1 }); pencereKapat(); bildir('Drop düzeltildi', 'iyi'); cek(); } catch (e) { pHata(e.message); } },
  esya: async el => { if (!E) await esyaCek(); esyaPencere(el.dataset.ad || ''); },
  esya_kaydet: async () => {
    try {
      await komut('esya_kaydet', { ad: pDeger('ad'), eski: pDeger('eski'), fiyat: pDeger('fiyat'), tur: pDeger('tur'), haric: pDeger('haric') === '1', seviye: pDeger('seviye'), dusen: Number(pDeger('dusen')) });
      pencereKapat(); bildir('Eşya kaydedildi', 'iyi'); esyaCek(); cek();
    } catch (e) { pHata(e.message); }
  },
  esya_sil: async () => { try { await komut('esya_sil', { ad: pDeger('eski') }); pencereKapat(); bildir('Eşya silindi'); esyaCek(); cek(); } catch (e) { pHata(e.message); } },
  oturum: el => ayrintiCek(el.dataset.id)
};
document.addEventListener('click', e => {
  if (e.target.id === 'pencere') return pencereKapat();
  const el = e.target.closest('[data-is]');
  if (!el || el.disabled) return;
  const f = ISLER[el.dataset.is];
  if (f) { e.preventDefault(); f(el, e); }
});
document.addEventListener('keydown', e => {
  if (e.key === 'Escape') return pencereKapat();
  if (e.key !== 'Enter' || e.target.tagName !== 'INPUT') return;
  const p = $('#pencere');
  if (!p.hidden && p.contains(e.target)) {            // pencerede Enter: alanın yanındaki düğme, yoksa ilk altın düğme
    const b = $('button[data-is]', e.target.closest('.satir') || document.createElement('div')) || $('.pa .dugme.altin', p);
    if (b) b.click();
  } else if (e.target.name === 'sorufiyat') { const b = $('.dugme.altin', e.target.closest('[data-soru]')); if (b) b.click(); }
  else if (e.target.id === 'spot') e.target.blur();
});
document.addEventListener('input', e => {
  if (e.target.id === 'd-ara') { dropAra = e.target.value; ciz(); }
  else if (e.target.id === 'e-ara') { esyaAra = e.target.value; ciz(); }
});
$('#spot').addEventListener('change', e => yap('spot', { ad: e.target.value.trim() }));

// ------------------------------------------------------------------ çizim
function ustCiz() {
  const o = D.oturum;
  yaz($('#surum'), 'v' + esc(D.surum));
  const sp = $('#spot');
  if (document.activeElement !== sp && sp.value !== D.spot) sp.value = D.spot;
  const d = !D.calisiyor ? ['Hazır', 'var(--silik)', ''] : o.duraklatildi ? ['Duraklatıldı', 'var(--kehribar)', ''] : o.aktif.length ? ['Uyarı', 'var(--kirmizi)', ' canli'] : ['Çalışıyor', 'var(--yesil)', ' canli'];
  yaz($('#ustdurum'), '<span class="nokta' + d[2] + '" style="background:' + d[1] + '"></span><span>' + d[0] + (D.calisiyor ? ' · <span class="sayi" style="color:var(--yazi)">' + hms(D.saat) + '</span>' : '') + '</span>');
  const ses = $('#d-ses');
  ses.classList.toggle('acik', !D.sessiz);
  ses.title = D.sessiz ? 'Uyarı sesi kapalı (aç)' : 'Uyarı sesi açık (kapat)';
  yaz(ses, D.sessiz ? '<svg width="18" height="18" viewBox="0 0 18 18" aria-hidden="true"><path d="M3 7 H6 L10 3.5 V14.5 L6 11 H3 Z M13 6.5 L16.5 11 M16.5 6.5 L13 11" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linejoin="round" stroke-linecap="round"/></svg>'
    : '<svg width="18" height="18" viewBox="0 0 18 18" aria-hidden="true"><path d="M3 7 H6 L10 3.5 V14.5 L6 11 H3 Z M12.5 6.5 C13.8 7.7 13.8 10.3 12.5 11.5 M14.5 4.5 C17 7 17 11 14.5 13.5" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linejoin="round" stroke-linecap="round"/></svg>');
  // uyarı şeridi
  const u = D.uyari;
  let h = '';
  if (u && !u.kapandi) {
    const cls = u.tur === 'valuable' ? 'degerli' : u.suruyor ? 'alarm' : 'gecmis';
    h = '<div class="ban ' + cls + '"><span class="et">' + (u.tur === 'valuable' ? '💎 Değerli drop' : u.suruyor ? '⚠ Uyarı' : 'Son uyarı (şu an normal)') + '</span><span class="sayi">' + esc(u.saat || '') + '</span><span style="font-weight:600">' + esc(u.metin || '') + '</span><div class="bosluk"></div><button type="button" class="dugme kucuk bos" data-is="uyari_kapat">Kapat</button></div>';
  }
  yaz($('#serit'), h);
  document.body.classList.toggle('alarm', !!(u && !u.kapandi && u.tur !== 'valuable' && u.suruyor));
  document.title = (u && !u.kapandi && u.suruyor ? '⚠ ' : '') + 'KO Takip' + (D.calisiyor ? ' · ' + hms(D.saat) : '');
  // sekmeler
  const soru = o ? o.sorular.length + (o.ortak.soru ? 1 : 0) : (D.devam ? 1 : 0);
  yaz($('#sekmeler'), SEKMELER.map(([k, t]) => '<a href="#/' + k + '" class="' + (k === yol ? 'acik' : '') + '">' + esc(t) + (k === 'canli' && soru && yol !== 'canli' ? '<span class="rozet">' + soru + '</span>' : '') + '</a>').join(''));
  // alt çubuk
  let alt = '<span>yalnız bu bilgisayar · 127.0.0.1</span>';
  if (o) {
    alt += '<span>kaynak: ' + esc(o.okuma.kaynak) + ' · ' + o.okuma.ms + ' ms' + (o.okuma.hata ? ' · hata ' + o.okuma.hata : '') + '</span>';
    if (o.okuma.uyari) alt += '<span class="dikkat">' + esc(o.okuma.uyari) + '</span>';
    if (o.droplar.length) alt += '<span class="son">son drop: ' + esc(o.droplar[0][1]) + ' → ' + esc(o.droplar[0][2]) + ' · ' + once(o.droplar[0][0]) + ' önce</span>';
  }
  yaz($('#alt'), alt);
}
function ciz() {
  if (!D) return;
  try { ustCiz(); (SAYFA[yol] || SAYFA.canli).ciz(); } catch (e) { console.error(e); }
}
function kopukCiz() {
  yaz($('#serit'), '<div class="ban kopuk"><span class="et">Bağlantı yok</span><span>' + (yetkisiz
    ? 'Bu sayfanın anahtarı geçersiz (program yeniden açılmış olabilir). Programdaki “Web” düğmesine yeniden bas.'
    : 'Programa ulaşılamıyor: KO Takip kapanmış olabilir. Açılınca sayfa kendiliğinden yenilenir.') + '</span></div>');
  document.body.classList.remove('alarm');
}

// ------------------------------------------------------------------ döngü, yol
let cekiliyor = false, zamanlayici = null;
async function cek() {
  if (cekiliyor) return;
  cekiliyor = true;
  try {
    D = await al('/api/durum');
    bagli = true; yetkisiz = false;
    ciz();
  } catch (e) {
    bagli = false; yetkisiz = e.status === 403;
    kopukCiz();
  } finally {
    cekiliyor = false;
    clearTimeout(zamanlayici);
    zamanlayici = setTimeout(cek, !bagli ? 4000 : document.hidden ? 5000 : 1000);
  }
}
function yolAyarla() {
  const r = (location.hash || '').replace(/^#\/?/, '');
  yol = SAYFA[r] ? r : 'canli';
  SAYFA[yol].kur($('#sayfa'));
  $('#sayfa').scrollTop = 0;
  ciz();
}
window.addEventListener('hashchange', yolAyarla);
document.addEventListener('visibilitychange', () => { if (!document.hidden) cek(); });
yolAyarla();
cek();
})();
