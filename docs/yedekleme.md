# Yedekleme ve geri yükleme

CCTV NEXUS'ta iki yedek katmanı vardır. Birbirinden bağımsız çalışırlar.

1. **Uygulama içi günlük yedek** (mevcut; *Kullanıcılar → Yedekleme*): her gün ayarlanan saatte veritabanının tam bir kopyası alınır. Buradan indirme, başka sunucuya taşıma ve geri yükleme yapılır.
2. **Sunucu yedekleri** (yeni; `backend/tools/backup_cli.py`): haftalık tam + günlük artımlı veritabanı yedeği, fotoğraf kasası, NAS ve çevrimdışı disk kopyaları, haftalık geri yükleme tatbikatı. Web sunucusunun dışında çalışır; uygulamayı yavaşlatmaz.

> **Durum:** Sunucu yedekleri test ortamında doğrulandı. Canlıdaki zamanlanmış görev henüz
> **kurulmadı**; sahibinin onayıyla kurulacak: Windows'ta `deploy/windows/cctv-backup-task.ps1 -Install`,
> Ubuntu'da `deploy/linux/cctv-backup.service` + `.timer`.

## Önerilen takvim

| Ne zaman | Komut | Ne yapar |
|---|---|---|
| Her gece 03:00 | `python tools/backup_cli.py run` | Pazar günleri **tam yedek** (kasadaki bütün fotoğraflar SHA-256 ile yeniden okunur) + geri yükleme tatbikatı; diğer günler **artımlı yedek**. Her gece NAS kopyası (kopyalanan her dosya geri okunur); ayın ilk Pazarı NAS'taki bütün dosyalar da yeniden okunur |
| Haftada bir (ör. Pazartesi) | `python tools/backup_cli.py offline --to E:\CCTV-YEDEK` | Çıkarılabilir diske kopya; disk sonra çıkarılıp kilitli dolapta saklanır. İki disk dönüşümlü önerilir. |
| Her sabah | `python tools/backup_cli.py status` | Son yedek, NAS, çevrimdışı kopya, tatbikat, disk doluluğu, uyarılar |

Tam yedek günü kaçırılırsa (sunucu kapalıysa) ertesi çalışmada otomatik olarak tam yedek alınır.
`BACKUP_FULL_WEEKDAY=7` verilirse her gece tam yedek alınır, artımlı zincir hiç kullanılmaz. Veritabanı küçük olduğu
için bu da mümkündür: 3 yıllık veride gecede ~7 MB. Fotoğraflar her iki durumda da kasaya yalnızca bir kez kopyalanır.
Şu durumlarda da artımlı yerine tam yedek alınır:

- Zincir devam ettirilemiyorsa (oplog boşluğu, beklenmeyen işlem türü).
- Son yedekten bu yana 50.000'den fazla değişiklik varsa (`BACKUP_MAX_INCREMENTAL_ENTRIES`). Örneğin uygulama içinden tüm veritabanının geri yüklendiği gün böyledir. 3 yıllık veride böyle bir günün 164 bin değişikliğini yeniden uygulamak dakikalar sürer; aynı verinin tam yedeği saniyeler içinde geri yüklenir.

## Ne yedeklenir

- **Veritabanı:**
  - Tam yedek `mongodump --oplog` ile alınır: MongoDB'nin tamamı, kullanıcılar dahil, tek bir tutarlı anda.
  - Artımlı yedek, uygulama veritabanının o güne kadarki bütün değişikliklerini içerir (oplog).
  - Her adım, o anın içerik özetini kaydeder: her tablonun kayıt sayısı ve SHA-256'sı, o andaki veriden okunur.
- **Fotoğraflar:**
  - Asıl dosyalar ve küçük resimler kasaya bir kez kopyalanır; her birinin SHA-256'sı deftere (`photos.jsonl`) yazılır.
  - Yüklemeden sonra değişmiş bir dosya raporlanır.
  - Haftalık tam yedekte kasadaki bütün fotoğraflar yeniden okunur. Bozulan bir dosya, sunucudaki kopyası hâlâ sağlamsa kendiliğinden onarılır.
- **Denetim kaydı çapası:** Her adım, denetim zincirinin o anki son halkasını (sıra no + karma) saklar. Bu kopyalar NAS'ta ve çevrimdışı diskte de durduğu için denetim geçmişinin sonradan yeniden yazılması fark edilebilir.

## Klasör yapısı (`BACKUP_SETS_DIR`, NAS ve çevrimdışı kopyalar aynıdır)

