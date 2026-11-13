# CCTV NEXUS Windows kurulumu (hizmet olarak)

CCTV NEXUS iki Windows hizmeti olarak çalışır.

- Bilgisayar açılınca kendiliğinden başlar.
- Kimse oturum açmasa da, Claude ya da başka bir program kapalı olsa da çalışır.
- Kapanır veya yanıt vermez hale gelirse kendini yeniden başlatır.
- İnternet gerekmez: sürüm klasörü Python'u, MongoDB'yi ve bütün paketleri içerir.

## Kurulanlar

| Ne | Ad | Hesap |
|---|---|---|
| Veritabanı hizmeti | `CCTVNexus-MongoDB` (CCTV NEXUS Veritabanı) | `NT SERVICE\CCTVNexus-MongoDB` |
| Uygulama hizmeti | `CCTVNexus-App` (CCTV NEXUS Uygulama) | `NT SERVICE\CCTVNexus-App` |
| Gece yedeği | Görev Zamanlayıcı: "CCTV NEXUS Yedekleme", her gün 03:00 | SYSTEM |

- **Hesaplar:** Her hizmet kendi sınırlı Windows hesabıyla çalışır. Şifresi yoktur ve yalnızca kendi klasörlerine erişir.
- **Başlama sırası:** Uygulama, veritabanından sonra başlar.
- **Hizmet çökerse:** Windows onu 5, 15 ve 60 saniye sonra yeniden başlatır.
- **Uygulama kapanırsa:** Hizmet programı (CCTVNexusService.exe) onu 2 ile 60 saniye içinde yeniden başlatır.
- **Uygulama yanıt vermezse:** Hizmet programı her 30 saniyede bir yanıt verip vermediğini sorar. Arka arkaya 4 soruya yanıt alamazsa uygulamayı kapatıp yeniden başlatır.

### Klasörler

**Program:** `C:\Program Files\CCTV NEXUS\versions\<sürüm>`. `current` bağlantısı etkin sürümü gösterir. Klasörde şunlar vardır:

- uygulama,
- Python 3.12 ve paketleri,
- MongoDB 7.0,
- hizmet programı.

**Veri:** `C:\ProgramData\CCTV NEXUS`

| Alt klasör | İçerik | Kim yazabilir |
|---|---|---|
| `config` | `app.env` (gizli anahtarlar), `mongod.cfg`, `app-service.conf` | yalnızca yöneticiler; uygulama `app.env`'i okur |
| `mongodb\data`, `mongodb\log` | veritabanı dosyaları | veritabanı hizmeti |
| `storage` | fotoğraflar, küçük resimler, uygulama içi yedekler | uygulama hizmeti |
| `backup-sets` | gece yedekleri | yalnızca yedekleme görevi (SYSTEM); uygulama yalnızca okur |
| `logs` | uygulama kayıtları (`app-YYYY-AA-GG.log`, 90 gün) | uygulama hizmeti |
| `tmp` | geçici dosyalar | uygulama hizmeti |

Sıradan Windows kullanıcıları veri klasörüne erişemez. Uygulama hesabı veritabanı dosyalarını okuyamaz. Veritabanı hesabı fotoğraflara ve gizli anahtarlara erişemez.

## Yeni kurulum

1. Sürüm klasörünü (`CCTV-NEXUS-<sürüm>`) sunucuya kopyalayın.
2. PowerShell'i **yönetici olarak** açın ve sürüm klasöründe şunu çalıştırın:

```bash
powershell -ExecutionPolicy Bypass -File install\install.ps1
```

3. İlk admin şifresi `C:\ProgramData\CCTV NEXUS\config\ilk-admin-sifresi.txt` dosyasındadır. Bu dosyayı yalnızca yöneticiler okuyabilir. İlk girişte yeni şifre istenir; girişten sonra dosyayı silin.
4. Diğer bilgisayarların erişmesi için güvenlik duvarı kuralını ekleyin. Bu bir güvenlik ayarıdır; bilgisayarın yöneticisi kendisi çalıştırır:

```bash
powershell -ExecutionPolicy Bypass -File install\firewall.ps1 -Port 8001
```

5. Kurulumu denetleyin:

```bash
powershell -ExecutionPolicy Bypass -File install\verify.ps1
```

Seçenekler:

- `-HttpPort` (varsayılan 8001),
- `-HttpHost` (varsayılan `0.0.0.0` = bütün ağ kartları),
- `-BackupAt` (varsayılan `03:00`),
- `-NoBackupTask`.

## Var olan bir sistemi taşıma

Eski sistemin MongoDB'si **kapalı** olmalıdır. Kaynak klasörler yalnızca okunur, değiştirilmez. Kopya boş klasöre yapılır ve her dosya SHA-256 ile doğrulanır.

```bash
powershell -ExecutionPolicy Bypass -File install\install.ps1 -ImportEnv "<eski backend\.env>" -ImportMongoData "<eski MongoDB veri klasörü>" -ImportStorage "<eski backend\storage>"
```

