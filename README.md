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
| CCTV Log | Casino / Hotel / Player kategorilerinde vardiya günlüğü |
| Blacklist | Kara liste kayıtları, global numaralama, 3 fotoğraf, PDF |
| Player Visit | Günlük ziyaretçi sayısı, kişi başı result, yıllık görünüm |
| Dealer Değerlendirme | BlackJack / Card Game / Roulette point hesabı (Dealer Performans tablosu) |
| Manager Takip | Manager giriş–çıkış saatleri, aylık toplam / ortalama, PDF |
| İstatistikler, Değişiklik Geçmişi, Kullanıcılar | Yalnızca admin |

Kullanıcı bazında modül yetkisi, şifre değiştirme, hatalı girişte kilitleme,
otomatik ve elle veritabanı yedeği / geri yükleme mevcuttur.

## Teknoloji

- **Backend:** Python 3.12, FastAPI, Motor (MongoDB), ReportLab (PDF)
- **Frontend:** React 19, Tailwind CSS, Radix UI, Recharts
- **Veritabanı:** MongoDB 7+
- Fotoğraflar ve yedekler `backend/storage/` altında saklanır.

## Kurulum

Gerekenler: Python 3.12, Node.js 20+, MongoDB 7+.

```bash
# Backend
cd backend
python -m venv .venv
.venv\Scripts\activate          # Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt
copy .env.example .env          # değerleri düzenleyin
uvicorn server:app --host 0.0.0.0 --port 8001

# Frontend
cd frontend
npm install --legacy-peer-deps
copy .env.example .env
npm start                       # geliştirme: http://localhost:3000
npm run build                   # üretim: build/ klasörü
```

İlk açılışta `.env` içindeki `ADMIN_USERNAME` / `ADMIN_PASSWORD` ile bir admin
hesabı oluşturulur. İlk girişten sonra şifreyi değiştirin.

Canlı Cash Count bağlantıları sunucu belleğinde tutulduğu için backend **tek
worker** ile çalıştırılmalıdır.

### Ortam değişkenleri (`backend/.env`)

| Değişken | Açıklama |
|---|---|
| `MONGO_URL`, `DB_NAME` | MongoDB bağlantısı |
| `JWT_SECRET` | Oturum imzalama anahtarı (uzun, rastgele) |
| `ADMIN_USERNAME`, `ADMIN_PASSWORD` | İlk admin hesabı |
| `CORS_ORIGINS` | İzin verilen adresler, virgülle (varsayılan `*`) |
| `STORAGE_DIR` | Fotoğraf / yedek klasörü (varsayılan `backend/storage`) |
| `RESEND_API_KEY`, `SENDER_EMAIL` | E-posta gönderimi (isteğe bağlı) |

## Testler

```bash
cd backend
pip install -r requirements-dev.txt
pytest
```

Testler bellek içi bir veritabanıyla çalışır; gerçek veriye dokunmaz.
