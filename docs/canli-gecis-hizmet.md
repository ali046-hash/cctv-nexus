# Canlı sistemi Windows hizmetine taşıma planı (bu bilgisayar)

> **Durum: uygulandı (13 Kasım 2026).** Canlı sistem 06:16'dan beri Windows hizmeti olarak çalışıyor; bu bilgisayardaki kesinti 2,5 dakika sürdü. Ayrıntılar en sondaki "Uygulama kaydı" bölümünde.

## Neden

Canlı sistem bugün Claude masaüstü uygulamasının içinden çalışıyor. Claude kapanır ya da yeniden başlarsa canlı da durur.

| Tarih | Ne oldu | Etki |
|---|---|---|
| 11 Kasım | Claude yeniden başladı | Canlı durdu |
| 12 Kasım 01:53 | Claude yeniden başladı | Canlı yaklaşık 3,5 saat kapalı kaldı; 03:00 yedeği alınamadı |
| 12 Kasım 13:51 | Claude uygulaması önizleme sunucularını kendiliğinden durdurdu | Canlı yaklaşık 13 dakika kapalı kaldı |

Hizmet kurulumunda:

- Veritabanı ve uygulama, Windows'un kendi hizmetleri olarak çalışır.
- Bilgisayar açılınca kendiliğinden başlar; kimsenin oturum açması gerekmez.
- Claude kapalıyken de çalışır.
- Çökerse otomatik olarak yeniden başlar.

## Öncesinde (kesinti yok)

1. **Test kurulumu (yapıldı, 12 Kasım 2026).** "CCTV NEXUS Test" adıyla ayrı portlarda (yalnızca 127.0.0.1, 8002 / 27018) kuruldu. Ölçülenler:
   - **Kurulum:** 134 sn. Bu sürede 413 MB test verisi SHA-256 doğrulamasıyla kopyalandı.
   - **Arızalar:**
     - Uygulama süreci öldürülünce 6,2 sn'de yeniden başladı.
     - Hizmet programı öldürülünce Windows hizmeti yeniden başlattı; 8,6 sn sürdü.
     - Veritabanı öldürülünce Windows yeniden başlattı; uygulama 9,6 sn'de toparlandı.
     - Donan uygulama yaklaşık 150 sn'de yeniden başlatıldı (varsayılan ayarla: 30 sn arayla 4 başarısız denetim).
   - **Kayıtlar:** Windows Sistem günlüğü (7031), "CCTV NEXUS Test Hizmet" olayları (1000–1004) ve `logs` klasörünün dosya günlüğü.
   - **Yedekleme görevi:** SYSTEM hesabıyla, Görev Zamanlayıcı başlatıyor. Tam yedek, geri yükleme tatbikatı ve SHA-256 doğrulaması başarılı.
   - **Sürüm yükseltme ve geri alma:** Yükseltme yaklaşık 60 sn, geri alma 7 sn sürdü. Veri, şifre ve fotoğraflar korundu.
   - **Windows yeniden başlatma:** Hizmetler açılıştan 10–11 sn sonra kendiliğinden başladı; uygulama 14 sn'de yanıt verdi. Claude açılmadan önce 3,5 dk kesintisiz çalıştı. Veritabanı yeniden başlatmada temiz kapandı.
   - **Bulunan ve düzeltilen hatalar:** Kurulum betiği yükseltmede yedekleme saatini ve görevin açık/kapalı durumunu, ayrıca sağlık denetimi ayarlarını varsayılana döndürüyordu. Düzeltildi ve testte doğrulandı.
   - **Kanıt:** `.local\hizmet-testi\2026-11-12\kanit.html`
   - **Kaldırma (`uninstall.ps1`):** 13 Kasım 18:40'ta Test kurulumu kaldırılırken denendi. Hizmetler, görev, olay kaynakları ve program klasörü kaldırıldı, veri klasörü yerinde kaldı. Canlı hizmetler aynı süreçlerle çalışmayı sürdürdü.
   - **Henüz denenmedi:** Windows kapanırken hizmet programının dosya günlüğüne yazdığı kapanış satırları; yönetici izniyle bakılacak. Olay günlüğünde bu kapanış için "durdu" kaydı yok.
2. **Sürüm paketi.** Yeni arayüz ayrı bir klasöre derlenir. Canlının kullandığı `frontend/build` bu adımda değişmez.

```bash
backend\.venv\Scripts\python.exe deploy\build_release.py --frontend-build <yeni arayüz klasörü>
```

3. Pakette `install\verify.ps1` bulunur ve SHA-256 listesi doğrulanır.

