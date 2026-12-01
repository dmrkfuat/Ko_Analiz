# -*- coding: utf-8 -*-
"""Ayarlar sekmesi, Test Et penceresi ve Bölgeleri Ayarla (bölge çizme) akışı."""
import datetime, re, threading, traceback

import tkinter as tk
from tkinter import messagebox, ttk

from PIL import Image, ImageTk

import bolge_bul
import capture
import core
import itemdb
import tracker
import ui
from arayuz.ortak import REGION_STEPS, BG, FG, PANEL, MUTED, GREEN, AMBER, PURPLE, CAPTURE_MODES
from ortam import CFG_PATH, log_error, save_cfg_file, set_autostart
from okuma import grab_game


class AyarlarSekmesi(object):
    """App'in Ayarlar / Test Et / Bölgeleri Ayarla metotları."""

    # --- Ayarlar
    def _build_settings(self):
        outer = self._tab("Ayarlar")
        bottom = tk.Frame(outer, bg=ui.BAR)
        bottom.pack(side="bottom", fill="x")
        ui.Btn(bottom, "💾  Ayarları kaydet", self._settings_save, kind="green", big=True).pack(side="right", padx=16, pady=8)
        self.lbl_set = tk.Label(bottom, text="Uyarı ayarları takip sürerken hemen geçerli olur; karakter, parti sayısı, "
                                             "görüntü kaynağı ve hız bir sonraki Başlat'ta.", bg=ui.BAR, fg=MUTED, font=ui.font(9))
        self.lbl_set.pack(side="left", padx=16)
        cv = tk.Canvas(outer, bg=BG, highlightthickness=0)
        sb = ttk.Scrollbar(outer, orient="vertical", command=cv.yview)
        inner = tk.Frame(cv, bg=BG)
        inner.bind("<Configure>", lambda e: cv.configure(scrollregion=cv.bbox("all")))
        win = cv.create_window((0, 0), window=inner, anchor="nw")
        cv.bind("<Configure>", lambda e: cv.itemconfigure(win, width=e.width))
        cv.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        cv.pack(side="left", fill="both", expand=True)
        self._wheel["Ayarlar"] = cv
        cv.bind_all("<MouseWheel>", lambda e: self._wheel[self.nb.current()].yview_scroll(int(-e.delta / 120), "units")
                    if self.nb.current() in self._wheel else None)
        inner.grid_columnconfigure(0, weight=1, uniform="col")
        inner.grid_columnconfigure(1, weight=1, uniform="col")
        cols = [tk.Frame(inner, bg=BG), tk.Frame(inner, bg=BG)]
        cols[0].grid(row=0, column=0, sticky="nsew", padx=(16, 6), pady=14)
        cols[1].grid(row=0, column=1, sticky="nsew", padx=(6, 16), pady=14)
        self.sv = {}
        c = self.cfg

        def sec(col, title, subtitle, accent):
            card = ui.Card(cols[col], title, subtitle=subtitle, accent=accent)
            card.pack(fill="x", pady=(0, 12))
            return card.body

        def boolv(k):
            self.sv[k] = tk.BooleanVar(value=bool(c.get(k)))
            return self.sv[k]

        def strv(k):
            self.sv[k] = tk.StringVar(value=str(c.get(k, "")))
            return self.sv[k]

        def row(parent, label, widget_fn, note=None):
            fr = tk.Frame(parent, bg=ui.PANEL2)
            fr.pack(fill="x", pady=3)
            lf = tk.Frame(fr, bg=ui.PANEL2)
            lf.pack(side="left", fill="x", expand=True, padx=12, pady=8)
            tk.Label(lf, text=label, bg=ui.PANEL2, fg=FG, font=ui.font(10, "bold"), anchor="w").pack(fill="x")
            if note:
                tk.Label(lf, text=note, bg=ui.PANEL2, fg=MUTED, font=ui.font(9), anchor="w", justify="left",
                         wraplength=360).pack(fill="x")
            widget_fn(fr).pack(side="right", padx=12)

        def switch(parent, k, label, note=None):
            row(parent, label, lambda p: ui.Switch(p, boolv(k)), note)

        s = sec(0, "Karakter ve parti", "tanımlama ve isim eşleştirme", GREEN)
        row(s, "Karakter adı", lambda p: self._entry(p, strv("main_name"), 18), "boş = sol üstten okunur")
        row(s, "Normal parti sayısı", lambda p: self._spin(p, strv("ref_party"), 0, 8), "0 = otomatik")
        row(s, "Parti üyeleri", lambda p: self._entry(p, strv("party_members"), 26),
            "virgülle ayır; bozuk okunan adlar bunlara bağlanır · drop sahibi yalnız bunlardan, Party War Board'dan "
            "ve senden seçilir")
        row(s, "Diğer hesaplarım", lambda p: self._entry(p, strv("own_chars"), 26),
            "partideki kendi diğer karakterlerin, virgülle (ör. NaughtyHunter) · saatlik Telegram özetinde onların "
            "coin / drop / tahmini kazancı da yazılır ve hesaplarının toplamı verilir (altın ve pot yalnız bu "
            "bilgisayardaki karakterden okunur)")
        # 4.8: ortak loot — değerli drop o an partideki kişilere eşit pay edilir (ana ekrandaki soru)
        switch(s, "loot_ask", "Ortak loot sorusu",
               "partideyken yeni bir slotta (ya da takip başında) ana ekranda 'ortak loot mu kasıyorsunuz?' diye "
               "sorar; evet derse o slotta düşen değerli eşya o an partideki kişilere eşit pay edilir (kişiler parti "
               "tablosundan otomatik, katılan / ayrılan değiştikçe), raporda hesaplaşma · ana ekrandan aç / kapat")
        row(s, "Ortak loot slotları", lambda p: self._entry(p, strv("loot_slots"), 26),
            "bu slotlarda sormadan ortak sayılır; virgülle ayır, * = hepsi · boş = yalnız soruya göre")
        row(s, "Aynı kişinin hesapları", lambda p: self._entry(p, strv("loot_people"), 26),
            "isteğe bağlı: bir oyuncunun partideki birden çok karakteri + ile, kişiler virgülle (ör. Ali+Ali2, "
            "Veli+Veli2) · tek pay alırlar · başına ad yazılabilir: Engin=SilentBoss+shh (pay ve hesaplaşmada "
            "'Engin' görünür) · sen ve Diğer hesaplarım her zaman tek kişi · diğerleri otomatik")
        switch(s, "item_ask", "Yeni eşya sorusu",
               "listede olmayan eşya düşünce 'değerli mi?', fiyatı olmayan değerli drop gelince 'fiyat?' diye ana "
               "ekranda ve Telegram'da sorulur (4.8)")
        row(s, "Hesap setleri", lambda p: tk.Label(p, textvariable=self._sets_var(), bg=p.cget("bg"), fg=FG,
                                                   font=ui.font(9), anchor="w", justify="left", wraplength=420),
            "karakter değişince (sol üstten okunur ya da burada yazınca) eski karakterin Diğer hesaplarım / Aynı "
            "kişinin hesapları / Parti üyeleri ayarı saklanır, yeni karakterin seti varsa yüklenir")
        self.sv["loot_scope"] = tk.StringVar(value=c.get("loot_scope", "degerli"))
        row(s, "Pay edilen", lambda p: ui.Segmented(p, self.sv["loot_scope"],
                                                    [("degerli", "Değerli işaretliler", "#2f6fed"),
                                                     ("hepsi", "Fiyatı olan her eşya", "#2f6fed")]))
        row(s, "Spot listesi", lambda p: self._entry(p, strv("spots"), 26),
            "üstteki Spot kutusunun seçenekleri; virgülle ayır, silmek için buradan çıkar")
        switch(s, "spot_auto", "Slotu otomatik algıla",
               "sol üstteki konumdan: aynı yerde 3 dk kalıp mob kesince o yer slot olur, Spot kutusu kendiliğinden "
               "dolar (takip başlarken boşalır); slot değişince geçmişe slot başına ayrı kayıt düşer "
               "('Bölgeleri Ayarla' 12. adım) · açıkken Spot listesi yerine algılanan slotlar kullanılır")
        row(s, "Slotlar", lambda p: self._entry(p, strv("slots"), 26),
            "Ad=Bölge:x,y; … · yeni slot mob adıyla eklenir, adını buradan değiştir (ör. Uruk Tron 2li=El Morad:430,1690)")
        row(s, "Slot yarıçapı", lambda p: self._spin(p, strv("slot_radius"), 30, 1000, 6),
            "bu uzaklığa kadar aynı slot sayılır (oyun koordinatı)")
        switch(s, "tur_auto", "Eşyaları satınca otomatik yeni tur",
               "envanterde dolu slot azalınca ve aynı anda altın artınca / town'dayken / öldükten sonra: Drop'lar "
               "sekmesi 'Bu tur'dan devam eder (oturum toplamı arkada kalır, parti üyeleri sıfırlanmaz) · "
               "1 dk 'Turu geri al' · elle: 'Yeni tur' düğmesi, Telegram /tur · envanter açık olmalı")
        row(s, "Tur için en az slot", lambda p: self._spin(p, strv("tur_min_slots"), 1, 28, 4),
            "envanterde en az bu kadar dolu slot azalırsa satış sayılır")
        row(s, "Town konumları", lambda p: self._entry(p, strv("town_spots"), 26),
            "satış yapılan yerden kendiliğinden öğrenilir (Bölge:x,y; …) · boşaltabilirsin")

        s = sec(0, "Genie", "durunca uyar", AMBER)
        switch(s, "genie_enabled", "Genie durunca uyar", "'X has stopped using Genie' sonrası süre dolarsa")
        row(s, "Bekleme süresi", lambda p: self._spin(p, strv("genie_minutes"), 1, 120), "dakika içinde yeniden başlamazsa")
        switch(s, "genie_party", "Parti üyelerinin Genie'sini de izle")

        s = sec(0, "Envanter ve altın", "envanter penceresi açık kalmalı", ui.BLUE)
        switch(s, "inv_enabled", "Envanter dolunca uyar", "dolu slotlar piksel ölçülerek sayılır")
        row(s, "Kaç boş slot kalınca", lambda p: self._spin(p, strv("inv_free"), 0, 20), "0 = tamamen dolunca")
        row(s, "Dolmadan kaç dk önce haber", lambda p: self._spin(p, strv("inv_warn_min"), 0, 120),
            "doluş hızına göre tahmin · 0 = kapalı")
        row(s, "Izgara sütun / satır", lambda p: self._grid_pair(p), "Knight Online: 7 × 4")
        switch(s, "gold_enabled", "Envanterdeki altını oku", "net bakiye değişimi (harcamalar dahil)")
        switch(s, "inv_msg", "Oyundaki 'envanter dolu' mesajına da bak")
        row(s, "Mesaj metni", lambda p: self._entry(p, strv("inv_keywords"), 26), "| ile ayır")

        s = sec(0, "Karakter durumu", "kendi canın, manan, ağırlık ve pot", ui.RED)
        switch(s, "self_enabled", "Kendi can / manamı oku", "sol üstteki barlar ('Bölgeleri Ayarla' 9. adım)")
        row(s, "Mana eşiği (%)", lambda p: self._spin(p, strv("self_mp_pct"), 0, 99), "0 = kapalı")
        switch(s, "weight_enabled", "Ağırlık dolunca uyar", "envanter açık olmalı (10. adım)")
        row(s, "Ağırlık eşiği (%)", lambda p: self._spin(p, strv("weight_pct"), 50, 100), "bu yüzdeye gelince")
        switch(s, "pots_enabled", "Potları oku (otomatik)",
               "'potlar' klasöründeki simgeler envanterde kendiliğinden bulunur; bölge çizmek gerekmez. Envanter açık olmalı.")
        row(s, "Kullanım süresi (dk)", lambda p: self._entry(p, strv("pots_every"), 24),
            "bir basışın süresi, ör. Wolf=2, Genie=120 → kalan süre = adet × süre")
        row(s, "Pot fiyatları", lambda p: self._entry(p, strv("pots_price"), 24),
            "harcanan pot / Genie kazancından düşülür (net kazanç), ör. 1920 MP DC=1500, 720 HP=900, Genie=..., "
            "Genie Hammer=..., Wolf=... · slottan düşen bedava pota fiyat yazma · boş = düşülmez · alım harcama sayılmaz")
        switch(s, "market_enabled", "Genie fiyatlarını pazardan al",
               "oyun pazarındaki satış ilanlarından (Pazar Fiyat API, coin): aynı satıcının aynı fiyatlı ilanları teke "
               "indirilir, uç değerler atılır · süren takip de pazarın en son fiyatıyla hesaplanır · "
               "Pot fiyatları'na elle yazdığın fiyat önceliklidir")
        row(s, "Pazar sunucusu", lambda p: self._entry(p, strv("market_server"), 12), "ör. CARNAC · boş = pazara bakılmaz")
        row(s, "Pazar servisi", lambda p: self._entry(p, strv("market_api"), 26),
            "fiyatların alındığı servis (Pazar Fiyat API) · servis saatte bir güncellenir")

        def api_key(p):
            e = self._entry(p, strv("market_api_key"), 26)
            e.configure(show="•")
            return e
        row(s, "API anahtarı", api_key, "boş = programın klasöründeki .env dosyasındaki PAZAR_API_KEY · başka bir "
                                        "anahtar yazarsan o kullanılır (yalnız bu bilgisayarda ko_takip.json'da durur)")
        row(s, "Pazar eşyaları", lambda p: self._entry(p, strv("market_items"), 26),
            "Potlar'daki ad=pazardaki ad/paket adedi, ör. Genie=Spirit of Genie/10, Genie Hammer=Genie Hammer/30 · "
            "pazardaki ilan paket fiyatıdır; tane tane harcandığı için masrafta paket fiyatı adede bölünür")
        self.sv["market_mode"] = tk.StringVar(value=c.get("market_mode", "medyan"))
        row(s, "Pazar fiyatı", lambda p: ui.Segmented(p, self.sv["market_mode"],
                                                      [("medyan", "Medyan", "#2f6fed"), ("ortalama", "Ortalama", "#2f6fed")]),
            "medyan tuzak / aşırı ilanlardan etkilenmez")

        def market_lbl(p):
            self.lbl_market = tk.Label(p, text=self._market_label(), bg=ui.PANEL2, fg=FG, font=ui.font(9),
                                       justify="right", anchor="e")
            return self.lbl_market
        switch(s, "market_items_auto", "Değerli eşyaların fiyatı da pazardan",
               "'Değerli' işaretli eşyalar için pazardaki en düşük satış ve en yüksek alış ilanı alınır; pazarda yoksa "
               "listedeki fiyat kalır · süren takip de en son fiyatla hesaplanır")
        self.sv["market_item_mode"] = tk.StringVar(value=c.get("market_item_mode", "satis"))
        row(s, "Drop değeri", lambda p: ui.Segmented(p, self.sv["market_item_mode"],
                                                     [("satis", "Satış", "#2f6fed"), ("alis", "Alış", "#2f6fed"),
                                                      ("orta", "Orta", "#2f6fed")]),
            "Satış: en düşük satış ilanı (varsayılan) · Alış: en yüksek alış teklifi (çok düşük teklifler olabilir) · "
            "Orta: ikisinin ortalaması · pazarda düz adıyla yoksa '(+1)' ilanları kullanılır (silah droplarının çoğu +1)")
        row(s, "Son pazar fiyatları", market_lbl, "kaydedince ~1 dk içinde yenilenir · Telegram: /fiyat")
        # 4.8 (birleştirme): TL karşılığı ve oturum hedefi
        row(s, "1 GB kaç TL", lambda p: self._entry(p, strv("gb_tl"), 12),
            "kazancın TL karşılığı bununla hesaplanır (ör. 380 ya da 380,50) · boş = TL gösterilmez · pazar servisi "
            "GB'nin TL fiyatını vermez, elle girilir · Telegram: /gb 380")
        self.sv["goal"] = tk.StringVar(value=itemdb.price_text(c.get("goal")) if c.get("goal") else "")
        row(s, "Oturum hedefi", lambda p: self._entry(p, self.sv["goal"], 12),
            "bu takipte ulaşmak istediğin kazanç (ör. 20m) · ulaşınca bir kez haber verilir (olay + Telegram), ana ekranda "
            "ve mini ekranda yüzdesi görünür · boş = hedef yok · Telegram: /hedef 20m")

        s = sec(1, "Uyarılar", "acil durum bildirimleri", ui.RED)
        switch(s, "alarm_dead", "Karakter ölünce", "kırmızı şerit + ses + görev çubuğu")
        switch(s, "alarm_dc", "Bağlantı kopunca (DC)")
        switch(s, "alarm_party", "Parti kişi sayısı azalınca")
        switch(s, "party_change_enabled", "Parti üyesi katılınca / ayrılınca",
               "ad ad bildirir (coin paylaşımı değişir); Telegram'a da gider, alarm çalmaz")
        switch(s, "alarm_game", "Oyun penceresi kapanınca / çökünce")
        switch(s, "alarm_freeze", "Oyun donunca",
               "pencere açık ama oyun yanıt vermiyor ya da 45 sn'dir yeni görüntü üretmiyor (oyun öndeyken)")
        switch(s, "valuable_enabled", "Değerli drop düşünce", "Eşyalar'da ★ Değerli işaretli olanlar")
        self.sv["valuable_scope"] = tk.StringVar(value=c.get("valuable_scope", "all"))
        row(s, "Değerli drop kimin için", lambda p: ui.Segmented(p, self.sv["valuable_scope"],
                                                                 [("all", "Partide herkes", "#2f6fed"), ("me", "Sadece ben", "#2f6fed")]))
        switch(s, "stall_enabled", "Kazanç durunca uyar (takılma)", "belirtilen süre hiç coin / drop gelmezse")
        row(s, "Takılma süresi (dk)", lambda p: self._spin(p, strv("stall_min"), 2, 120), "karakter takıldı, mob bitti, Genie durdu…")
        switch(s, "stuck_enabled", "Parti üyesi takıldı uyarısı",
               "partideki bir hesap bir süredir hiç drop almıyorsa (oyundan düşmüş / takılmış / AFK) uyarır; payı olmayan "
               "üye sayılmaz (4.8)")
        row(s, "Takılan üye süresi (dk)", lambda p: self._spin(p, strv("stuck_min"), 3, 120),
            "bu kadar dakika drop almayan ve bu arada payına düşecek kadar drop kaçıran üye uyarılır")
        switch(s, "dry_enabled", "Değerli drop uzun süredir gelmeyince",
               "geçmişe göre bu mobda değerli drop normalde ne sıklıkla düşüyorsa, o sürenin X katı geçince bildirir "
               "(en az 30 dk; o mobda en az 5 değerli drop kaydı gerekir)")
        row(s, "Değerli sayılan fiyat", lambda p: self._entry(p, strv("dry_value"), 12),
            "bu fiyat ve üstü (★ Değerli işaretliler her zaman) · 0 = sadece işaretliler")
        row(s, "Kaç katı", lambda p: self._spin(p, strv("dry_mult"), 2, 10), "normal aralığın kaç katı geçince")

        s = sec(1, "Yabancı oyuncu (KS)", "kazancın düşerken yakında tanımadığın biri varsa", AMBER)
        switch(s, "stranger_enabled", "KS uyarısı",
               "sol alttaki 'Location' listesi okunur ('Bölgeleri Ayarla' 11. adım) · uyarı ekran görüntüsüyle "
               "Telegram'a da gider")
        self.sv["stranger_mode"] = tk.StringVar(value=c.get("stranger_mode", "ks"))
        row(s, "Ne zaman uyarsın", lambda p: ui.Segmented(p, self.sv["stranger_mode"],
                                                          [("ks", "Kazancım düşünce", "#2f6fed"),
                                                           ("all", "Her yabancı gelince", "#2f6fed")]),
            "Kazancım düşünce: son X dk'da kesilen mob normalin altına inerken yakında yabancı varsa (etraftaki "
            "farmcılar uyarı çaldırmaz; gelen yabancılar olay listesine yazılır)")
        row(s, "Kazanç düşüşü (%)", lambda p: self._spin(p, strv("ks_drop_pct"), 30, 95),
            "son X dk'daki mob sayısı normalin bu yüzdesinin altına inerse · 60 = %40 düşüş")
        row(s, "Bakılan süre (dk)", lambda p: self._spin(p, strv("ks_window_min"), 5, 60),
            "son kaç dakikaya bakılır · normal hız ondan önceki 30-60 dk'dan ölçülür (takibin ilk ~45 dk'sında çalışmaz)")
        row(s, "Tanıdıklar", lambda p: self._entry(p, strv("stranger_known"), 26),
            "virgülle; kendin ve parti üyelerin zaten tanıdık · Telegram'dan /tanidik Ad ile de eklenir")
        row(s, "Başlangıçta öğren (sn)", lambda p: self._spin(p, strv("stranger_learn_sec"), 0, 600),
            "takip başlarken bu süre içinde etrafta olanlar tanıdık sayılır · 0 = kapalı")
        row(s, "Yeniden uyar (dk)", lambda p: self._spin(p, strv("stranger_repeat_min"), 1, 240),
            "aynı kişi gidip bu kadar dakika sonra dönerse yeniden uyar")
        row(s, "Uyarı arası en az (dk)", lambda p: self._spin(p, strv("stranger_gap_min"), 0, 60),
            "kalabalık spotta mesaj yağmasın: arada gelenler sonraki mesajda toplanır · 0 = hemen")

        s = sec(1, "Ekran görüntüsü", "olay anının kaydı", PURPLE)
        switch(s, "shots_enabled", "Uyarı anında kaydet")
        switch(s, "shots_valuable", "Değerli dropta kaydet")

        s = sec(1, "Zamanlayıcı", "otomatik başlat / durdur", ui.CYAN)
        row(s, "Otomatik başlat", lambda p: self._entry(p, strv("sched_start"), 7), "SS:DD (ör. 01:30), boş = kapalı")
        row(s, "Otomatik durdur", lambda p: self._entry(p, strv("sched_stop"), 7), "SS:DD, boş = kapalı")
        row(s, "Şu kadar saat sonra durdur", lambda p: self._spin(p, strv("stop_after_h"), 0, 48), "0 = kapalı")
        row(s, "En kısa rapor (dk)", lambda p: self._spin(p, strv("report_min_min"), 0, 240),
            "bundan kısa takipte rapor, geçmiş kaydı ve Telegram bitiş özeti oluşmaz · slot parçası bundan kısaysa "
            "yanındaki slota katılır · 0 = hep oluştur")

        s = sec(1, "Telegram", "uyarılar telefona mesaj + ekran görüntüsü olarak gelsin", ui.BLUE)
        switch(s, "tg_enabled", "Telegram bildirimi", "@BotFather → /newbot → token'ı aşağıya yapıştır → Bağlan")
        row(s, "Bot token", lambda p: self._entry(p, strv("tg_token"), 26))
        row(s, "Sohbet no", lambda p: self._entry(p, strv("tg_chat"), 14), "Bağlan düğmesi kendisi doldurur")
        switch(s, "tg_alarm", "Uyarıları gönder", "ölüm, DC, parti, envanter, Genie, can")
        switch(s, "tg_valuable", "Değerli drop'ları gönder")
        switch(s, "tg_photo", "Ekran görüntüsüyle gönder")
        switch(s, "tg_commands", "Komutlara yanıt ver", "/menu (düğmeli menü) · /durum /goruntu /ozet /rapor /baslat /durdur /guncelle … (/yardim)")
        switch(s, "tg_buttons", "Uyarıların altında düğmeler", "Görüntü · Durum · Gördüm (uyarıyı telefondan onayla)")
        row(s, "Özet aralığı (dk)", lambda p: self._spin(p, strv("tg_summary_min"), 0, 720), "her X dk kazanç özeti · 0 = kapalı")
        row(s, "Hatırlatma (dk)", lambda p: self._spin(p, strv("tg_repeat_min"), 0, 120),
            "ölüm / DC / oyun kapalı / takılma sürerse X dk'da bir yeniden · 0 = kapalı")

        def quiet(p):
            fr = tk.Frame(p, bg=ui.PANEL2)
            self._entry(fr, strv("tg_quiet_start"), 6).pack(side="left")
            tk.Label(fr, text="–", bg=ui.PANEL2, fg=MUTED).pack(side="left", padx=4)
            self._entry(fr, strv("tg_quiet_end"), 6).pack(side="left")
            return fr
        row(s, "Sessiz saatler", quiet, "SS:DD–SS:DD (ör. 00:30–08:00): bu arada sadece ölüm, DC, oyun kapanması ve "
                                        "kendi canın sesli gelir; diğerleri sessiz · boş = kapalı")
        switch(s, "tg_end_summary", "Takip bitince özet gönder")
        switch(s, "tg_daily", "Gün sonu özeti", "her gün aşağıdaki saatte bir önceki günün özeti (süre, kazanç, pot, "
                                               "en iyi slot); program o saatte kapalıysa açılınca gelir")
        switch(s, "tg_weekly", "Haftalık özet (grafikli)", "pazartesi: geçen haftanın gün gün kazanç grafiği ve özeti")
        row(s, "Özet saati", lambda p: self._entry(p, strv("tg_daily_time"), 7), "SS:DD · 00:00 = gece yarısı")

        s = sec(1, "Sistem", "okuma ve uygulama", MUTED)
        switch(s, "tray_enabled", "Küçültünce sistem tepsisine gizle")
        switch(s, "web_auto", "Açılışta web arayüzünü aç",
               "web arayüzü ikinci bir penceredir (canlı durum, droplar, eşyalar, geçmiş); yalnız bu bilgisayardan "
               "erişilir · istediğin an başlıktaki 'Web' düğmesiyle de açılır")
        switch(s, "autostart", "Windows açılınca başlat (tepside)")
        switch(s, "update_check", "Açılışta yeni sürüm var mı bak", "depodaki son sürümle karşılaştırır")
        switch(s, "items_sync", "Eşya fiyatlarını ortak listeden al",
               "açılışta depodaki esyalar.json'dan yeni eşyalar ve değişen fiyatlar gelir; kendi değiştirdiklerin korunur")
        switch(s, "price_ask", "Takip bitince fiyatsız eşyaları sor", "'Durdur ve Rapor'a basınca açılır")
        switch(s, "price_pr", "Fiyat değişikliklerimi PR olarak gönder",
               "takip bitince ve program kapanırken: değiştirdiğin / eklediğin eşyalar depoya Değişiklik İsteği olarak "
               "gider (açık PR'ın varsa o güncellenir); birleştirmeyi depo sahibi yapar")

        def token_entry(p):
            e = self._entry(p, strv("gh_token"), 26)
            e.configure(show="•")
            return e
        row(s, "GitHub token", token_entry,
            "depo github.com/dmrkfuat/Ko_Analiz (özel): github.com → Settings → Developer settings → Fine-grained "
            "tokens → yalnız bu depo, 'Contents' ve 'Pull requests' Read and write · yeni sürüm denetimi / indirme, "
            "ortak eşya listesi ve fiyat PR'ı bununla · ko_takip.json'da saklanır, git'e gönderilmez")
        switch(s, "status_file", "Canlı durum dosyası (durum.json)", "Claude gece takibinde bunu okuyabilir")
        switch(s, "save_lines", "Okunan tüm satırları dosyaya yaz", "teşhis için")
        switch(s, "line_journal", "Okunan satır günlüğü",
               "drop / coin satırları ve neye bağlandıkları: Drop'lar > Okunan satırlar, Telegram /satirlar, "
               "Raporlar\\satir_gunlugu.txt (4.8)")
        switch(s, "region_check", "Başlat'ta bölge kontrolü",
               "takip başlayınca bölgeler denenir; okunamayan bölge otomatik bulunup düzeltilir (4.8)")
        switch(s, "debug_record", "Teşhis kaydı (mesaj kutusu kareleri)",
               "her oturumun ilk ~5 dk'sı Raporlar\\teshis_log'a; 130 MB'a kadar yer kaplayabilir")
        self.sv["capture"] = tk.StringVar(value=dict(CAPTURE_MODES).get(c.get("capture"), CAPTURE_MODES[0][1]))
        row(s, "Görüntü kaynağı", lambda p: ttk.Combobox(p, textvariable=self.sv["capture"], state="readonly", width=28,
                                                          values=[x[1] for x in CAPTURE_MODES]))
        row(s, "Okuma hızı (kare/sn)", lambda p: self._spin(p, strv("fps"), 1, 6), "yüksek = daha çok işlemci")

        def win_picker(p):
            fr = tk.Frame(p, bg=ui.PANEL2)
            self.cmb_win = ttk.Combobox(fr, textvariable=strv("game_title"), width=22)
            self.cmb_win.pack(side="left")
            ui.Btn(fr, "Listele", self._list_windows).pack(side="left", padx=(6, 0))
            return fr
        row(s, "Oyun penceresi", win_picker, "boş = otomatik (KnightOnline.exe)")

    def _grid_pair(self, p):
        fr = tk.Frame(p, bg=ui.PANEL2)
        self.sv["inv_cols"] = tk.StringVar(value=str(self.cfg.get("inv_cols", 7)))
        self.sv["inv_rows"] = tk.StringVar(value=str(self.cfg.get("inv_rows", 4)))
        self._spin(fr, self.sv["inv_cols"], 1, 12, 3).pack(side="left")
        tk.Label(fr, text="×", bg=ui.PANEL2, fg=MUTED).pack(side="left", padx=4)
        self._spin(fr, self.sv["inv_rows"], 1, 10, 3).pack(side="left")
        return fr

    # ------------------------------------------------------------ ayarlar
    def _sets_text(self):
        sets = self.cfg.get("hesap_setleri") or {}
        main = (self.cfg.get("main_name") or "").strip()
        if not sets:
            return "henüz yok — karakter ilk değiştiğinde kendiliğinden oluşur"
        return "kayıtlı: " + ", ".join("%s%s" % (k, " (şu an)" if k == main else "") for k in sorted(sets, key=str.lower))

    def _sets_var(self):
        """'Hesap setleri' satırının metni (karakter geçişinde / kayıtta güncellenir)."""
        v = getattr(self, "_sets_sv", None)
        if v is None:
            v = self._sets_sv = tk.StringVar(value=self._sets_text())
        return v

    def _settings_save(self):
        c, sv = dict(self.cfg), self.sv
        try:
            for k in ("ref_party", "genie_minutes", "stop_after_h", "report_min_min", "fps",
                      "inv_free", "inv_warn_min", "inv_cols", "inv_rows", "self_mp_pct", "weight_pct",
                      "stall_min", "stuck_min", "tg_summary_min", "tg_repeat_min", "stranger_learn_sec",
                      "stranger_repeat_min", "stranger_gap_min", "ks_drop_pct", "ks_window_min", "slot_radius",
                      "dry_value", "dry_mult", "tur_min_slots"):
                c[k] = int(str(sv[k].get()).strip().replace(".", "").replace(" ", "") or 0)
            for k in ("sched_start", "sched_stop", "tg_quiet_start", "tg_quiet_end", "tg_daily_time"):
                v = sv[k].get().strip()
                if v and not re.match(r"^([01]?\d|2[0-3]):[0-5]\d$", v):
                    raise ValueError("Saat SS:DD biçiminde olmalı (ör. 01:30): %s" % v)
                c[k] = v.zfill(5) if v else ""
        except ValueError as e:
            messagebox.showerror("KO Takip", str(e) if "Saat" in str(e) else "Sayı alanlarına sadece rakam yaz.")
            return
        try:                                                          # 4.8: TL karşılığı ve oturum hedefi
            gb = sv["gb_tl"].get().strip()
            if gb and not 0 < core.parse_dec(gb, -1.0) < 1e7:
                raise ValueError("'1 GB kaç TL' sayı olmalı (ör. 380 ya da 380,50); boş = TL gösterilmez.")
            goal = itemdb.parse_price(sv["goal"].get())
        except ValueError as e:
            messagebox.showerror("KO Takip", str(e))
            return
        c["gb_tl"], c["goal"] = gb, max(0, int(goal))
        for k, v in sv.items():
            if isinstance(v, tk.BooleanVar):
                c[k] = bool(v.get())
        for k in ("main_name", "inv_keywords", "game_title", "party_members", "own_chars", "spots", "tg_token", "tg_chat",
                  "pots_every", "stranger_known", "slots", "gh_token", "pots_price",
                  "market_server", "market_items", "town_spots", "market_api", "market_api_key",
                  "loot_slots", "loot_people"):
            c[k] = sv[k].get().strip()
        c["valuable_scope"] = sv["valuable_scope"].get()
        c["loot_scope"] = sv["loot_scope"].get()                      # 4.8
        c["stranger_mode"] = sv["stranger_mode"].get()
        c["market_mode"] = sv["market_mode"].get()
        c["market_item_mode"] = sv["market_item_mode"].get()
        c["market_server"] = c["market_server"].upper()
        c["capture"] = {t: m for m, t in CAPTURE_MODES}.get(sv["capture"].get(), "auto")
        old_auto = self.cfg.get("autostart")
        # 4.8: karakter adı elle değişti: eski karakterin hesap seti saklanır, yeninin seti varsa (bu kayıtta
        # değiştirilmeyen alanlara) yüklenir
        om, nm = (self.cfg.get("main_name") or "").strip(), c.get("main_name", "")
        if om and nm and om != nm:
            sets = {k: dict(v) for k, v in (self.cfg.get("hesap_setleri") or {}).items()}
            sets[om] = {k: str(self.cfg.get(k, "") or "") for k in core.SET_KEYS}
            got = sets.get(nm)
            if got:
                for k in core.SET_KEYS:
                    if c.get(k, "") == (self.cfg.get(k, "") or ""):
                        c[k] = got.get(k, "")
                        if k in sv:
                            sv[k].set(c[k])
            c["hesap_setleri"] = sets
        self.cfg.update(c)                       # aynı sözlük: çalışan takip yeni değerleri hemen görür
        save_cfg_file(self.cfg)
        if getattr(self, "_sets_sv", None) is not None:
            self._sets_sv.set(self._sets_text())        # 4.8
        self.cfg.update(core.load_config(CFG_PATH))     # 4.2: sınır dışı değerler (ör. eşik 0) düzeltilsin
        if bool(old_auto) != bool(self.cfg["autostart"]):
            if not set_autostart(self.cfg["autostart"]):
                messagebox.showwarning("KO Takip", "Windows açılışında başlatma ayarlanamadı (ayrıntı: hata_kaydi.txt).")
        if self.worker:
            self.worker.tracker.set_goal(self.cfg.get("goal"))            # 4.8: yeni hedef (aşılmışsa haber verilmez)
        self._setup_tray()
        self.cmb_spot.configure(values=self._spot_values())
        self.lbl_set.config(text="Kaydedildi %s" % datetime.datetime.now().strftime("%H:%M:%S"))
        self.last_version = -1

    def _list_windows(self):
        try:
            ws = [w for w in capture.list_windows() if w["title"].strip() and (w["w"] * w["h"] > 40000 or w["iconic"])]
        except Exception:
            ws = []
        if not ws:
            messagebox.showinfo("KO Takip", "Pencere listesi alınamadı (sadece Windows'ta çalışır).")
            return
        ws.sort(key=lambda w: (w["proc"] != (self.cfg.get("game_process") or "").lower(), "knight" not in w["title"].lower()))
        self.cmb_win.configure(values=[""] + [w["title"] for w in ws])
        self.cmb_win.event_generate("<Button-1>")
        self.lbl_set.config(text="Listeden oyunun penceresini seçip 'Ayarları kaydet'e bas.")

    # ------------------------------------------------------------ test
    def run_test(self):
        if not core.tesseract_version():
            messagebox.showerror("KO Takip", "Tesseract OCR bulunamadı. Kur_ve_Baslat.bat'ı tekrar çalıştır.")
            return
        self.btn_test.config(state="disabled")
        self.withdraw()                       # pencere oyunun üstündeyse ekran görüntüsüne girmesin
        self.after(400, self._test_grab)

    def _test_grab(self):
        try:
            frame, err, src, found, rep = grab_game(self.cfg, diag=True)
        except Exception as e:
            frame, err, src, found, rep = None, str(e), "-", False, ""
        self.deiconify()
        self._test_diag = rep
        if frame is None:
            self.btn_test.config(state="normal")
            messagebox.showerror("KO Takip", "Görüntü alınamadı: %s\n\n%s" % (err, rep))
            return
        self._test_src = "oyun penceresinden (önü kapalı olsa da çalışır)" if src == "pencere" else \
            ("ekrandan (oyun görünür olmalı)" if found else "ekrandan — oyun penceresi bulunamadı")
        self.set_banner("Test ediliyor… (birkaç saniye)")
        regions = dict(self.cfg["regions"])
        cfg = dict(self.cfg)

        def work():
            try:
                self.q.put(("test", tracker.diagnose(frame, regions, cfg), None))
            except Exception:
                log_error("test", traceback.format_exc())
                self.q.put(("error", "Test başarısız: " + traceback.format_exc().strip().splitlines()[-1], "warn"))
                self.q.put(("test", None, None))
        threading.Thread(target=work, daemon=True).start()

    def _show_test(self, res):
        self.btn_test.config(state="normal")
        self.set_banner("Takip çalışıyor…" if self.worker else "Test tamamlandı.")
        self._running_text = None
        if not res:
            return
        win = tk.Toplevel(self)
        win.title("KO Takip – Bölge testi")
        win.geometry("660x760")
        win.configure(bg=BG)
        txt = tk.Text(win, bg=PANEL, fg=FG, font=("Consolas", 10), relief="flat", wrap="word")
        sb = ttk.Scrollbar(win, orient="vertical", command=txt.yview)
        txt.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        txt.pack(fill="both", expand=True, padx=10, pady=10)
        txt.tag_configure("h", font=("Segoe UI", 11, "bold"), foreground="#7fb2ff", spacing1=8)
        win._imgs = []
        txt.insert("end", "Görüntü kaynağı: %s\n" % getattr(self, "_test_src", "?"), "h")
        if getattr(self, "_test_diag", ""):
            txt.insert("end", self._test_diag + "\n")
        for k, r in res.items():
            txt.insert("end", "%s\n" % core.REGION_NAMES.get(k, k).capitalize(), "h")
            if r["crop"] is not None:
                img = Image.fromarray(r["crop"][:, :, ::-1])
                img.thumbnail((600, 240))
                ph = ImageTk.PhotoImage(img)
                win._imgs.append(ph)
                txt.image_create("end", image=ph)
                txt.insert("end", "\n")
            for line in r["lines"]:
                txt.insert("end", line + "\n")
        txt.config(state="disabled")

    # ------------------------------------------------------ kalibrasyon
    def calibrate(self):
        """4.8: takip sürerken de çalışır. Oyun penceresinden okunuyorsa takip sürer (çizim ekranı okumayı etkilemez);
        ekrandan okunuyorsa çizim ekranı oyunun üstünü kapatacağı için o sırada takip duraklatılır, bitince sürer."""
        w = self.worker
        self._cal_paused = False
        if w and not w.tracker.paused and getattr(w.cap, "source", "") != "pencere":
            w.tracker.pause()
            self._cal_paused = True
        self.withdraw()
        self.after(600, self._calibrate_go)

    def _calibrate_end(self):
        """Çizim ekranı kapandı (kaydedildi ya da iptal): yalnız bu yüzden duraklatılan takip sürer."""
        w = self.worker
        if getattr(self, "_cal_paused", False) and w and w.tracker.paused:
            w.tracker.resume()
        self._cal_paused = False

    def _calibrate_shot(self):
        """Çizim için kare: takip oyun penceresinden okuyorsa onun son karesi (ikinci yakalama açılmaz), yoksa yeni kare.
        (kare, uyarı, pencere_bulundu_mu)"""
        w = self.worker
        cap = getattr(w, "cap", None) if w else None
        fr = getattr(w, "last_frame", None) if w else None
        if fr is not None and cap is not None and cap.source == "pencere":
            return fr.copy(), "", cap.hwnd is not None
        shot, warn, _src, found = grab_game(self.cfg)
        return shot, warn, found

    def _calibrate_save(self, regions, space):
        """Çizilen bölgeleri kaydeder. 4.8: takip sürüyorsa yeni kutular bir sonraki karede okunur (işçi cfg'yi
        paylaşır); değişen mesaj / sohbet kutusunun eski satır geçmişi silinir. Değişen bölgelerin anahtarları döner."""
        old = self.cfg["regions"]
        changed = [kk for kk, v in regions.items() if list(v) != list(old.get(kk) or [])]
        self.cfg["regions"] = regions
        self.cfg["regions_space"] = space
        save_cfg_file(self.cfg)
        if self.worker:
            self.worker.regions_changed(changed)
            if changed:
                self.add_event("Bölgeler takip sürerken güncellendi: %s"
                               % ", ".join(core.REGION_NAMES.get(kk, kk) for kk in changed), "info")
        self._calibrate_end()
        return changed

    def _calibrate_go(self):
        try:
            shot, warn, found = self._calibrate_shot()
        except Exception as e:
            shot, warn, found = None, str(e), False
        if shot is None:
            self.deiconify()
            self._calibrate_end()
            messagebox.showerror("KO Takip", "Görüntü alınamadı: %s" % warn)
            return
        space = "client" if found else "screen"
        H, W = shot.shape[:2]
        img = Image.fromarray(shot[:, :, ::-1])
        top = tk.Toplevel(self)
        top.configure(bg="black")
        top.attributes("-fullscreen", True)
        top.attributes("-topmost", True)
        sw, sh = top.winfo_screenwidth(), top.winfo_screenheight()
        k = min(sw / float(W), sh / float(H))            # oyun görüntüsü oranı bozulmadan ekrana sığdırılır
        dw, dh = int(W * k), int(H * k)
        ox, oy = (sw - dw) // 2, (sh - dh) // 2
        tkimg = ImageTk.PhotoImage(img.resize((dw, dh)))
        cv = tk.Canvas(top, width=sw, height=sh, highlightthickness=0, cursor="crosshair", bg="black")
        cv.pack()
        cv.create_image(ox, oy, anchor="nw", image=tkimg)
        cv.image = tkimg

        def to_img(x, y):
            return int(round((x - ox) / k)), int(round((y - oy) / k))

        def to_cv(x, y):
            return ox + x * k, oy + y * k

        cv.create_rectangle(sw // 2 - 470, 10, sw // 2 + 470, 82, fill="#000000", outline="", stipple="gray50")
        title = cv.create_text(sw // 2, 32, fill="yellow", font=("Segoe UI", 16, "bold"), text="")
        sub = cv.create_text(sw // 2, 64, fill="white", font=("Segoe UI", 11), text="")
        manual_help = "Fareyle dikdörtgen çiz  •  Enter / sağ tık: mevcut kutuyu koru  •  Esc: iptal (değişiklik kaydedilmez)"
        regions = {kk: list(v) for kk, v in self.cfg["regions"].items()}     # iptalde eski ayarlar bozulmasın
        # 4.8: önce otomatik bulunur ("auto"); 'D' ile adım adım elle düzeltmeye ("manual") geçilir
        state = {"i": 0, "rect": None, "x": 0, "y": 0, "cur": None, "mode": "auto", "auto": [], "res": None}

        def draw_current():
            if state["cur"]:
                cv.delete(state["cur"])
            c = regions.get(REGION_STEPS[state["i"]][0])
            if core._valid_box(c):
                state["cur"] = cv.create_rectangle(*(to_cv(c[0], c[1]) + to_cv(c[2], c[3])),
                                                   outline="#66aaff", dash=(5, 3), width=2)

        def show_step():
            cv.itemconfig(title, text=REGION_STEPS[state["i"]][1])
            cv.itemconfig(sub, text=manual_help)
            draw_current()

        # ---- 4.8: otomatik bulma
        def start_auto():
            cv.itemconfig(title, text="Bölgeler otomatik aranıyor…")
            cv.itemconfig(sub, text="Oyun görüntüsündeki pencereler bulunup her bölge okunarak doğrulanıyor  •  Esc: iptal")
            box = {}

            def work():
                try:
                    box["res"] = bolge_bul.bul(shot, self.cfg)
                except Exception as e:                       # bulunamazsa elle çizime düşülür
                    log_error("bolge_bul", traceback.format_exc())
                    box["err"] = str(e) or type(e).__name__

            th = threading.Thread(target=work, daemon=True)
            th.start()

            def poll():
                if not top.winfo_exists():
                    return
                if th.is_alive():
                    top.after(150, poll)
                elif box.get("res") is None:
                    state["mode"] = "manual"
                    show_step()
                    cv.itemconfig(sub, text="Otomatik bulma çalışmadı (%s) — elle çiz.  %s" % (box.get("err", "?")[:60], manual_help))
                else:
                    show_auto(box["res"])
            poll()

        def show_auto(res):
            state["res"] = res
            names = core.REGION_NAMES
            found = [kk for kk, r in res.items() if r["bulundu"]]
            new = bolge_bul.uygula(regions, res)
            for kk in names:
                c = new.get(kk)
                if not core._valid_box(c):
                    continue
                ok = kk in found
                col = "#00ff88" if ok else "#ffb347"
                p0, p1 = to_cv(c[0], c[1]), to_cv(c[2], c[3])
                state["auto"].append(cv.create_rectangle(*(p0 + p1), outline=col, width=2, dash=() if ok else (5, 3)))
                state["auto"].append(cv.create_text(p0[0] + 3, p0[1] - 9, anchor="w", fill=col, font=("Segoe UI", 9, "bold"),
                                                    text=("✓ " if ok else "eski: ") + names[kk]))
            lines = []
            for kk in names:
                r = res[kk]
                lines.append(("✓  %s — %s" % (names[kk], r["not"])) if r["bulundu"] else
                             ("•  %s — bulunamadı: %s · eski kutu korunur" % (names[kk], r["not"])))
            pw, ph = 900, 26 + 19 * len(lines)
            x0, y0 = sw // 2 - pw // 2, sh // 2 - ph // 2
            state["auto"].append(cv.create_rectangle(x0, y0, x0 + pw, y0 + ph, fill="#000000", outline="#444444",
                                                     stipple="gray75"))
            for i, ln in enumerate(lines):
                state["auto"].append(cv.create_text(x0 + 14, y0 + 16 + 19 * i, anchor="w", font=("Segoe UI", 10),
                                                    fill="#00ff88" if ln.startswith("✓") else "#ffb347", text=ln[:130]))
            sc = bolge_bul.son_olcek
            state["scale"] = sc
            cv.itemconfig(title, text="Otomatik: %d / %d bölge bulundu%s" % (
                len(found), len(names), "" if sc == 1.0 else "  ·  arayüz ölçeği %.2f" % sc))
            cv.itemconfig(sub, text="Enter: kaydet  •  D: adım adım elle düzelt (bulunanlar hazır gelir)  •  Esc: iptal")

        def auto_save(_e=None):
            regions.update(bolge_bul.uygula(regions, state["res"]))
            n = sum(1 for r in state["res"].values() if r["bulundu"])
            top.destroy()
            self.deiconify()
            sc = float(state.get("scale") or 1.0)
            sc_old = float(self.cfg.get("ui_scale") or 1.0)
            self.cfg["ui_scale"] = sc                       # 4.8: ölçülen arayüz ölçeği (bölgelerle birlikte kaydedilir)
            changed = self._calibrate_save(regions, space)
            if sc != sc_old:
                if not changed:
                    save_cfg_file(self.cfg)
                if self.worker:
                    self.worker.tracker.set_ui_scale(sc)
            self.add_event("Bölgeler otomatik ayarlandı: %d / %d bulundu, %d bölge değişti%s"
                           % (n, len(core.REGION_NAMES), len(changed), "" if sc == 1.0 else " · arayüz ölçeği %.2f" % sc),
                           "info")
            if messagebox.askyesno("KO Takip", "Bölgeler otomatik ayarlandı ve kaydedildi (%d / %d bulundu).\n\n"
                                   "Şimdi 'Test Et' ile kontrol edeyim mi?" % (n, len(core.REGION_NAMES))):
                self.run_test()

        def to_manual(_e=None):
            if state["mode"] != "auto" or state["res"] is None:
                return
            regions.update(bolge_bul.uygula(regions, state["res"]))
            for it in state["auto"]:
                cv.delete(it)
            state["auto"] = []
            state["mode"] = "manual"
            state["i"] = 0
            show_step()

        def finish():
            top.destroy()
            self.deiconify()
            self._calibrate_save(regions, space)
            if messagebox.askyesno("KO Takip", "Bölgeler kaydedildi.\n\nŞimdi 'Test Et' ile kontrol edeyim mi?"):
                self.run_test()

        def next_step():
            state["i"] += 1
            if state["i"] >= len(REGION_STEPS):
                finish()
            else:
                show_step()

        def down(e):
            if state["mode"] != "manual":
                return
            state["x"], state["y"] = e.x, e.y
            state["rect"] = cv.create_rectangle(e.x, e.y, e.x, e.y, outline="#00ff88", width=2)

        def move(e):
            if state["rect"]:
                cv.coords(state["rect"], state["x"], state["y"], e.x, e.y)

        def up(e):
            if not state["rect"]:
                return
            x0, x1 = sorted((state["x"], e.x))
            y0, y1 = sorted((state["y"], e.y))
            cv.delete(state["rect"])
            state["rect"] = None
            if x1 - x0 < 20 or y1 - y0 < 8:
                return
            ax, ay = to_img(x0, y0)
            bx, by = to_img(x1, y1)
            key = REGION_STEPS[state["i"]][0]
            regions[key] = [max(0, ax), max(0, ay), min(W, bx), min(H, by)]
            cv.create_rectangle(x0, y0, x1, y1, outline="#00ff88", width=2)
            cv.create_text(x0 + 4, y0 - 10, anchor="w", fill="#00ff88", font=("Segoe UI", 10, "bold"),
                           text=core.REGION_NAMES[key])
            next_step()

        def keep(_e=None):
            if state["mode"] == "auto":
                if state["res"] is not None and _e is not None and getattr(_e, "keysym", "") == "Return":
                    auto_save()
                return
            next_step()

        def esc(_e):
            top.destroy()
            self.deiconify()
            self._calibrate_end()

        cv.bind("<ButtonPress-1>", down)
        cv.bind("<B1-Motion>", move)
        cv.bind("<ButtonRelease-1>", up)
        cv.bind("<Button-3>", keep)
        top.bind("<Return>", keep)
        top.bind("<Escape>", esc)
        top.bind("<KeyPress-d>", to_manual)
        top.bind("<KeyPress-D>", to_manual)
        top.protocol("WM_DELETE_WINDOW", lambda: esc(None))           # alt+f4 de iptal sayılır
        top.focus_force()
        start_auto()
