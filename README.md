# CCTV Nexus

Kumarhane gözetim (surveillance) ekibi için operasyon sistemi. Ekibin Excel ile
tuttuğu günlük raporları tek bir web uygulamasında toplar; aynı anda birden fazla
bilgisayardan kullanılabilir.

## Modüller

| Modül | Açıklama |
|---|---|
| Incident Report | Olay raporları, aylık numaralama, fotoğraf, PDF / e-posta |
| Cash Count | 87 masa, Fill & Credit, Result / Hold; birden fazla PC'den canlı ortak düzenleme |
| Tip Count | Oyun ve tip box bazında bahşiş sayımı |
| CCTV Log | Casino / Hotel / Player kategorilerinde vardiya günlüğü; **Kendime Not**: yalnızca yazanın gördüğü kişisel notlar (önem derecesi, sabitleme) |
| Blacklist | Kara liste kayıtları, global numaralama, 3 fotoğraf, PDF |
| Player Visit | Günlük ziyaretçi sayısı, kişi başı result, yıllık görünüm |
| Dealer Değerlendirme | BlackJack / Card Game / Roulette point hesabı (Dealer Performans tablosu) |
| Manager Takip | Manager giriş–çıkış saatleri, aylık toplam / ortalama, PDF |
| İstatistikler, Değişiklik Geçmişi, Kullanıcılar, Sistem (yedekleme, lisans, sistem bilgisi) | Yalnızca admin |

Kullanıcı bazında modül yetkisi, şifre değiştirme, hatalı girişte kilitleme,
otomatik ve elle veritabanı yedeği / geri yükleme mevcuttur.

### Arayüz

- Yalnızca masaüstü ve dizüstü bilgisayarlar için tasarlandı: 1920×1080, 2560×1440 ve 3840×2160 ekranlar. Bütün ölçüler ekran genişliğiyle orantılı büyür.
- İki görünüm: Açık (varsayılan) ve Gece Modu. Seçim kullanıcının hesabına kaydedilir; her bilgisayarda aynıdır. Tablo ve kart çizgileri her iki görünümde de belirgindir.
- Her listede sağ üstte arama kutusu ve tarih aralığı bulunur.
- Uygun ekranlarda "PDF indir" ve "E-posta ile gönder" düğmeleri vardır. PDF'de logo, rapor başlığı, uygulanan filtreler, hazırlayan, tarih ve "Sayfa X / Y" yer alır.
- Rapor ve e-posta, sunucuda modül yetkisiyle yeniden denetlenir; yetkisiz kayıt dışarı aktarılamaz.
- Yazı tipleri ve görseller uygulamayla birlikte gelir; internet gerekmez. Temalar `frontend/scripts/make_palette.py` ile üretilir.

## Teknoloji

- **Backend:** Python 3.12, FastAPI, Motor (MongoDB), ReportLab (PDF)
- **Frontend:** React 19, Tailwind CSS, Radix UI, Recharts
- **Veritabanı:** MongoDB 7+ (tek düğümlü replika küme)
- Fotoğraflar ve yedekler `backend/storage/` altında saklanır.
- Windows Server ve Linux (Ubuntu LTS) üzerinde aynı şekilde çalışır.

## Kurulum

**Windows sunucu için önerilen yol:** sürüm paketi ve hizmet kurulumu. Bilgisayar açılınca kendiliğinden başlar, çökerse yeniden başlar, internet gerekmez. Ayrıntılar: [docs/kurulum-windows.md](docs/kurulum-windows.md). Paket şu komutla oluşturulur:

```bash
backend\.venv\Scripts\python.exe deploy\build_release.py --zip
```

Aşağıdaki adımlar elle (geliştirme) kurulum içindir.

Gerekenler: Python 3.12, MongoDB 7+ ve MongoDB Database Tools (yedekleme için).
Node.js 20+ yalnızca arayüzü derlemek için gerekir; sunucuda gerekmez.

Uygulama casino yerel ağında tek bir sunucuda çalışır. Derlenmiş arayüzü de
backend sunar; bilgisayarlar tarayıcıdan `http://<sunucu-ip>` adresine girer.
İnternet bağlantısı gerekmez (yazı tipleri ve görseller uygulamanın içindedir).

```bash
# 1) MongoDB: yalnızca bu sunucudan erişilebilir, tek düğümlü replika küme
mongod --dbpath <veri-klasörü> --bind_ip 127.0.0.1 --port 27017 \
       --replSet rs0 --oplogSize 5120 --oplogMinRetentionHours 168
python backend/tools/mongo_replset.py init --port 27017 --name rs0   # bir kez
python backend/tools/mongo_replset.py status --port 27017

# 2) Arayüzü derle (geliştirme bilgisayarında da yapılabilir; build/ klasörü kopyalanır)
cd frontend
npm install --legacy-peer-deps
npm run build

# 3) Backend
cd backend
python -m venv .venv
.venv\Scripts\activate          # Linux: source .venv/bin/activate
pip install -r requirements.txt
copy .env.example .env          # Linux: cp; değerleri düzenleyin (PORT=80 önerilir)
python run.py                   # http://<sunucu-ip>:<PORT>
```

