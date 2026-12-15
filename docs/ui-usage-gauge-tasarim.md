# UI: Token kullanımı + bağlam doluluk + özet görünürlüğü — tasarım (2026-12-15)

Kaynak: kullanıcı tarafından yaptırılan dış araştırma (SillyTavern / Open WebUI / LM Studio / ChatGPT-Claude-Gemini / agent UI desenleri; Dartmouth Chat'in özet UI'ı en olgun örnek). Aşağıda mühendis doğrulaması + kod gerçeklerine uyarlanmış uygulama-ready tasarım.

## Mühendis doğrulaması (kod gerçekleri, 2026-12-15)

1. **USABLE düzeltildi:** Claude önerisi RESERVE=1024 varsaymıştı. Bizim gerçek: `trim_messages_for_context` reserve'u `min(LLM_MAX_OUTPUT_TOKENS=4096, ctx//4=2048)` = **2048** → USABLE = 8192 − 2048 = **6144**. Merdiven aşağıda buna göre hesaplandı.
2. **ÖNEMLİ BOŞLUK — özetleme TOKEN değil MESAJ SAYISI ile tetikleniyor:** `_update_summary` → `get_messages_to_summarize(HISTORY_LIMIT=12, SUMMARY_BATCH_SIZE=5, SUMMARY_EARLY_TRIGGER=6)` — yani özet, bağlam baskısına değil mesaj adedine bakar. Uzun tool çıktılı oturumlar Madde-1 smoke'unda kanıtlandığı gibi **adet az olsa bile taşabilir**. Sonuç: (a) chip'in "otomatik özet" davranışı mevcut backend'de YOK — chip v1'de bilgilendirici + "Şimdi özetle" manuel aksiyonu olmalı; (b) **token-baskı-duyarlı özet tetikleyicisi** ayrı bir backend iyileştirmesi olarak önerilir (overflows'ların çoğunu kökten önler — Madde 1 ile aynı hikayenin proaktif ayağı).
3. **Sayılar tahmin değil, KESİN olabilir:** piServe'te `Engine.tokenize` (cap-detection'ta kanıtlandı) prompt token'larını birebir sayar; Ollama `/api/chat` zaten `prompt_eval_count`/`eval_count` döner. "Tahminidir" notu yalnızca composer taslağı tahmini için geçerli.
4. Gizlilik notu geçerli: tam geçmiş DB'de kalır, model özet + son mesajları görür ✓.
5. `GET /sessions/{id}/summary` = yeni endpoint (ürün onaylı işin parçası). SSE `context`/`summary` event'leri mevcut event stilimize (gen_retry/tool/confirm) tam oturur.

## Eşik merdiveni (USABLE=6144'e göre)

| Durum | USABLE % | Token | Görünüm | Davranış |
|---|---|---|---|---|
| Boş | 0 mesaj | — | Chip gizli | — |
| Normal | <50% | <3072 | Sadece halka, nötr (on-surface-variant) | — |
| Bilgi | 50-69% | 3072-4239 | Halka + "%62", primary | — |
| Heads-up | 70-74% | 4240-4546 | tertiary tonu + banner (oturumda bir kez) | "Şimdi özetle" önerisi |
| Kritik | ≥75% | ≥4547 | primary-kalıcından error'a kayma | Öneri + özet yoksa uyarı |
| Taşma | ≥100% | ≥6144 | Gönderimi uyaran açıklama | "Kısalt / yeni sohbet" |

Histerezis: banner eşik geçişi başına oturumda bir kez; kullanım %60 altına inince sıfırlanır. (Not: tabloda ayrı "Özetleme" kademesi yok — mevcut backend adet-tetikli olduğu için otomatik-özet kademesi, 2. maddedeki backend iyileştirmesi yapılırsa eklenir.)

## Öğeler / yerleşim