- **Ayarlar:** `-ImportEnv` gizli anahtarları ve ayarları alır: JWT anahtarı, ad tablosu anahtarı, veritabanı adı, port. Kurulum yollarını yeni klasörlere göre yazar. JWT anahtarı aynı kaldığından açık oturumlar sürer.
- **Port:** MongoDB aynı portla (27017) ve aynı kopya seti adıyla (`rs0`) çalışmalıdır. Kopya setinin üye adresi veri dosyalarında kayıtlıdır.
- **Yedek zinciri:** İstenirse `-ImportBackupSets` ile eski yedek zinciri de taşınır. Taşınmazsa ilk gece yeni bir tam yedek alınır.

## Sürüm yükseltme ve geri alma

- **Yükseltme:** Yeni sürüm klasöründen `install\install.ps1` çalıştırılır.
  - Yeni sürüm `versions` altına kopyalanır.
  - Hizmetler durur, `current` yeni sürüme çevrilir, hizmetler başlar.
  - Veri ve ayarlar yerinde kalır. Kesinti yaklaşık bir dakikadır.
  - Yedekleme görevinin saati ve açık/kapalı durumu ile sağlık denetimi ayarları da korunur; değiştirmek için ilgili parametreyi (`-BackupAt`, `-HealthIntervalSec`, `-HealthFailures`, `-HealthGraceSec`) yeniden verin.
- **Geri alma:** Önceki sürüme dönmek için şunu çalıştırın:

```bash
powershell -ExecutionPolicy Bypass -File "C:\Program Files\CCTV NEXUS\current\install\rollback-version.ps1"
```

Belirli bir sürüme dönmek için `-Version 1.5.0` ekleyin. Eski sürümler `versions` altında durur.

## Kaldırma

```bash
powershell -ExecutionPolicy Bypass -File "C:\Program Files\CCTV NEXUS\current\install\uninstall.ps1"
```

Hizmetleri, görevi ve program dosyalarını kaldırır. **Veri klasörü silinmez.**

## Kayıtlar ve uyarılar

### Uygulama çıktısı

`C:\ProgramData\CCTV NEXUS\logs\app-YYYY-AA-GG.log`. Her satır zaman damgalıdır. `[host]` satırları hizmet programının kendi kayıtlarıdır.

### Windows Olay Günlüğü (Uygulama)

**"CCTV NEXUS Hizmet" kaynağı:**

| Olay | Anlamı |
|---|---|
| 1000 | Hizmet başladı |
| 1001 | Hizmet durdu |
| 1002 | Uygulama hazır |
| 1003 | Uygulama beklenmedik şekilde kapandı (son çıktısıyla) |
| 1004 | Uygulama yanıt vermedi, yeniden başlatıldı |
| 1006 | Başlatılamadı |

**"CCTV NEXUS Yedek" kaynağı:**

| Olay | Anlamı |
|---|---|
| 100 | Yedekleme hatası |
| 101 | Yedekleme uyarısı (ör. harici kopya yok) |

### Sistem günlüğü

"Service Control Manager" olay 7031: bir hizmet çöktü ve Windows yeniden başlattı.

### Veritabanı kaydı

`C:\ProgramData\CCTV NEXUS\mongodb\log\mongod.log`

## Yönetim araçları

Yönetici PowerShell'de, kurulu Python ile çalıştırın:

```bash
cd "C:\Program Files\CCTV NEXUS\current\app\backend"
```

```bash
..\..\runtime\python\python.exe -s tools\backup_cli.py --env-file "C:\ProgramData\CCTV NEXUS\config\app.env" status
```

```bash
..\..\runtime\python\python.exe -s tools\sessions_admin.py --env-file "C:\ProgramData\CCTV NEXUS\config\app.env" list --user admin
```

Sunucu yedeğinden geri yüklemeden önce uygulamayı durdurun: `Stop-Service CCTVNexus-App`. Ayrıntılar: [yedekleme.md](yedekleme.md).

## E-posta (PDF raporları)

Ekranlardaki "E-posta ile gönder" düğmesi, raporun PDF'ini ek olarak gönderir. İnternet olmadan çalışması için kumarhanenin kendi posta sunucusu (SMTP) kullanılır.

1. `C:\ProgramData\CCTV NEXUS\config\app.env` dosyasına şunları ekleyin:
   - `SMTP_HOST`
   - `SMTP_PORT` (varsayılan 587)
   - `SMTP_SECURITY`: `starttls`, `ssl` ya da `none`
   - `SMTP_USER` ve `SMTP_PASSWORD` (gerekiyorsa)
   - `SENDER_EMAIL`
2. Uygulamayı yeniden başlatın: `Restart-Service CCTVNexus-App`.

Ayar yoksa düğme gönderim yapmaz, nedenini söyler; PDF indirme her zaman çalışır. Durum: **Sistem → Sistem Ayarları**.

## Sorun giderme

- **Uygulama açılmıyor:**
  1. `verify.ps1` çalıştırın.
  2. `logs` klasöründeki bugünkü dosyanın sonuna bakın.
  3. Olay günlüğünde 1003 ve 1006 kayıtlarına bakın.
- **Diğer bilgisayarlardan erişilemiyor:**
  - Güvenlik duvarı kuralını kontrol edin (`firewall.ps1`).
  - `app.env` içinde `HOST` değerinin `0.0.0.0` olduğunu kontrol edin.
- **Veritabanı başlamıyor:** `mongodb\log\mongod.log` dosyasına bakın. Disk doluysa veritabanı başlamaz.