## Geçiş (kesinti penceresi)

| # | Adım | Kim | Tahmini süre |
|---|---|---|---|
| 1 | Kullanıcılara duyuru; açık işler kaydedilir | Siz | – |
| 2 | Son artımlı yedek (`backup_cli.py run`) | Claude | 10 sn |
| 3 | Eski uygulama durdurulur; MongoDB **temiz** kapatılır (`shutdown`) | Claude | 15 sn |
| 4 | Kurulum (yönetici onayı) | Claude | 2–3 dk (testte 134 sn) |
| 5 | Doğrulama | Claude | 1 dk |
| 6 | Güvenlik duvarı kuralı | **Siz** | 1 dk |
| 7 | Eski başlatma ayarlarının devre dışı bırakılması | Claude | 10 sn |
| 8 | (Önerilir) Bilgisayarı yeniden başlatma testi | Siz | 3–5 dk |

**4. adım, kurulum:** Eski veri klasörü, fotoğraflar ve ayarlar yeni klasörlere kopyalanır. Her dosya SHA-256 ile doğrulanır. Ardından hizmetler kurulur, izinler verilir, hizmetler başlatılır ve yedekleme görevi yeni yollarla yeniden kaydedilir.

```bash
install\install.ps1 -ImportEnv backend\.env -ImportMongoData .local\mongodb\data -ImportStorage backend\storage
```

Eski yedek zinciri (`backend\backup-sets`) taşınmaz, arşiv olarak yerinde kalır. Yeni yerde kurulumdan hemen sonra elle bir tam yedek alınır ve doğrulanır (yaklaşık 15 sn).

**5. adım, doğrulama:** `verify.ps1` çalıştırılır. Ayrıca kayıt sayıları ve denetim zinciri, geçiş öncesiyle karşılaştırılır.

**6. adım, güvenlik duvarı:** Yeni Python programı başka bir klasörde olduğu için mevcut kural ona uygulanmaz. Bu kural eklenmezse diğer bilgisayarlar bağlanamaz. Kural bir güvenlik ayarı olduğu için sizin çalıştırmanız gerekir:

```bash
powershell -ExecutionPolicy Bypass -File install\firewall.ps1 -Port 8001
```

**7. adım, eski başlatma ayarları:** `.claude/launch.json` içindeki canlı başlatma kayıtları (`mongodb`, `backend`) devre dışı bırakılır. Böylece eski kopya yanlışlıkla eski veriyle yeniden açılamaz.

**8. adım, yeniden başlatma testi:** Bilgisayar açılınca, Claude açılmadan uygulamanın erişilebilir olduğu görülür. Test kurulumunda hizmetler açılıştan 10–11 sn sonra başladı. Yönetici izniyle şu iki şeye de bakılır:
- mongod.log'da "Startup from clean shutdown?: true" satırı,
- hizmet programının dosya günlüğünde "hizmet durdu" satırı.

**Kesinti:** Yeniden başlatma testi olmadan yaklaşık **5–8 dakika**, testle birlikte yaklaşık **10–15 dakika**.

## Geçişten sonra

- **Adres aynı kalır:** `http://<bu bilgisayarın IP adresi>:8001`.
- **Oturumlar sürer:** JWT anahtarı ve oturum kayıtları taşındığı için kullanıcıların yeniden giriş yapması gerekmez.
- **Yeni yerler:**
  - Program: `C:\Program Files\CCTV NEXUS`
  - Veri: `C:\ProgramData\CCTV NEXUS`
  - Kayıtlar: `C:\ProgramData\CCTV NEXUS\logs`
  - Olay günlüğü kaynakları: "CCTV NEXUS Hizmet" ve "CCTV NEXUS Yedek"
- **Eski klasörler yerinde kalır:** `.local\mongodb\data`, `backend\storage`, `backend\backup-sets`. Silinmez; geri dönüş noktası ve arşivdir.
- **Eski yedek zincirinden geri yükleme:** Gerekirse ayar dosyasında `BACKUP_SETS_DIR` eski klasörü gösterecek şekilde `backup_cli.py restore` ile yapılır. Doğrulama için `backup_cli.py verify --root backend\backup-sets` kullanılır.
- **Harici kopya uyarısı:** USB disk ya da NAS bağlanana kadar açık kalır.
- **Arayüz:** Sürüm paketi yeni arayüzü içerir. Geçişle birlikte canlı arayüz de yenisine geçer.
- **Test kurulumu kaldırılır:** Yönetici olarak `uninstall.ps1 -Instance Test` çalıştırılır. Bu, kaldırma betiğinin de testidir. `C:\ProgramData\CCTV NEXUS Test` veri klasörü elle silinene kadar yerinde kalır.

