# MongoDB kimlik doğrulama (kullanıcılar ve şifreler)

**Durum:** Test ortamında hazırlandı ve doğrulandı (`tools/backup_drill.py --auth`).
Canlı sunucuda açılması **ayrı onay** gerektirir. Bu belge, onaydan sonra izlenecek adımları anlatır.

Bugün MongoDB yalnızca sunucunun kendisinden (`127.0.0.1`) erişilebilir ve şifre istemez.
Kimlik doğrulama açılınca her program kendi kullanıcısıyla, yalnızca gereken yetkiyle bağlanır.
Örneğin uygulamanın şifresi ele geçse bile denetim kaydı değiştirilemez ya da silinemez.

## Kullanıcılar

| Kullanıcı | Kim kullanır | Yapabilir | Yapamaz |
|---|---|---|---|
| `cctv_admin` | Sistem yöneticisi (bakım) | Her şey (root) | — Şifresi sunucuda bırakılmaz |
| `cctv_app` | Web uygulaması | Kendi veritabanını okur, iş kayıtlarını yazar; denetim kaydına ve e-posta günlüğüne **yalnızca ekler** | Denetim / e-posta kaydını değiştirmek veya silmek, tablo ya da veritabanı silmek, kullanıcı görmek veya yönetmek, başka veritabanı okumak |
| `cctv_backup` | Yedek aracı (`backup_cli.py`) | Her şeyi okur (oplog dahil) | Yazmak |
| `cctv_restore` | Geri yükleme | Uygulama veritabanına geri yükleme yazar | Yalnızca geri yükleme sırasında kullanılır |

Şifreler 32 karakterlik rastgele değerlerdir ve yalnızca `mongo-users.env` dosyasına yazılır.
Araç hiçbir şifreyi ekrana veya günlüğe yazmaz. `*.env` dosyaları depoya girmez (`.gitignore`).

## Canlıda açma adımları (onaydan sonra)

Kesinti yalnızca 5. adımda olur: MongoDB ve uygulama yeniden başlar, yaklaşık 1–2 dakika.

1. **Yedek:** `python tools/backup_cli.py full` ve uygulama içinden bir yedek alın; ikisini de doğrulayın.
2. **Kullanıcıları oluşturun.** Bu adımda kimlik doğrulama henüz kapalıdır; çalışan sistem etkilenmez:
   ```bash
   python tools/mongo_auth_setup.py create --uri "mongodb://127.0.0.1:27017/?replicaSet=rs0" --db cctv_nexus --out <yalnızca yöneticinin erişebildiği klasör>
   ```
3. **Anahtar dosyası.** Replica set için zorunludur (sunucunun kendi iç kimlik doğrulaması).
   - Windows:
     ```bash
     python -c "import secrets,base64;print(base64.b64encode(secrets.token_bytes(48)).decode())" > C:\cctv\mongo\keyfile
     ```
     Dosyayı yalnızca MongoDB hizmet hesabı okuyabilmeli (`icacls`).
   - Ubuntu:
     ```bash
     openssl rand -base64 48 > /etc/mongodb/keyfile
     chown mongodb:mongodb /etc/mongodb/keyfile
     chmod 400 /etc/mongodb/keyfile
     ```
4. **MongoDB ayarı.** `mongod.cfg` dosyasına ekleyin:
   ```yaml
   security:
     authorization: enabled
     keyFile: <anahtar dosyasının yolu>
   ```
   Komut satırından çalıştırılıyorsa `--keyFile <yol>` ekleyin.
5. **Geçiş:**
   1. Uygulamayı durdurun.
   2. MongoDB'yi yeniden başlatın.
   3. `backend/.env` içindeki `MONGO_URL` satırını `mongo-users.env` dosyasındaki `MONGO_URL` (cctv_app) satırıyla değiştirin.
   4. Uygulamayı başlatın.
6. **Yedek aracı:** `BACKUP_MONGO_URL` satırını ayrı bir dosyaya koyun. Bu dosyayı yalnızca zamanlanmış görevin hesabı okuyabilmeli. Aracı `--env-file <dosya>` ile çalıştırın.
7. **Kontrol.** Aşağıdaki komut salt okunurdur, canlıda güvenle çalışır; 15/15 TAMAM beklenir:
   ```bash
   python tools/mongo_auth_setup.py check --env <klasör>/mongo-users.env --db cctv_nexus
   ```
   Ardından uygulamada giriş yapın, bir kayıt girin ve fotoğraf yükleyin. Son olarak `backup_cli.py run` ve `backup_cli.py drill` çalıştırın.
8. **Yönetici şifresi:** `MONGO_ADMIN_URL` satırını dosyadan silin. Şifreyi şifre yöneticisinde ya da kasada saklayın.

## Sorun çıkarsa geri dönüş

1. MongoDB'yi `keyFile` / `authorization` olmadan yeniden başlatın.
2. `.env` içindeki eski `MONGO_URL` satırını geri koyun.
3. Uygulamayı başlatın.

Oluşturulan kullanıcılar veritabanında kalır; zararı yoktur.

## Bakım

- **Şifre yenileme:**
  1. `create --rotate` çalıştırın.
  2. `.env` dosyalarını güncelleyin.
  3. Uygulamayı yeniden başlatın.
- **Uygulamaya yeni tablo eklendiğinde:** tablo `backend/backup.py` içindeki `APP_COLLECTIONS` listesine eklenir ve `create` yeniden çalıştırılır (rol güncellenir). Bir test, kodun kullandığı her tablonun bu listede olduğunu denetler.
- **Listede olmayan tablolar:** uygulama içi geri yükleme bunları (örneğin başka bir programdan kalan bir tablo) yazmaz, adlarını raporlar. Böylece kısıtlı kullanıcıyla geri yükleme yarıda kalmaz.

## Test sonuçları (10 Kasım 2026)

Ölçüm, canlı verinin salt okunur bir kopyasıyla geçici bir MongoDB üzerinde yapıldı (kimlik doğrulama açık): 27/27 kontrol geçti.

- **Yetki kontrolleri (15/15):**
  - Şifresiz bağlantı veri okuyamaz.
  - Yanlış şifre reddedilir.
  - Uygulama denetim ve e-posta kaydını değiştiremez ve silemez.
  - Uygulama tablo silemez, başka veritabanını okuyamaz ve kullanıcıları göremez.
  - Yedek kullanıcısı yazamaz.
- **Veritabanı silme:** Uygulama kullanıcısı veritabanını silemez.
- **Uygulamanın çalışması:** Uygulama kısıtlı kullanıcıyla 821 API çağrısını hatasız yaptı. Fotoğraf, olay, kasa sayımı, uygulama içi yedek ve geri yükleme bunlara dahildir.
- **Yedekleme:** Tam ve artımlı yedekler yedek kullanıcısıyla alındı.
- **Geri yükleme:** Geri yükleme kullanıcısıyla yapıldı; denetim kaydı korundu.