```
sets/<zincir>/full/              tam yedek          sets/<zincir>/full.json       açıklaması (SHA-256'lar)
sets/<zincir>/inc-0001/          1. gün değişiklikleri   sets/<zincir>/inc-0001.json
photos/<yol>                     fotoğraf kasası    photos.jsonl                  kasa defteri
state.json                       son durum          logs/                         çalışma günlüğü
```

## Komutlar

| Komut | Açıklama |
|---|---|
| `run` | Zamanlanmış görev: tam veya artımlı yedek + denetim kaydı çapa kontrolü + NAS + (tam günlerinde) tatbikat |
| `full`, `incremental` | Elle tam / artımlı yedek |
| `status [--json]` | Durum ve uyarılar |
| `audit [--root KOPYA]` | Denetim kaydını yedeklerdeki çapalarla karşılaştırır: kayıt sonradan baştan yeniden yazılmışsa (bütün karmalar yeniden hesaplanmış olsa bile) bunu gösterir. `run` her gece bunu da yapar. |
| `verify [--root KLASÖR] [--deep-photos]` | Yerel klasörü ya da bir NAS/disk kopyasını SHA-256 ile doğrular; veritabanı gerekmez |
| `drill [--chain ZİNCİR]` | Tatbikat: zinciri geçici bir MongoDB'ye geri yükler, her adımda içerik özetini karşılaştırır |
| `sync [--to KLASÖR] [--deep]` | NAS kopyası (`BACKUP_MIRROR_DIR`) |
| `offline --to KLASÖR` | Çevrimdışı disk kopyası |
| `restore …` | Geri yükleme (aşağıda) |

Çıkış kodları: `0` sorun yok; `1` yedek veya geri yükleme başarısız; `2` yedek tamam ama bir kopya ya da kontrol başarısız.
Her çalışma `logs/backup-AAAA-AA.log` dosyasına bir satır yazar.

## Harici kopya (USB disk ve NAS)

**Aynı bilgisayardaki yedek tek başına güvenli sayılmaz.** Silme, bozulma ve hatalı işleme karşı korur; ama disk arızası, kayıp, hırsızlık veya fidye yazılımında yedek de gider.