Geliştirme sırasında `npm start` (http://localhost:3000) arayüzü ayrı çalıştırır;
`frontend/.env` içindeki `REACT_APP_BACKEND_URL` yalnızca bu durumda kullanılır.

Yedekleme mekanizmasının (`mongodump --oplog`, artımlı oplog, `--oplogLimit`, oplog
saklama süresi) davranışı `backend/tools/mongo_backup_probe.py` ile, kendi geçici
MongoDB örneklerinde doğrulanabilir; canlı veritabanına bağlanmaz.

İlk açılışta `.env` içindeki `ADMIN_USERNAME` / `ADMIN_PASSWORD` ile bir admin
hesabı oluşturulur. İlk girişte yeni şifre belirlemek zorunludur; admin'in
oluşturduğu ya da sıfırladığı hesaplar için de aynısı geçerlidir.

Canlı Cash Count bağlantıları sunucu belleğinde tutulduğu için backend **tek
worker** ile çalıştırılmalıdır.

### Ortam değişkenleri (`backend/.env`)

| Değişken | Açıklama |
|---|---|
| `MONGO_URL`, `DB_NAME` | MongoDB bağlantısı (`mongodb://127.0.0.1:27017/?replicaSet=rs0`) |
| `HOST`, `PORT` | Uygulamanın dinlediği adres ve port (ağdan erişim: `0.0.0.0`, üretimde `80`) |
| `SSL_CERTFILE`, `SSL_KEYFILE` | HTTPS (IT kararına kadar kapalı) |
| `FRONTEND_DIR` | Derlenmiş arayüz klasörü (varsayılan `frontend/build`) |
| `JWT_SECRET` | Oturum imzalama anahtarı (en az 32 karakter, rastgele) |
| `SESSION_HOURS` | Oturum süresi, saat (varsayılan 12) |
| `ADMIN_USERNAME`, `ADMIN_PASSWORD` | İlk admin hesabı |
| `CORS_ORIGINS` | Yalnızca arayüz başka adresten açıldığında (geliştirme) gerekir |
| `STORAGE_DIR` | Fotoğraf / yedek klasörü (varsayılan `backend/storage`) |
| `BACKUP_MIRROR_DIR` | Yedeklerin ve fotoğrafların ikinci kopyası (harici disk / ağ klasörü, NAS) |
| `BACKUP_SETS_DIR` | Haftalık tam + günlük artımlı yedek setleri ve fotoğraf kasası (varsayılan `backend/backup-sets`) |
| `BACKUP_FULL_WEEKDAY`, `BACKUP_TIMEZONE` | Haftalık tam yedeğin günü (0 = Pazartesi … 6 = Pazar) ve saat dilimi |
| `BACKUP_MONGO_URL` | Kimlik doğrulama açıkken yedek aracının salt okunur kullanıcısı (ayrı dosyada tutulur) |
| `MONGO_TOOLS_DIR`, `MONGOD_PATH` | `mongodump`/`mongorestore` klasörü ve geçici geri yükleme için `mongod` |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_SECURITY`, `SMTP_USER`, `SMTP_PASSWORD`, `SENDER_EMAIL` | PDF raporlarının e-postayla gönderimi için kumarhanenin yerel posta sunucusu (internet gerekmez) |
| `RESEND_API_KEY` | E-posta, Resend servisi üzerinden (internet gerekir; `SMTP_HOST` yoksa kullanılır) |
| `LICENSE_PUBLIC_KEY`, `LICENSE_ENFORCE`, `LICENSE_KEY` | Lisans doğrulama (varsayılan kapalı) |

### Güvenlik

- API yalnızca `Authorization: Bearer` başlığını kabul eder; çerez kullanılmaz.
  Bu sayede başka bir sitenin kullanıcı adına istek göndermesi (CSRF) mümkün değildir.
- Şifreler bcrypt ile saklanır; en az 8 karakter, harf ve rakam zorunludur.
- 5 hatalı girişte kullanıcı + IP 15 dakika kilitlenir.
- Erişim jetonu hiçbir adreste taşınmaz: fotoğraflar ve canlı Cash Count bağlantısı dahil.
  Canlı bağlantıda jeton ilk mesaj olarak gönderilir; şifresi değişen veya silinen
  kullanıcının oturumu en geç 60 saniye içinde düşer.
- Fotoğraf yalnızca bağlı olduğu kaydın modülüne yetkisi olan kullanıcıya gösterilir
  (bağlı değilse yalnızca yükleyen kişi ve admin). İstatistikler `incidents` modülü ister.
- Denetim geçmişi bir karma zinciridir; `GET /api/audit-logs/verify` (admin) bütünlüğü
  kontrol eder. Geri yükleme denetim geçmişini ve e-posta günlüğünü değiştirmez.
- Oturumlar sunucuda tutulur: çıkış, şifre değişikliği ve "Açık oturumları kapat" bir oturumu
  anında geçersiz kılar. Admin girişleri IP, tarayıcı ve oturum kimliğiyle denetim kaydına yazılır;
  her değişiklik kaydı onu yapan oturumu gösterir. Ayrıntılar ve acil durum aracı:
  [docs/oturum-guvenligi.md](docs/oturum-guvenligi.md).
- Ağda kullanımda backend'i HTTPS arkasında (ör. IIS / nginx ters vekil) çalıştırın.

### Kişi isimleri

Liste değerlerindeki (yönetici, vardiya/personel, dealer, gözetim ekibi) gerçek isimler
kurgusal isimlerle değiştirilmiştir. Yedek geri yüklemesinde de liste değerleri kurgusal
isimlere çevrilir (`NAME_PSEUDONYM_KEY` gerekir; anahtar `.env` dosyasında tutulur ve
depoya girmez). Mevcut veritabanına uygulama, tam yedek alındıktan sonra ayrıca çalıştırılır:

```bash
python tools/name_migration.py                              # yalnızca sayım
python tools/name_migration.py --apply --snapshot-dir <boş klasör>
```

### Yedekleme ve taşıma

- Her yedek veritabanının tamamını içerir ve kaç fotoğrafa karşılık geldiğini kaydeder.
  Fotoğraflar yüklendikten sonra değişmediği için her günlük yedeğe tekrar
  kopyalanmaz (disk birkaç ayda dolardı).
- **İndir** (Kullanıcılar → Yedekleme) veritabanı + tüm fotoğrafları içeren tek
  bir `.zip` paketi verir. Bu paket **Yedek Dosyası Yükle** ile başka bir sunucuya
  yüklendiğinde fotoğraflar da geri gelir (var olan dosyaların üzerine yazılmaz).
- `BACKUP_MIRROR_DIR` tanımlıysa (harici disk / ağ klasörü) her yedekten sonra
  veritabanı yedeği ve henüz orada olmayan fotoğraflar oraya da kopyalanır.
  Disk arızasına karşı asıl koruma budur; tanımlanması önerilir.
- Geri yüklemeden sonra dosyası eksik fotoğraf varsa ekranda uyarı verilir.

**Haftalık tam + günlük artımlı yedek** (`backend/tools/backup_cli.py`, işletim sisteminin
zamanlayıcısıyla her gece çalışır; web sunucusunu yavaşlatmaz). Haftada bir tam yedek
(`mongodump --oplog`, tek tutarlı an), diğer günler yalnızca o günün değişiklikleri (oplog).
Her adımda o anın içerik özeti kaydedilir; geri yükleme önce geçici bir MongoDB'de yapılır ve
özet birebir tutmazsa hedefe hiçbir şey yazılmaz. Fotoğraflar kasaya bir kez, SHA-256 ile
kopyalanır. NAS ve çevrimdışı disk kopyaları her dosya geri okunarak doğrulanır, hiçbir şey
silinmez. Ayrıntılar ve geri yükleme adımları: [docs/yedekleme.md](docs/yedekleme.md).
Uçtan uca kanıt: `python tools/backup_drill.py` (yalnızca geçici MongoDB ve klasörlerde çalışır).
MongoDB kullanıcıları ve kimlik doğrulama: [docs/mongodb-kimlik-dogrulama.md](docs/mongodb-kimlik-dogrulama.md).

Bu sürümün paketini üretemeyen eski bir sunucudan (ör. önceki barındırma) taşırken:

1. Eski sunucudan veritabanı yedeğini (`.json.gz`) indirin.
2. Yeni sunucuda **Yedek Dosyası Yükle** ile ekleyin, ardından **Geri Yükle**
   (geri yüklemeden önce mevcut verinin otomatik yedeği alınır).
3. Fotoğrafları kopyalayın (eski sunucu yalnızca okunur, tekrar çalıştırılabilir):

```bash
python tools/fetch_photos.py --server https://eski-sunucu --backup yedek.json.gz --user admin
```

### Lisans

Lisanslar Ed25519 ile imzalı JWT'lerdir. Sunucu yalnızca açık anahtarı bilir;
lisans üretmek için gizli anahtar gerekir (`tools/license_issuer.py`, gizli
anahtar asla depoya veya müşteriye verilmez). `LICENSE_ENFORCE=true` olmadıkça
hiçbir özellik kısıtlanmaz; durum `GET /api/license` ile görülür.

## Testler

```bash
cd backend
pip install -r requirements-dev.txt
pytest
```

Testler bellek içi bir veritabanıyla çalışır; gerçek veriye dokunmaz.
