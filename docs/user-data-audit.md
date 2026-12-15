# Kullanıcı verisi mimarisi denetimi (2026-12-15)

Tetikleyici: "yanlış konum" saha hatası — prompt kullanıcının kişisel
DEFAULT_CITY'sini vaat ederken weather tool'u global env'e baktı ve
hardcoded "London"a düştü. Kullanıcı sordu: şehir dahil tüm kullanıcı
bilgilerinin kaydedilmesi/kullanılması yapısı çok-kullanıcılı yapıda
sorun çıkarır mı, gerekirse sıfırdan mı yapılmalı?

## Mimari (mevcut, doğrulandı)

- **Hesaplar:** `users` tablosu (parola hash'i, is_admin, is_approved) +
  `user_api_keys` (cihaz başına çoklu anahtar) + session cookie
  (`/users/register|login|session|logout`, `revoke_other_sessions`).
- **Kişisel ayarlar:** `user_settings` tablosu (user_id + key → value).
  `PERSONAL_KEYS` = {UI_LANGUAGE, ASSISTANT_USER, DEFAULT_CITY,
  STT_ENGINE, TTS_ENGINE, TTS_VOICE, AUTO_SEND_ON_VOICE,
  AUTO_TTS_ON_VOICE}. Herkes (admin dahil) kendi satırına sahip olabilir.
- **Çözüm zinciri:** `db.effective_setting(user, key)` → kullanıcı satırı
  > canlı global config attr > kod default'u. **Sektör standardının
  birebiri** (Open WebUI: "1. kişinin kendi değeri, 2. instance default'u,
  3. built-in"; Nextcloud: user > app > system değerleri). Sıfırdan
  yapmaya gerek yok — zincir doğru, sorun zincirin *uygulanmadığı*
  yüzeylerdeydi.

## Yüzey denetimi — şehir ve kişisel anahtarlar

| Yüzey | Çözüm | Durum |
|---|---|---|
| Chat prompt (şehir satırı, UI dili) | effective_setting | ✅ doğruydu |
| get_weather tool (dispatcher) | artık effective_setting ile çağıranın şehrini çözüyor | ✅ düzeltildi (`19bc67a`) |
| Sidebar weather widget | artık effective_setting (önce global-only + sessiz Londra tool'da) | ✅ düzeltildi (`19bc67a`) |
| weather.py fallback | hardcoded "London" KALDIRILDI → dürüst hata/None | ✅ düzeltildi |
| STT motor seçimi | istemci endpoint seçiyor (my-settings effective değerleriyle) | ✅ kişisel ayar işleniyor |
| TTS sesi | istemci body'de gönderiyor; yoksa global fallback | ✅ (fallback global, kabul edilebilir) |
| AUTO_SEND/TTS_ON_VOICE | istemci config (my-settings effective) | ✅ |
| /config bootstrap | auth öncesi global değerler döner; auth sonrası my-settings effective | ⚠️ kabul edilebilir (bootstrap), not edildi |
| Bellek / oturumlar / özet / mail cache / NC context / token limiti | tamamı user_id/session scope'lu | ✅ |

## Sonuç

- Kurulumu pas geçmek kök neden değildi: canlıda onboarding kişisel
  DEFAULT_CITY'yi kaydetmişti (prompt Bergama'yı doğru gösteriyordu);
  kaçak, tool'un onu okumamasıydı.
- Mimari sağlam ve sektörle birebir; rebuild YAPILMIYOR. Yapılan iş:
  zincirin uygulanmadığı iki yüzeyi (tool + widget) zincire bağlamak ve
  sessiz yanlış-konum fallback'ini kaldırmak.
- Kalan notlar (düşük öncelik): /config bootstrap'ın auth-öncesi global
  değerleri (bilinçli bootstrap davranışı); TTS server fallback'inin
  global sesi (istemci göndermezse).
