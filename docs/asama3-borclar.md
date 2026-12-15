# Aşama 3 — Eski borç envanteri (2026-12-15)

NOTES.md'in tamamı (chronology + Future Plan + Known Limitations + FC Roadmap) tarandı. Amaç: her açık maddeyi sınıflandır, öncelikle ve R5 audit-kuralına göre durumunu netleştir. Bu bir envanter dokümanıdır — madde kapanmadan NOTES'ta üstü çizilmez.

Sınıflar: **A** hazır/işin-içinde (tetikleyici var) · **B** kullanıcı kararı/aksiyonu bekler · **C** dış olay bekler (Pi dönüşü, indirme, browser) · **D** R5 kuralına takılı (yazılı tetikleyici şart) · **E** bayat/superseded — kapatma önerisi.

## A — Hazır / işin içinde

| Madde | Durum | Not |
|---|---|---|
| Aşama 2 parite maddeleri (3/2/1) | ✅ Bitti (`874b766`, `c6f0c34`, `0a9c6ba`) | NOTLAR: e2b parite gözlemi + Pi reconcile kalıyor |
| piServe litert-0.20 uyumluluk fix'leri | ✅ Bitti (`2f6dc1b`, `4fb424a`, `0a9c6ba`) | Pi yükseltmesinin ÖN ŞARTI |
| UI Material 3 redesign | 🔄 Agent çalışıyor (`ui-material` dalı) | Adım adım; kanıt ilkesi aktif |
| e2b/Ollama pull | 🔄 Arka planda | Bağlantı düzelince; inince Madde 2/1 + leak gözlemleri |

## B — Kullanıcı kararı/aksiyonu bekliyor (NOTES "awaiting the user" kayıtları)

| Madde | Kayıt | Not |
|---|---|---|
| Secret rotation (Gmail app-password, Nextcloud, API key) | 2026-09-09 fix-plan | Yedekleme sonrası tek oturumda yapılabilir |
| Backup encryption kararı (gpg/age) | 2026-09-09 | — |
| Pi'de servis restart + "her şeyi aktive etme" | 2026-11-16 | Pi yanında olunca; reconcile + upgrade ile birleştirilebilir |
| Per-user mail hesapları | 2026-09-09 | Şifreli credential store = mimari onay şart |
| Glass mode'un akıbeti | 2026-12-15 (bu ay) | Kullanıcı: "hoşuma gidiyor ama default hedefim değil" — M3 bitince ayrı oturum |
| Reentrant write lock (`_write_with_retry` window) | 2026-11-18 | Mimari değişiklik → açık onay şart |

## C — Dış olay bekler