- Güncel bir harici kopya yoksa (NAS'ta son 26 saat veya USB diskte son 8 gün) durum ekranı kırmızı gösterir: "Güncel harici kopya yok".
- Aynı diskteki bir klasör harici kopya olarak kabul edilmez; araç oraya kopyalamayı reddeder.

**USB disk (çevrimdışı kopya):**

1. İki disk alın ve birimlerini `CCTV-YEDEK-1`, `CCTV-YEDEK-2` olarak adlandırın. NTFS veya exFAT kullanın.
2. Disklerde **BitLocker To Go**'yu açın: kopyalar kişisel veri içerir. Kurtarma anahtarını kasada saklayın.
3. Diskin ilk kullanımında:
   ```bash
   powershell -ExecutionPolicy Bypass -File deploy\windows\cctv-offline-copy.ps1 -Prepare
   ```
   Disk denetlenir: başka fiziksel disk mi, boş alanı yeterli mi, yazılabiliyor mu. Ardından üzerine bir disk kimliği yazılır.
4. Her hafta diski takıp aynı betiği `-Prepare` olmadan çalıştırın. Yeni dosyalar kopyalanır, her dosya geri okunur, tüm kopya doğrulanır. Sonra diski çıkarıp kilitli dolaba koyun. Diskleri sırayla kullanın; `status` her diskin son kopya tarihini gösterir.

Yalnızca denetim yapmak için:

```bash
python tools/backup_cli.py target-check --to E:\CCTV-YEDEK
```

**NAS:**

1. Paylaşım klasörünü `backend/.env` içindeki `BACKUP_MIRROR_DIR` ayarına yazın (`\\nas\cctv-yedek` gibi).
2. Zamanlanmış görev SYSTEM hesabıyla çalışır ve ağ paylaşımına bilgisayar hesabıyla (`ALANADI\BİLGİSAYAR$`) bağlanır. Paylaşım bu hesaba yazma izni vermeli. Etki alanı yoksa görev, NAS'ta yetkisi olan ayrı bir kullanıcıyla çalıştırılır.
3. Denetleyin:
   ```bash
   python tools/backup_cli.py target-check --to \\nas\cctv-yedek
   ```
4. Ayarlandıktan sonra her gece NAS'a yeni dosyalar kopyalanır. Ayın ilk Pazarı NAS'taki bütün dosyalar yeniden okunur.

## Hata olursa ne olur, kim görür?

**Canlı veriye etkisi yoktur.** Yedek aracı veritabanını yalnızca okur; ayrı bir işlem olarak çalışır. Uygulama ve uygulama içi günlük yedek etkilenmeden çalışmaya devam eder.

**Yarım dosya kalmaz.**
- Başarısız bir yedeğin yarım dosyaları hemen silinir.
- Elektrik kesilmesi gibi bir kesintiden kalanlar bir sonraki çalışmada temizlenir.
- Bitmiş yedeklere dokunulmaz.
- Zincir noktası ilerlemez. Ertesi gece aynı yerden devam edilir; gerekirse kendiliğinden tam yedek alınır.

**Görünürlük:**

| Nerede | Ne görünür |
|---|---|
| Uygulama, *Kullanıcılar → Yedekleme* | Son tam/artımlı yedek ve tatbikat zamanları. Sorun varsa kırmızı kutuda listelenir; NAS yok gibi kurulum hatırlatmaları sarı yazılır. |
| Uygulama, admin girişi | Sorun varsa oturum başına bir kez kırmızı bildirim |
| Windows Olay Görüntüleyicisi → Uygulama | Kaynak `CCTV NEXUS Yedek`: olay 100 = hata, 101 = uyarı. İzleme yazılımları buradan alarm üretebilir. |
| Görev Zamanlayıcı | "Son Çalıştırma Sonucu": 0 = tamam, 1 = yedek başarısız, 2 = kopya veya kontrol başarısız |
| `logs/backup-AAAA-AA.log` | Her çalışma için bir satır (`OK` / `HATA`) |
| `python tools/backup_cli.py status` | Ayrıntılı durum ve uyarılar |

**Sorun sayılanlar:**
- son yedeğin başarısız olması;
- 26 saattir başarılı yedek alınamaması (görev hiç çalışmamış olabilir);
- NAS kopyasının başarısız olması;
- tatbikatın başarısız olması;
- denetim kaydı çapalarının tutmaması;
- yedek diskinin %80'in üzerinde dolu olması.

**Görevi kaldırmak:** `deploy\windows\cctv-backup-task.ps1 -Remove`. Alınmış yedekler klasörde kalır; elle silinebilir.

## Geri yükleme

Her geri yükleme önce **geçici bir MongoDB'de** kurulur; canlıya dokunulmaz. Zincirin dosyaları SHA-256 ile doğrulanır. Tam yedek ve artımlılar sırayla uygulanır; her adımda içerik özeti kaydedilenle karşılaştırılır. Özet birebir tutmazsa hedefe **hiçbir şey yazılmaz**.

**A. Yanlışlıkla silinen bir kaydı görmek (canlıya dokunmadan):**

```bash
python tools/backup_cli.py restore --until "2026-11-15 14:30" --to-uri "mongodb://127.0.0.1:27017/?replicaSet=rs0" --to-db cctv_nexus_inceleme --mode empty --yes
```

Silmeden hemen önceki hali ayrı bir veritabanına (`cctv_nexus_inceleme`) kurulur. Gereken kayıt incelenir; canlıya geri alınması ayrı bir karardır. İnceleme veritabanı sonra silinir.

**B. Tüm sistemi bir ana döndürmek:**

1. Uygulamayı durdurun.
2. Geri yüklemeyi çalıştırın:
   ```bash
   python tools/backup_cli.py restore --until "2026-11-15 14:30" --to-uri <canlı bağlantı> --to-db cctv_nexus --mode replace --photos-to <STORAGE_DIR> --yes
   ```
3. Uygulamayı başlatın.

Bu kipte şunlar olur:
- Önce mevcut durumun yedeği alınır.
- Denetim kaydı ve e-posta günlüğü **değiştirilmez**; geri yüklemenin kendisi denetim zincirine eklenir.
- O andan sonra oluşmuş tablolar kaldırılır.

**C. Sunucu çöktü, yeni sunucu kuruluyor:**

1. Kurulumu yapın.
2. NAS'taki ya da çevrimdışı diskteki yedek klasörünü kopyalayın.
3. Kopyayı doğrulayın:
   ```bash
   python tools/backup_cli.py verify --root <kopya> --deep-photos
   ```
4. Yeni sunucuya geri yükleyin:
   ```bash
   python tools/backup_cli.py restore --to-uri <yeni sunucu> --to-db cctv_nexus --mode empty --photos-to <STORAGE_DIR> --yes
   ```
   Denetim kaydı dahil her şey geri gelir.

## Artımlı yedek ne kadar güvenilir?

Artımlı yedek, MongoDB'nin kendi değişiklik günlüğünü (oplog) kullanır. Kopyalama `mongodump`, uygulama `mongorestore` ile yapılır; ikisi de MongoDB'nin kendi araçlarıdır. Doğruluk varsayılmaz, her adımda ölçülür: geri yüklenen kopyanın içerik özeti, kaynağın o anki özetiyle birebir aynı olmalıdır.

Test ortamında yapılan tatbikatlar (`tools/backup_drill.py`): canlı verinin kopyası, kimlik doğrulamalı kopya ve 3 yıllık hacim. Hepsinde şunlar doğrulandı:

- yedek alınırken yazma sürse bile tutarlılık;
- uygulama içi geri yüklemenin yaptığı toplu silme ve yazma;
- canlı Cash Count düzenlemeleri;
- sonradan eklenen dizin;
- silmeden 1,5 saniye öncesine dönüş;
- bozuk ya da eksik dosyanın fark edilmesi;
- oplog boşluğunda kendiliğinden tam yedek.

**Sınırlar ve önlemleri:**

- **Replica set gerekir.** Sunucu zaten böyle çalışıyor.
- **Oplog son yedekten bu yana olan her şeyi içermelidir.** En az 168 saat saklanıyor. Daha uzun ara verilirse bu fark edilir ve tam yedek alınır.
- **Bir zincirin artımlıları birbirine bağlıdır.** O haftanın bir gün dosyası kaybolursa, o günden sonraki anlara bu zincirden dönülemez. Önlemler:
  - dosyalar NAS'ta ve çevrimdışı diskte de durur;
  - uygulama içi günlük **tam** yedek her gün bağımsız olarak alınmaya devam eder;
  - bir sonraki haftalık tam yedek yeni bir zincir başlatır.
- **Toplu silme kayıtları:** MongoDB 7, toplu silmeleri (`delete_many`) uygulama veritabanının adıyla değil `admin.$cmd` altında toplu bir kayıt olarak yazar. Artımlı yedek bu kayıtları da alır; bu durum geliştirme sırasında bulundu ve teste bağlandı. Uygulama veritabanını başka veritabanlarıyla karıştıran ya da çok parçalı bir işlem (transaction) görülürse artımlı yedek alınmaz, tam yedek alınır.

## Disk ihtiyacı

Test ortamında ölçülen boyutlar (10 Kasım 2026):

| Kalem | Ölçülen |
|---|---|
| Tam veritabanı yedeği, 3 yıllık veri (124.297 kayıt) | 6,8 MB |
| Artımlı yedek, normal yoğun gün (50 fotoğraf, ~40 CCTV kaydı, canlı kasa sayımı; ~1.600 değişiklik) | 0,04–0,13 MB |
| Artımlı yedek, uygulama içinden tüm veritabanı geri yüklendiği gün (3 yıllık veri; 91.207 değişiklik) | 5,3 MB |
| Fotoğraf (tatbikattaki 1600×1200 JPEG + küçük resmi) | ~0,5 MB |

Yıllık büyüme tahmini, günde 50 fotoğrafla (fotoğraf boyutu gerçek kullanıma göre değişir):

- **Veritabanı yedekleri:** 52 tam + 365 artımlı ≈ yılda 0,5 GB'tan az.
- **Fotoğraf kasası:** yılda 18.250 fotoğraf. Fotoğraf 0,5 MB ise ≈ 9 GB/yıl, 2 MB ise ≈ 36 GB/yıl. Kasa, sunucudaki fotoğraf klasörüyle aynı büyüklüktedir.
- **NAS ve her çevrimdışı disk:** yukarıdakinin toplamı kadar. Uygulama içi yedek kopyası (`BACKUP_MIRROR_DIR/photos`) ile aynı klasörü paylaşır; fotoğraflar NAS'ta iki kez durmaz.

`BACKUP_SETS_DIR` için sunucuda **ikinci bir fiziksel disk** önerilir. Aynı diskte olursa fotoğraflar o diskte iki kez yer kaplar ve disk arızasında ikisi birlikte gider.

## Silme politikası

Araç hiçbir yedeği, fotoğrafı ya da kopyayı **silmez**. Eski zincirler, yönetici onaylayıp elle silene kadar durur. Disk doluluğu %70 / %80 / %90'da uyarı verir (`status`).

Önerilen saklama (onaya sunulacak):
- sunucuda son 8 hafta;
- NAS'ta 1 yıl;
- iki çevrimdışı disk dönüşümlü.
