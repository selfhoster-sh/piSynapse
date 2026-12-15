# Liquid Glass araştırması (2026-12-16)

Soru: CSS sadece blur mı verebiliyor, yoksa gerçek "liquid glass" yapılabilir mi?

## Kısa cevap

**Evet, gerçek kırılma (refraction) CSS ile mümkün — ama tek motor yolundan:** SVG `feDisplacementMap` filtresini `backdrop-filter: url(#id)` ile uygulamak. Bu kombinasyon **yalnızca Chromium'da çalışır** (Chrome/Edge/Brave + Android WebView — yani bizim Capacitor hedefimiz tam uyumlu). Safari/Firefox `url()`'i sessizce düşürür; katmanlı yapı kurarsak frosted blur'a degrade olur, kırılmaz.

Kanıt demosu: `~/ui-shots/liquid-demo.html` (+ PNG çıktısı). İçinde: (1) bugünkü frosted glass, (2) specular rim'li kart, (3) SDF'den üretilmiş displacement map'li pill, (4) aynı teknikle küçük buton. Headless Chromium screenshot'ında çizgilerin eleman kenarlarında büküldüğü görülüyor.

## Teknik anatomisi

1. **Displacement map:** Her pikselin R/G kanalları arka planın o pikseli hangi yöne kaydıracağını söyler (128 = nötr). Map; yuvarlak köşeli dikdörtgenin kenar profilinden (signed-distance field + squircle eğrisi) üretilir: merkez düz/nötr, kenarlara doğru içe okuyan vektörler → mercek kenarı hissi. Bizim demoda JS canvas ile anlık üretiliyor (480×76 ve 210×58 için ayrı map).
2. **Filtre zinciri:** `feGaussianBlur (hafif) → feImage (map) → feDisplacementMap` (+ opsiyonel saturate/specular blend). `backdrop-filter: url(#id) blur(2px) saturate(180%) brightness(1.05)`.
3. **Specular rim:** Kenara maskelenmiş degrade stroke / inset highlight'lar — camın "levha" gibi okunmasını sağlayan asıl görsel ağırlık bu; kırılmadan da çalışır, her motorda.
4. **Kromatik aberasyon (opsiyonel):** Displacement 3 geçişte farklı scale'lerle (R/G/B kanalları ayrı) → kenarda renk saçılması. Maliyet 3×.

## Kritik kısıtlar (araştırmadan)

- **Boyut eşleşmesi:** Map eleman boyutuna göre üretilmeli; elemanla birlikte büyüyen filtreler her frame'de yeniden rasterize edilir (mobilde pil/GPU maliyeti). Çözüm: shape değişince (ResizeObserver, debounce'lu) map'i yeniden üret, hareket sırasında dokunma.
- **Backdrop eleman kutusuyla sınırlı:** Filtre, elemanın dışındaki içeriğe erişemez; kenar kaydırma içe doğru örneklemeli (bizim map öyle).
- **Performans:** SVG filtreler GPU-bound. Büyük panellerde tek lens kullanılmamalı (oval bloom yapar); az sayıda, içerik boyutlu, yüzen elemanlarda (composer, butonlar, çipler) kullan.
- **Alpha tuzağı:** Displacement PNG'si alpha=255 olmalı (premultiply, R/G kanallarını sıfırlar yoksa).
- **Güvenli degrade:** Refraction katmanı ayrı pseudo-element/layer olmalı; `url()` içeren tek declaration Safari'de **tüm zinciri** (blur dahil) düşürür. `@supports (backdrop-filter: url(#id))` gate'i şart.

## Bizim için önerilen yol

| Faz | İçerik | Kapsam |
|---|---|---|
| L1 | Specular rim + frost iyileştirmesi (mevcut glass-mode CSS katmanı) | CSS-only, her motorda çalışır, hemen |
| L2 | Composer + send butonu + çiplerde displacement refraction (boyut-başına map üreten küçük JS modülü, ResizeObserver'lı) | Chromium/WebView'de tam etki; Safari/Firefox L1 görünümüne düşer |
| L3 (opsiyonel) | Kromatik aberasyon + pointer-takipli specular ışık | L2 sonrası, ölçerek |

M3 default görünüm korunur; Liquid Glass, mevcut `glass-mode` toggle'ının yeni cildi olur (JS sınıfı aynı, `ps_glass` aynen). Uygulama sırası: M3/apple/gnome varyant seçiminden sonra, ayrı commit serisi olarak `ui-material` üzerinde.

## Kaynaklar

- kube.io — "Liquid Glass in the Browser: Refraction with CSS and SVG" (fizik + SDF map üretimi)
- LogRocket — "How to create Liquid Glass effects with CSS and SVG" (filtre zinciri, specular map)
- WebTricks / HorizonX / meniscus.site — tier'lı yaklaşım (A: SVG displacement Chromium, B: frost fallback, C: WebGL yalnızca hero için), katmanlı degrade deseni
- MDN backdrop-filter uyumluluk verisi (url() desteği ayrımı)
