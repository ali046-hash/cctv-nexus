# CCTV NEXUS kullanıcı rehberi (1.5)

CCTV NEXUS masaüstü ve dizüstü bilgisayarlar için tasarlanmıştır. Bilgisayardaki tarayıcıda `http://<sunucu adresi>:8001` açılır.

## Giriş

- **Giriş bilgileri:** Kullanıcı adı ve şifreyle girilir.
- **Şifreyi görmek:** Göz simgesi yazdığınız şifreyi gösterir ya da gizler.
- **İlk giriş:** Yönetici yeni hesabınıza geçici bir şifre verir. İlk girişte yeni şifrenizi belirlersiniz.
- **Hatalı denemeler:** 5 hatalı denemeden sonra hesap o bilgisayar için 15 dakika kilitlenir.

## Görünüm: Açık ve Gece Modu

Ekran açık görünümle gelir: açık renkli sayfalar, lacivert sol menü, belirgin tablo çizgileri.

Karanlık ortamda çalışıyorsanız sol alttaki **Gece Modu** düğmesine basın; koyu gri görünüme geçilir. Aynı düğme bu kez **Gündüz Modu** yazar ve açık görünüme geri döndürür.

Seçiminiz hesabınıza kaydedilir. Başka bir bilgisayardan girdiğinizde de aynı görünüm gelir.

## Listelerde arama ve tarih

Her modülün sağ üst köşesinde iki alan vardır:

- **Arama kutusu:** En az iki harf yazınca liste süzülür; bulunan sözcük sarıyla işaretlenir.
- **Tarih aralığı:**
  - Başlangıç ve bitiş tarihi seçilir; iki gün de dahildir.
  - Aralık seçiliyken ay seçimi devre dışı kalır.
  - Çarpı (×) işareti aralığı temizler ve ay görünümüne döner.

**Aylık modüller:** Player Visit, Manager Takip ve İstatistikler aylık çalışır. Bu modüllerde tarih seçimi ay ya da yıl seçimidir.

## PDF ve e-posta

Liste ekranlarında iki düğme vardır:

- **PDF indir:** Ekrandaki kayıtların raporunu indirir. Rapor, uyguladığınız arama ve tarih filtrelerine göre hazırlanır. Her sayfada şunlar bulunur:
  - logo ve rapor başlığı,
  - uygulanan filtreler,
  - hazırlayan kişi ve tarih,
  - "Sayfa X / Y".
- **E-posta ile gönder:**
  - Alıcı, bilgi (CC), konu ve mesaj düzenlenebilir.
  - Aynı PDF otomatik olarak eklenir.
  - E-posta gönderimi ayarlı değilse pencere bunu söyler; PDF'i indirip elle gönderebilirsiniz.

**Yetki:** Yalnızca görme yetkiniz olan modüllerin raporlarını indirebilir ve gönderebilirsiniz. Sunucu bunu her istekte yeniden denetler.

**Tek kayıt:** Bir kaydın kendi PDF'i ve e-postası, kaydın kendi ekranındadır (ör. Incident formu).

## CCTV Log · Kendime Not

**CCTV Log → Notlarım** bölümü size özel not defteridir:

- Bu notları **yalnızca siz** görürsünüz; yöneticiler dahil hiç kimse göremez ve değiştiremez.
- Notlar CCTV Log kayıtlarıyla karışmaz.
- Her not şunları içerir:
  - başlık ve açıklama,
  - tarih ve saat,
  - önem derecesi: Düşük, Normal, Yüksek ya da Kritik.
- **Sabitlemek:** İğne simgesi notu listenin en üstünde tutar.
- **Bulmak:** Arama kutusu, tarih aralığı, önem süzgeçleri ve "Sabitlenenler" düğmesi kullanılır.
- **Düzenlemek:** Notun üstüne tıklayın.
- **Silmek:** Çöp kutusu simgesine tıklayın.

## Yönetici ekranları

| Ekran | İçerik |
|---|---|
| Kullanıcılar | Hesaplar, modül yetkileri, açık oturumları kapatma, şifre sıfırlama |
| Değişiklik Geçmişi | Bütün değişiklikler ve girişler; denetim zincirinin sağlamlığı başlıkta görünür |
| İstatistikler | Yıllık ve aylık incident sayıları ve tutarları |
| Sistem | Yedekleme (sunucu yedekleri ve uygulama içi yedekler), lisans, sistem bilgisi (sürüm, e-posta ayarı, yedek durumu) |