## Geri dönüş

| Ne zaman | Nasıl | Veri kaybı |
|---|---|---|
| Kesinti penceresinde | `uninstall.ps1` hizmetleri kaldırır, veriyi silmez. Eski başlatma ayarları geri açılır ve canlı eski veri klasörüyle başlatılır. Kopyalamadan beri kimse kayıt girmediği için eski klasör günceldir. | Yok |
| Günler sonra | Önce düzeltme denenir (ör. bir klasör izni). Gerçekten eski düzene dönülecekse: hizmetler durdurulur, `C:\ProgramData\CCTV NEXUS\mongodb\data` ve `storage` yeni bir klasöre kopyalanır, eski başlatma ayarı o klasöre çevrilir. | Yok (güncel veri kopyalanır) |
| Program sürümü | `rollback-version.ps1` önceki sürüme döner. | Yok |

Eski başlatma ayarlarının tanımları `.local\canli-gecis\eski-baslatma-ayarlari.json` dosyasında saklanıyor; `.claude/launch.json` dosyasından kaldırıldılar.

## Uygulama kaydı (12–13 Kasım 2026)

**Önce iki başarısız deneme (12 Kasım):** İki denemede de canlı durduruldu, ardından yönetici onay penceresi açıldı. Pencere yanıtlanmadan yaklaşık 2 dakikada kapandı. Arka plandan açılan onay istekleri görev çubuğunda bekler ve süre dolunca iptal olur. Her seferinde canlı aynı veriyle geri açıldı:

| Saat | Kesinti |
|---|---|
| 18:52–18:55 | yaklaşık 3,5 dk |
| 19:09–19:12 | yaklaşık 3 dk |

**Değişiklik:** Onay artık canlı durdurulmadan önce alınıyor. Sahibi, `.local\canli-gecis\CANLI-GECIS-BASLAT.cmd` dosyasına kendisi çift tıklayarak başlatıyor; böylece onay penceresi ekranın önüne geliyor. Kurulum penceresi onaydan sonra eski canlının durmasını bekliyor.

**Geçiş (13 Kasım):**

| Saat | Adım |
|---|---|
| 06:12:37 | Yönetici onayı verildi |
| 06:13:05 | Son artımlı yedek alındı (değişiklik yok) |
| 06:13:33 | Eski uygulama durduruldu |
| 06:13:37 | Eski veritabanı `shutdown` ile temiz kapatıldı |
| 06:15:56 | Hizmetler başladı (veritabanı; uygulama 06:15:59) |
| 06:16:04 | Uygulama ve yeni arayüz yanıt veriyor |
| 18:20:34 | Güvenlik duvarı kuralı eklendi (sahibi) |

- **Kurulum:** 146 sn sürdü. Veritabanı (144 dosya, 319 MB) ve fotoğraflar SHA-256 ile doğrulanarak kopyalandı.
- **Doğrulama:** `verify.ps1` 26 denetimin hepsinden geçti.
- **Yedek:** Yeni yerde ilk tam yedek ve geri yükleme tatbikatı başarılı. Gece görevi 03:00'te yeni kurulumdan çalışır.
- **Veri:** Kayıt sayıları, denetim zinciri (18/18) ve indeksler geçiş öncesiyle aynı. Eski veri klasörü geçiş anındaki haliyle yerinde duruyor.
- **Kesinti:** Bu bilgisayarda yaklaşık 2,5 dakika (06:13:33–06:16:04).
- **Diğer bilgisayarlar:** 06:16 ile 18:20 arasında sisteme bağlanamazdı. Güvenlik duvarı açık ve ağ "Genel" profilde; eski kural yalnızca eski Python programına izin veriyordu. Bu sürede hiç oturum açılmadı; o güne kadarki bütün oturumlar da bu bilgisayardandı. Engellenen bağlantı denemeleri kayıt bırakmadığı için deneme olup olmadığı bilinmiyor.
- **Ders:** Güvenlik duvarı adımı, kurulumla aynı oturumda ve hemen ardından yapılmalı.
- **Test kurulumu:** 13 Kasım 18:40'ta kaldırıldı. Deneme verisi `C:\ProgramData\CCTV NEXUS Test` klasöründe duruyor; silinmesi sahibinin kararı.
- **Açık kalan:**
  - Eski Python programının güvenlik duvarı kuralları duruyor; kaldırmak sahibinin kararı.
  - Harici yedek kopyası (USB ya da NAS) yok.