| Madde | Beklenen | Not |
|---|---|---|
| THINK_EFFORT_PICKER restore | Pi + litert-lm 0.20 yükseltmesi + e2b staircase teyidi | Laptop kanıtı tamam (`4fb424a` NOTES) |
| Pi history reconcile (`879de37..12d2dee` push'sız) + litert-lm yükseltme | Pi'nin geri dönmesi | Yükseltme öncesi piServe fix'ler şart (yapıldı) |
| Doubled-brace/diacritics tool-call bug — gerçek fix | Pi yükseltmesi | 0.20'de parser davranışı değişmiş olabilir → yükseltme sonrası senaryo tekrar test edilmeli (#4) veya client-side parsing (#5) ayrı oturum |
| C1/C2 (UI hardcoded literals → STRINGS) + C10 (ölü STRINGS key'leri) | Çalışan bir browser | UI agent'ın Playwright kurulumu başarılı olursa HEMEN yapılabilir — koordinasyon notu: `ui-material` dalında UI değişiyor, bu iş agent sonrası main'e |
| Latency pass 3 (derin prompt/tool-schema kırpma, live A/B) | Pi'de canlı A/B | 25-27s → 10-12s hedefi sürüyor; şimdi daha iyi tetikleyici var (measured metric) |

## D — R5 kuralına takılı (yazılı tetikleyici = şikayet veya ölçülmüş metrik; "nice to have" yetmez)

| Madde | Öncelik notu |
|---|---|
| Prometheus metrics / structured logging | Tetikleyicisiz askıda |
| Redis session cache | Tetikleyicisiz askıda |
| JWT multi-user auth | Tetikleyicisiz askıda; mevcut API-key + user-scoped model çalışıyor |
| Proactive features (morning briefing, push) | Fikir aşamasında; R5'ten öte ürün kararı |

## E — Bayat/superseded — kapatma önerisi (üstünü çizme tarihi: onay ile)

| Madde | Gerekçe |
|---|---|
| FC Roadmap #3 (FunctionGemma 270M router, "DECIDE") | 2026-08-24'ten beri hareketsiz; sonraki intent çalışması (embedding + corpus) yönü değiştirdi — kapatma önerisi |
| FC Roadmap #6 (ollama docs audit "ONGOING") | Aşama 2 dual-backend çalışması bunu fiilen kapsadı — kapatma önerisi |
| FC Roadmap #7 (ollama constrained benchmarks "WITH #1") | Ollama'da constrained decoding yok (2026-12-15 teyit: "schemas are advisory") — madde yanlış varsayıma dayanıyor — kapatma önerisi |
| "Frontend modularization (split monolithic index.html)" | JS donmuş M3 redesign ile ÇAKIŞIR; redesign sonrası yeni karar (modularization ayrı bir mimari oturum) — not düşüldü, madde açık kalır ama sırası redesign sonrası |
| Docker compose yeniden değerlendirmesi (R6) | R6 kararı net: clean-install doğrulanana kadar yok — zaten kayıtlı, değişiklik yok |

## Yeni aktif maddeler (kullanıcı tetikleyicisi, 2026-12-15)

- [ ] **Token-baskı-duyarlı özet tetikleyicisi (APPROVED 2026-12-15)** — mevcut özetleyici MESAJ SAYISI'na bakıyor (`HISTORY_LIMIT=12`/batch 5); uzun tool çıktılı oturumlar az mesajla bile taşabiliyor (Madde 1 smoke kanıtı). İyileştirme: tetikleyiciye gerçek prompt-token sayısını bağla (piServe `Engine.tokenize` usage bloğu + ollama `prompt_eval_count` — her ikisi de kesin) → taşmaların çoğu kökten önlenir; Madde 1'in reaktif shrink'inin proaktif ayağı. **Uygulama sırası (onaylı):** (1) usage plumbing backend-only (piServe additive usage + app capture; JS yok), (2) bu tetikleyici, (3) UI gauge redesign sonrası.
- [ ] **Kullanıcılar-arası PAYLAŞIM** (yeni ihtiyaç) — birden fazla gerçek kullanıcı var; aralarında içerik paylaşmak (not? takvim? oturum?) şu an hesap değiştirmekten geçiyor — görünürlük kuralında paylaşım mekanizması yok. Bu bir auth/JWT sorunu DEĞİL, uygulama katmanı özelliği (madde bazlı paylaşım veya ortak alan + RO/RW izinleri). JWT değerlendirildi ve PARK EDİLDİ (register/login/session-cookie/device-key/admin-onay zaten var; tek süreçli Pi'de cookie→token takası kâr etmiyor). Ürün kararı bekler: hangi varlıklar, hangi granülerlik, hangi izinler.
- [ ] **Onboarding screen (tetikleyici AKTİF)** — Future Plan'daki 🔴 High satırının yazılı tetikleyicisi geldi: kullanıcı yeni-kullanıcı sürtünmesini adıyla söyledi (çok kullanıcılı hane). Kapsam: yeni kullanıcı sunucu adresine nasıl ulaşır, kayıt olur, tek başına başlar.

## Öncelik önerisi (sıradaki ilk 3)

> **Güncelleme (2026-12-15, kullanıcı):** Pi dönüşü paketi SÜRESİZ ASKIDA — Pi başka şehirde unutuldu. E sınıfı kapatmalar onaylandı ve NOTES'a işlendi (FC Roadmap #3 router-kararı kapandı, fine-tuning planı Future Plan'a taşındı; #6/#7 kapandı; #5'in "done" iddiası stale bulundu ve düzeltildi). Sonraki odak: D sınıfı değerlendirmesi (JWT öncelikli) + FunctionGemma fine-tune fizibilite (GPU uygun; veri Pi'de).

1. ~~**Pi dönüşü paketi**~~ ⛔ süresiz askıda (Pi uzakta).
2. **UI redesign'un tamamlanması + üç varyant denemesi** (kullanıcının aktif isteği) — bitince C sınıfındaki C1/C2/C10 browser işleri de açılır.
3. **B sınıfı kullanıcı aksiyonları** (secret rotation + backup encryption) — Pi erişimi geri gelene kadar erteli; JWT/D sınıfı değerlendirmesi aktif odağa geçti.

Açık ama önceliksiz: Retry button (🟡), Session search (🟡), Onboarding screen (🔴 — yeni kullanıcı deneyimi istendiğinde tetiklenir), HTTPS/mikrofon (🟡, Known Limitations Option A-D hazır), Nextcloud'suz mod (🟡).
