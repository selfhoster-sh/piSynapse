# Nextcloud bağımlılığını kaldırma — tasarım notu (2026-12-15)

Kullanıcı yönü: Pi 5 sınıfı cihazlarda Nextcloud (PHP + DB + container'ları)
ağır; piSynapse'in kendi temel not/görev/takvim depoları olsun. Bu, NOTES
Future Plan'daki "Work without Nextcloud" (🟡 Medium) maddesinin fiilen
aktifleşmesidir — tetikleyici: kullanıcı isteği.

## Mevcut durum (denetim)

| Yüzey | Bugün nerede | Modül |
|---|---|---|
| Notlar | Nextcloud Notes REST | `nextcloud_notes.py` |
| Görevler | Nextcloud Tasks (CalDAV VTODO) | `nextcloud_tasks.py` |
| Takvim | Nextcloud Calendar (CalDAV) | `calendar_ops.py` |
| Bellek | **Yerel DB** (`memories` tablosu) | zaten yerel — emsal var |

Derinlik: `tools/dispatcher.py` storage'a bu üç client üzerinden gidiyor;
yerelde `notes/tasks/calendar_session_map` tabloları var ama içerik
tablosu yok. NC kimlikleri (paylaşılan hesap, per-user creds,
`bind_nc_context`, credstore) hatırı sayılır karmaşıklık çıkarıyor — yerel
tablolarda `user_id` kolonu bu sınıfı kökünden siler.

## Tasarım: aynı araç arayüzü, yerel depolar

Tool adları/parametreleri DEĞİŞMEZ (model/prompt habersiz). Dispatcher'ın
arkasındaki depolama değişir:

1. **Faz 1 — Yerel notlar:** `notes` tablosu (id, user_id, title, content,
   created/modified). Dispatcher notes dalı yerel store'a.
2. **Faz 2 — Yerel görevler:** `tasks` tablosu (VTODO alanları: summary,
   due, status, priority, user_id).
3. **Faz 3 — Yerel takvim:** `events` tablosu (summary, start, end, rrule
   metni, user_id). Tekrarlama: RRULE metni saklanır, genişletme mevcut
   `recurring-ical-events`/`dateutil` ile — en riskli/süslü kısım burası.
4. **Faz 4 — Göç + temizlik:** Mevcut NC istemcileriyle tek seferlik
   import aracı (Pi'deki kullanıcı verisi NC'de yaşıyor — taşınmalı);
   sonra NC istemcileri ve ayarları (NEXTCLOUD_URL/USER/PASSWORD,
   credstore NC kısmı) kaldırılır, `caldav` bağımlılığı düşer.

## Kazanç / maliyet

- Kazanç: Pi'de ~1 container + DB yükü yok; kurulum tek servis; çok
  kullanıcılılık doğal (`user_id`); offline-first tutarlılığı (uygulamanın
  geri kalanı zaten yerel).
- Maliyet: Telefonla CalDAV senkronu kaybolur (bilinçli takas — piSynapse
  ada olur); RRULE kenar durumları; mevcut Pi kurulumlarında tek seferlik
  veri göçü gerekir.
- Kapsam dışı: Mail (Hydroxide köprüsü) opsiyonel entegrasyon olarak
  kalır — sohbet+bellek zaten NC'siz çalışıyor, mail de öyle olacak.

## Tahmin

Faz başına 1 commit serisi: notlar ~yarım gün, görevler ~yarım gün,
takvim ~1-2 gün (tekrarlama + göç dahil toplam ~3-4 gün odaklı iş),
her faz tam suite + canlı smoke ile.

Durum: kullanıcı yönü verildi (2026-12-15), uygulama onayı yarınki
oturumda faz planıyla birlikte alınacak.
