# Oturum güvenliği ve admin hesabı

## Nasıl çalışır

- **Oturum kaydı:** Her giriş, sunucuda bir oturum kaydı açar: oturum kimliği, IP adresi, tarayıcı, giriş ve bitiş zamanı. Giriş anahtarı bu kayda bağlıdır; kayıt kapanınca anahtar, süresi dolmasa da **hemen** geçersiz olur. Canlı Cash Count bağlantısı da en geç 60 saniye içinde kapanır; düzenleme sürse bile.
- **Oturumu kapatan olaylar:**
  - Çıkış.
  - Şifre değişikliği: o hesabın **bütün** oturumları kapanır, diğer bilgisayarlar dahil. Değişikliği yapan bilgisayara yeni bir oturum verilir.
  - Admin'in şifre sıfırlaması.
  - Kullanıcının silinmesi.
  - "Açık oturumları kapat" düğmesi.
  - Sunucu yedeğinden geri yükleme: herkes yeniden giriş yapar.
- **Admin girişleri denetim kaydına yazılır:**
  - Başarılı giriş: IP, tarayıcı, oturum kimliği, giriş zamanı.
  - Hatalı şifre.
  - 5 hatalı denemede kilitlenme.
  - Çıkış ve oturum kapatma.
- **Değişikliğin kaynağı:** Her değişiklik kaydında onu yapan oturumun kimliği ve IP'si de bulunur. "Bu işlemi hangi oturum yaptı?" sorusu doğrudan yanıtlanır.
- **Geri yükleme:** Uygulama içinden yapılan geri yükleme şifreleri yedekteki eski hallerine döndürmez, açık oturumlara da dokunmaz. Oturum kayıtları uygulama içi yedeğe girmez.

## Admin hesabının kötüye kullanıldığından şüphelenirseniz

1. **Kullanıcılar** ekranında admin satırındaki **Açık oturumları kapat** düğmesine basın. Bu bilgisayar dışındaki bütün admin oturumları kapanır.
2. Admin şifresini değiştirin. Bu da diğer oturumları kapatır.
3. **Değişiklik Geçmişi**'nde "Oturum" modülüne bakın: girişler IP, tarayıcı ve oturum kimliğiyle görünür.
4. Her yönetici için kişisel bir admin hesabı açın; ortak "admin" hesabını kullanmayın.

**Kimse giriş yapamıyorsa** (şifre bilinmiyor ya da değiştirilmiş), sunucunun kendisinde:

```bash
python tools/sessions_admin.py list --user admin
python tools/sessions_admin.py revoke --user admin
python tools/sessions_admin.py reset-password --user admin
```

- `list`: açık oturumları gösterir.
- `revoke`: bütün oturumları kapatır.
- `reset-password`: geçici şifre ister (iki kez, ekranda görünmez) ve bütün oturumları kapatır. İlk girişte yeni şifre zorunludur.

Konsol aracının her işlemi denetim kaydına "sunucu-konsolu" ve bilgisayar adıyla yazılır.

## Yeni sürüme geçişte

Bu özellikten önce verilmiş giriş anahtarlarının oturum kimliği yoktur ve kabul edilmez. Yeni sürüm başladığında **herkes bir kez yeniden giriş yapar**. Önceden açık kalmış bütün oturumlar böylece kapanmış olur.