- **Context chip**: composer yardımcı satırı sağında; halka (20px) + metin; mobilde de görünür (hover'a bağlı DEĞİL — Capacitor). `<button>` 48px hedef, `role="meter"` + aria-valuenow/min/max + aria-valuetext ("%62, ~3.8k / 6.1k token").
- **Detay popover/sheet** (chip'e tıkla; mobil bottom sheet, masaüstü popover): segmentli çubuk — Sistem+araçlar · Sohbet özeti · Son mesajlar · Yanıt payı · Boş; n/N sayıları; "Şimdi özetle"; alt notta tahmin uyarısı (yalnız taslak tahmini için).
- **Heads-up banner**: composer'ın üstünde, M3 surface-container-high, kendi satırı (akış alanına binmez). Eylemler: Şimdi özetle / Kapat. `aria-live="polite"` yalnız eşik geçişlerinde.
- **Özet ayırıcı**: transcript içinde son özetlenen mesajın altında, tek satır (balon değil), `role="separator"` + odaklanabilir buton: "14 mesaj özetlendi · 3,4k → 0,6k token · Özeti göster". Soluklaştırma: opacity yerine on-surface-variant rengi (AA korunur), ayarla kapatılabilir.
- **Özet detay sheet'i** (mobil bottom / masaüstü sağ side ~360px, confirm modallarından ayrı): özet metni (varsayılan 4 satır daraltılmış), boyut değişimi + %, özete giren mesaj sayısı + aralık, aynen korunan son k mesajlar, dışarıda kalanlar (yalnız backend gerçekten biliyorsa — bilmiyorsa satır KONMAZ), süre; eylemler: Kopyala, Yeni sohbette kullan, (ileride) Düzenle.
- **Sidebar rozeti**: session satırında 16px history ikonu ("Bu sohbet özetlendi"; memory kartlarıyla karıştırma — özet sohbet-i, memory sohbetler-arası).
- **"Araç sonucu kısaltıldı" chip'i**: mevcut tool-status satırında inline — Madde 1 kompaksiyonunun UI karşılığı (frontend'de gen_retry "sıkıştırılıp deneniyor" etiketi zaten var; bu chip onu kalıcılaştırır).

## Microcopy (TR / EN)

| Öğe | TR | EN |
|---|---|---|
| Chip | Bağlam %62 | Context 62% |
| Popover başlığı | Bağlam kullanımı | Context usage |
| Segmentler | Sistem ve araçlar · Sohbet özeti · Son mesajlar · Yanıt payı · Boş | System & tools · Conversation summary · Recent messages · Reply reserve · Free |
| Tahmin notu (taslak) | Yaklaşık değer. Yalnız sayılar gösterilir, içerik asla. | Approximate. Only numbers, never content. |
| Heads-up banner | Bağlam doluyor (%72). Eski mesajları şimdi özetleyebilirsin. | Context is filling up (72%). You can summarize older messages now. |
| Özetleniyor | Sohbet özetleniyor… yanıt biraz gecikebilir. | Summarizing the conversation… the reply may take a moment. |
| Bitti (toast) | Özetlendi: 3,4k → 0,6k token | Summarized: 3.4k → 0.6k tokens |
| Ayırıcı | 14 mesaj özetlendi · 3,4k → 0,6k token · Özeti göster | 14 messages summarized · 3.4k → 0.6k tokens · View summary |
| Sheet satırları | Özete giren: 14 mesaj · Aynen korunan: son 6 mesaj · Dışarıda kalan: {kategoriler} | Folded in: 14 messages · Kept verbatim: last 6 · Left out: {categories} |
| Geçmiş notu | Tam sohbet geçmişin bu cihazda kalır; model yalnızca özeti ve son mesajları görür. | Your full chat stays on this device; the model only sees the summary and recent messages. |
| Özet başarısız | Özetleme başarısız. Sohbet tam geçmişle sürüyor, bağlam daha çabuk dolabilir. | Summarization failed. The chat continues with full history; context may fill up sooner. |
| Kritik | Bağlam neredeyse dolu (%93). Göndermeden önce özetlemeni öneririz. | Context is almost full (93%). Consider summarizing before sending more. |
| Taşma | Bu mesaj bağlama sığmıyor. Kısalt ya da yeni sohbet başlat. | This message doesn't fit in the context. Shorten it or start a new chat. |
| Araç çıktısı | Araç sonucu kısaltıldı (baş ve son korundu) | Tool result shortened (head and tail kept) |

## Hareket / M3 / performans (özet)

- Dolum: `scaleX` (origin sol) ~300ms `cubic-bezier(0.2,0,0,1)`; ton değişimi iki katman opacity crossfade ~150ms; banner `translateY(8px)→0` ~250ms; sheet spring `translateY(100%)→0`. reduced-motion: hepsi anında/sadece opacity.
- M3 notu: "warning" rol yok → tertiary veya `--md-ext-color-warning`. `prefers-contrast: more`: track+chip'e net kenarlık. Renk tek başına anlam taşımaz (ikon+metin).
- Performans: chip yalnız tur sonunda ve özet olaylarında güncellenir (token başına değil); taslak tahmini yalnız >500 karakterde 300ms debounce, "~" öneki. Blur yok.
- Gizlilik: hiçbir yüzeyde içerik yok; özet metni olaya gömülmez, sheet açılınca ayrı istekle çekilir, kapanınca DOM'dan silinir; ekran okuyucu yalnız sayı duyurur.

## Backend event şeması (öneri → bizim düzenimize uyarlı)

```json
// tur sonunda (SSE)
{"type":"context","used":5120,"ctx":8192,"reserve":2048,
 "segments":{"system_tools":1900,"summary":620,"recent":2600},"estimated":false}
{"type":"summary","status":"start|done|failed",
 "folded_msgs":14,"folded_range":["id1","id14"],"kept_msgs":6,
 "tokens_before":3400,"tokens_after":620,"duration_ms":13800}
// özet metni olayda DEĞİL:
GET /sessions/{id}/summary
```

- `used`/`segments` litert'te `Engine.tokenize` ile kesin; ollama'da `prompt_eval_count` kesin. `dropped` alanı summarizer gerçekte bilmiyorsa İSTEĞE BAĞLI (bilgi yarısı uydurma olmasın).
- Uygulama notu: SSE + yeni endpoint = ürün değişikliği → kullanıcı onayıyla ayrı iş serisi; frontend JS değişimi gerektirdiğinden UI redesign'ın JS-donmuş penceresinden SONRA yapılır (veya redesign'la koordineli).

## Açık kararlar (uygulamadan önce)

1. Token-baskı-duyarlı özet tetikleyicisi backend iyileştirmesi yapılacak mı? (önerilir — taşmaların çoğunu önler; ayrı madde olur)
2. "Şimdi özetle" manuel aksiyonu: v1'de var (adet-tetikli dünyada tek güvenli seçenek).
3. Uygulama sırası: redesign sonrası mı, redesign'la paralel mi (JS dokunma gerektiğinden paralelde çakışma riski var)?
