# Yerel depolar + CalDAV senkronu — tasarım notu (2026-12-15, revize)

Yön (kullanıcı düzeltmesiyle): Nextcloud bağlantısını **tamamen kaldırmak
değil** — piSynapse'in kendi hafif, native depoları olsun; telefon
senkronizasyonu CalDAV ile korunsun. NC, zorunlu bağımlılık olmaktan
çıkıp **opsiyonel bir CalDAV ucuna** dönüşür.

## Mevcut durum (denetim)

| Yüzey | Bugün nerede | Modül |
|---|---|---|
| Notlar | Nextcloud Notes REST | `nextcloud_notes.py` |
| Görevler | Nextcloud Tasks (CalDAV VTODO) | `nextcloud_tasks.py` |
| Takvim | Nextcloud Calendar (CalDAV) | `calendar_ops.py` |
| Bellek | **Yerel DB** (`memories`) | zaten yerel — emsal var |
| Mail | Gmail IMAP direkt (uygulama parolası) + Proton (yerel bridge üzerinden IMAP/SMTP alt sınıfı) | `mail.py` |

Yerelde `*_session_map` tabloları var ama içerik tablosu yok; NC kimlik
katmanları (paylaşılan hesap, per-user creds, `bind_nc_context`) yerel
`user_id` kolonuyla kökünden sadeleşir.

## Hedef mimari

**Yerel DB birincil kaynak**, araç arayüzü aynı (model/prompt habersiz):

1. **Faz 1 — Yerel notlar:** `notes` tablosu (id, user_id, title, content,
   timestamps). Dispatcher notes dalı yerel store'a.
2. **Faz 2 — Yerel görevler:** `tasks` tablosu (VTODO alanları).
3. **Faz 3 — Yerel takvim:** `events` tablosu; RRULE metni saklanır,
   genişletme mevcut `recurring-ical-events`/`dateutil` ile.
4. **Faz 4 — CalDAV senkronu (telefon şartı):** iki seçenek, biri seçilecek:
   - **A) Senkron istemcisi:** piSynapse yerel DB ↔ yapılandırılabilir
     uzak CalDAV (NC olabilir, Radicale olabilir, herhangi bir sunucu).
     Mevcut `caldav` istemci kodu yeniden kullanılır; sync durumu
     (ETag/sync-token) tabloda tutulur, çakışmada son-yazan-kazanır +
     çakışma kaydı loglanır.
   - **B) Dahili CalDAV sunucusu:** piSynapse'in kendisi telefonlara
     CalDAV ucu olur (PROPFIND/REPORT/GET/PUT/DELETE, .ics kaynakları,
     mevcut kullanıcı auth'u). Ek servis yok ama protokol yüzeyi titiz
     ister (~2-4 gün, DAVx5/iOS uyumu test ister).
   - Öneri: önce A (mevcut istemciler hazır, NC isteyen NC'ye senkronlar,
     istemeyen hiç kurmaz), B ancak A yetersiz kalırsa.
   - Notlar CalDAV kapsamı dışında: not senkronu WebDAV dosyası olarak
     ayrıca değerlendirilir (Faz 5, opsiyonel).
5. **Faz 5 — Göç:** Tek seferlik import (mevcut NC istemcileriyle Pi'deki
   veri yereldeki tablolara); NC ayarları "uzak CalDAV" olarak yeniden
   etiketlenir, silinmez.

## Mail notu (Hydroxide)

Kullanıcı haklı: Hydroxide (resmi olmayan Proton Bridge) arşivlendi/
durduruldu. Kodda Proton alt sınıfı **yerel bir bridge'e** (herhangi biri:
resmi Proton Bridge veya Hydroxide) localhost IMAP/SMTP ile bağlanıyor;
denenmemiş, opsiyonel yol. Gmail IMAP yolu köprüden tamamen bağımsız ve
canlıda çalışıyor. Karar: Proton alt sınıfı şimdilik olduğu gibi kalır
(bridge'i olan kullanıcıya yarar), bağımlılık yeni kuruluma eklenmez.

## Kazanç / maliyet

- Kazanç: Pi'de NC container'ı şart değil (~1 GB RAM + servis yükü yok);
  çok kullanıcılılık doğal; kurulum tek servis.
- Maliyet: CalDAV senkron motoru (özellikle A'da çift-yönlü sync durumu)
  + RRULE kenar durumları + tek seferlik göç. Telefon senkronu korunduğu
  için "ada" takası yok.

## Tahmin

Fazlar: notlar ~yarım gün, görevler ~yarım gün, takvim ~1-2 gün,
senkron istemcisi ~1-2 gün, göç ~yarım gün. Toplam ~4-6 gün odaklı iş,
faz başına ayrı commit serisi + tam suite + canlı smoke.

Durum: yön onaylandı (2026-12-15, revize hâliyle), uygulama yarınki
oturumda Faz 1 ile başlayacak.


## 2027-01-01 — Telefon için doğrudan senkron (`POST /stores/sync/device`)

CalDAV'a bağımlı olmadan Android uygulaması kendi SQLite depolarında
(notlar/görevler/takvim) çevrimdışı çalışır ve bağlı sunucuyla bu uç
üzerinden iki yönlü senkronlanır:

- İstek: `{"changes": {"notes": [...], "tasks": [...], "events": [...]}}`;
  her kayıt `uid`, `updated_at` (ISO UTC), `deleted` ve canlı alanları taşır.
- Sunucu LWW uygular (kesinlikle daha yeni `updated_at` kazanır), silmeleri
  `store_tombstones` tablosunda saklar; yanıt tüm canlı kayıtları ve
  tombstone'ları (`{"uid", "updated_at", "deleted": true}`) döner.
- Silme uçları (`/stores/*` DELETE, araçlar, CalDAV motoru) tombstone yazar;
  bir uid'e canlı yazma tombstone'u temizler. Böylece web/MCP'de silinen
  kayıt telefonda da silinir, telefonda offline silinen kayıt sunucuda da
  silinir.
- `updated_at` yerel depolar için kanonik UTC (`...%fZ`) yazılır; cihaz
  saat kayması yanıttaki `server_time` ile dengelenir.
- `POST /stores/events` artık `duration_minutes` alanını da kabul eder
  (ay takvimi formu 30/60/120 dk seçimini gönderiyordu).
