# Android local-first stores + hızlandırılmış yerel model (2027-01-01)

Bu turda Android uygulaması "çalışıyor ama eksik" durumundan çıkarılıp
telefonda kendi kendine yeten bir uygulamaya yaklaştırıldı: notlar / görevler
/ takvim cihazda SQLite'ta çalışır, bağlı piSynapse sunucusuyla iki yönlü
senkronlanır; yerel model Gallery seviyesine yakın ilk-tur gecikmesine indi.

## Sunucu tarafı

- `POST /stores/sync/device`: cihaz değişikliklerini (`notes`, `tasks`,
  `events`; `uid`, kanonik UTC `updated_at`, `deleted`, canlı alanlar) alır,
  kesinlikle daha yeni olan kazanır (LWW), tüm canlı kayıtları ve
  tombstone'ları döner.
- `store_tombstones` tablosu: `/stores/*` DELETE, MCP/tool silmeleri ve CalDAV
  motoru silmeleri tombstone yazar; canlı yazma tombstone'u temizler. Çekirdek
  tablolar hard-delete kalır (mevcut sorgular değişmez).
- Local store zaman damgaları kanonik `YYYY-MM-DDTHH:MM:SS.ffffffZ` yazılır.
- `POST/PATCH /stores/events` artık `duration_minutes` alanını da dikkate alır
  (ay takvimi formu 30/60/120 dk'yı gönderiyordu, sunucu yok sayıyordu).

## Android (pisynapse-android)

- **LocalStores.kt**: SQLite (`stores.db`) notes/tasks/events; `dirty` +
  `deleted` tombstone; eski `tasks.json` tek seferlik göç; `applySyncResponse`
  sunucu snapshot'ını birleştirir (yerel daha yeni dirty kayıt korunur).
- **Bridge**: `/stores/notes|tasks|events|status|sync` çağrıları native
  yöntemlere bağlanır; `onLocalChange` geri çağrısı hem UI hem LLM araçları
  yazdığında debounce'lu otomatik senkronu tetikler.
- **Araçlar**: 17 ayrı şema yerine 7 kompakt araç (`notes`, `tasks`,
  `calendar`, `save_memory`, `get_datetime`, `get_weather`, `send_email`),
  `action` alanıyla. Hem prefill prompt boyutu hem modelin araç seçme yükü
  azaldı.
- **Model hızı** (TECNO CM5, Helio G99, Gemma 4 E2B `.litertlm`,
  litertlm-android 0.21.0):
  - Gallery incelemesi: Gallery aynı modeli 0.21.0 ile **GPU** üzerinde
    çalıştırıyor; soğuk anahtar `Model on GPU`, yanıtta `4,2 jeton/sn.` ölçüldü.
    Gallery normal modellerde `cacheDir = null` kullanıyor, GPU + MTP
    (ExperimentalFlags.enableSpeculativeDecoding) açık.
  - Uygulama 0.17/CPU + 17 araç + global geçmişle ilk tur 30-100 s
    sürüyordu. Düzeltmeler:
    1. `native-bridge`'in otomatik `logs`u ve native oturumlar arası global
       `_nativeHistory` yerine **oturum başına geçmiş** kullanıldı (yeni sohbet
       artık 0 geçmişle başlıyor; önceki sohbetlerin mesajları yeni sohbete
       sızmıyor).
    2. LiteRT-LM 0.21.0'a geçildi; varsayılan backend **GPU**, MTP açık;
       `cacheDir` (`cache/litertlm`) oluşturulmadan 0.21 hata veriyor —
       düzeltildi. İlk soğuk yükleme ~104 s (2 GB GPU/XNNPACK/MLDrift cache
       üretimi), sonraki açılışlar ~8-10 s; GPU hata verirse otomatik CPU.
    3. Araçlar 17 → 7 kompakt şemaya indirildi (sistem+tools öneki ~32 s
       prefill'den ~12 s'ye).
    4. **Template conversation**: uygulama açılışında sistem promptu + araç
       şemaları `prefillPrefaceOnInit=true` ile bir kez işlenir
       (`templateConversation`, ~13-14 s arka planda). Yeni sohbet bu
       konuşmayı `clone()` eder (8-13 ms). RAG/hafıza bağlamı kullanıcı
       mesajına eklenir, böylece şablon statik kalır.
    5. Ölçüm (aynı telefon, GPU): yeni sohbet "Merhaba" TTFT **3,2 s**
       (önce 12-32 s), decode ~3,4-4,5 tok/s (Gallery 4,2 tok/s ile aynı
       seviye); aynı sohbette ikinci tur TTFT 1,7 s; araç çağrılı turlar
       6-10 s TTFT (araç turu + nihai yanıt).
    6. Native UI'da welcome/aurora marquee animasyonu WebView'ı ~110 fps'te
       render edip boşta ~%126 CPU yakıyordu; native'de aurora/marquee
       duraklatıldı, üretim sırasında blur/animasyonlar kapatıldı — boşta
       CPU ~%6'ya düştü.
  - Yerel model çıktısı `Capacitor/Console` ile logcat'e dökülüyordu; native'de
    console.log/debug/info susturuldu (API anahtarı/sohbet içeriği log'a
    düşmüyor).
- **Ayarlar / onboarding**: native ayar satırları düz metin `label`/`desc`
  alanlarını göstermiyor, ham anahtar (`SYNC_MODE`) basıyordu — düzeltildi;
  web'e özgü `server_origin` / `creds` / `apps` panelleri native'de gizlendi,
  yerine canlı "Sunucu senkronu" kutusu (bekleyen değişiklik, son senkron,
  sayaçlar, "Şimdi senkronize et") eklendi. Onboarding metinleri yerel-öncelikli
  hale getirildi, sunucu adımı bağlantıyı `serverCheck` ile doğruluyor ve
  `SYNC_ALWAYS=on` yapıyor; sistem takvim izni artık istenmiyor (yerel takvim).
- **Test/dağıtım**: `StoreLogicTest.kt` JVM testleri (zaman, RRULE); cihazda
  UI'den not/görev/etkinlik CRUD, model araçlarıyla not/etkinlik oluşturma,
  sunucu → telefon ve telefon → sunucu senkronu, silme tombstone'u uçtan uca
  doğrulandı. Cihaz eski APK farklı debug anahtarıyla imzalı olduğu için bir
  kez kaldırılıp verileri yedekten geri yüklendi; sonrası `adb install -r` ile
  güncellenebilir (v1.1.0, versionCode 2).

## Ek düzeltmeler (v1.1.1)

- **Çoklu oturum önbelleği**: `LlmEngine` artık son `LLM_CONV_CACHE` (varsayılan 2)
  konuşmayı LRU ile bellekte tutar; sekmeler/sohbetler arasında geri dönmek
  yeniden prefill yapmaz.
- **RRULE BYSETPOS**: yerel takvim genişletmesi artık BYSETPOS'u da uygular
  (örn. ayın son iş günü: `FREQ=MONTHLY;BYDAY=MO,TU,WE,TH,FR;BYSETPOS=-1`);
  JVM testi eklendi.
- **Model seçimi + indirme yönetimi**:
  - Onboarding model adımında model seçici (Gemma 4 E2B / 3 1B / 3 270M), HF
    preset veya özel URL ile indirme, ilerleme çubuğu/iptal, ardından
    "Model yükleniyor…" durumu ve otomatik `llmWarm` + yükleme poll'u.
  - Ayarlar → Asistan → **Yerel model** kutusu: seçili model, dosya var/yok,
    bellekte yüklü/hızlandırıcı, hata; "Modeli indir / güncelle" + ilerleme +
    iptal. Model/backend/bağlam ayarı kaydedilince model otomatik bırakılıp
    yeniden ısıtılır (`llmRelease` + `llmWarm`).
  - `ModelDownloader` hedefleri artık kendi dosya adını taşır; HF preset
    indirmek eski `MODEL_URL`'i temizler, özel URL dosyası doğru ada yazılır.
  - `LlmEngine.findModel` seçili preset dosyası yoksa başka modeli yüklemez
    (özel URL varsa en yeni dosyaya düşer); varsayılan `LLM_MODEL` artık
    `gemma-4-E2B-it`.
- **Sıfırdan kurulum / kurulum ekranları (v1.1.1, TECNO CM5)**: uygulama
  kaldırılıp yeniden kuruldu (`pm clear` ile otomatik yedek geri yüklemesi de
  temizlenerek) ve 6 adımlı sihirbaz ekran görüntüleriyle kontrol edildi:
  karşılama, izinler, tanışma, sunucu bağlantısı (opsiyonel, doğrulamalı),
  model seçimi/indirme/yükleme, kısa tanıtım ve ana ekran. Bulunan ve düzeltilen
  görsel/UX sorunları:
  - İzin adımındaki "İzin ver" butonu iki satıra kırılıyordu → `.ob-btn`
    `white-space:nowrap`.
  - Model seçici, `enhanceAllSelects` boş `<select>`'i sardıktan sonra
    doldurulduğu için boş görünüyordu → seçenekler HTML'e statik kondu,
    sonradan değer `_setValueSilent` ile senkronlanıyor.
  - Alt buton her adımda "İptal"/"Başla" diyordu → ara adımlar "Geri"/"Devam",
    indirme iptali "Durdur" (karışıklık yok); model metinleri kısaltıldı.
  - Model yükleme durumu artık `llmWarm` + 1.5 sn poll ile "Model yükleniyor…"
    → "Model yüklü ve hazır ✓"; hata olursa kısa sürede hata gösteriliyor.
  - Ayarlar mobil tam ekran başlığı durum çubuğunun altına taşıyordu →
    `env(safe-area-inset-top)` eklendi.
  - Native ana ekran öneri çipleri (marquee) animasyonu kapatılınca sağdan
    kesiliyordu → native'de statik sarılan (wrap) çip düzeni.
  - Onboarding'de izin adımı atlandıysa uygulama bir sonraki açılışta yine
    mikrofon izni soruyordu → otomatik izin isteme kaldırıldı (yalnızca
    kullanıcı ilgili butona basınca istenir).
  - Tur metnindeki "herkes için iyileştirir" yerel mod için yanıltıcıydı →
    nötr ifade.
  - İlk soğuk GPU yüklemesi ~86 s (GPU/XNNPACK/MLDrift cache üretimi; sonraki
    açılış ~10 s), şablon prefill ~14-23 s; model indirme çok yavaş bağlantıda
    iptal edilebilir ve geri dönüp yerel model dosyasıyla devam edilebilir.
- **Açık kalanlar**: template prefill'i (~14 s) uygulama açılışında arka
  planda; kullanıcı çok erken yazarsa ilk tur eski (yavaş) yola düşebilir.
  MCP sunucu ayarları web arayüzünde yönetilir (native'de ilgili paneller
  gizli).


## Canlı karşılaştırma — RAM temizliği sonrası TECNO CM5 (2027-01-01 21:32)

RAM temizliği (`am kill-all`): MemAvailable 6,86 GB → 7,28 GB, SwapFree 8,13 GB → 8,85 GB.

| | Google AI Edge Gallery (AI Chat, Gemma-4-E2B-it, GPU) | piSynapse Android v1.1.1 (Gemma 4 E2B, GPU+MTP, 7 araç) |
|---|---|---|
| Soğuk model açılışı | 14,6 sn ("Başlatma: 14,6 sn.") | GPU motor 10,6 sn + şablon preface 14,5 sn (arka planda; toplam ~25 sn) |
| Yeni sohbet ilk yanıt | "Merhaba": ~6,6 sn içinde yanıt (uiautomator üst sınırı); özet 4,4 jeton/sn çözümleme, 9,6 jeton/sn ön-doldurma | "Merhaba": TTFT 3,3 sn, toplam 9,8 sn (şablon klonu 9 ms); ikinci tur TTFT 1,6 sn |
| Uzun yanıt ("Kısa bir şiir yaz") | 5,9 jeton/sn çözümleme, 10,3 jeton/sn ön-doldurma | 2. tur: TTFT 1,6 sn, toplam 5,6 sn (~3,2 est. tok/s toplam; ~4,5 tok/s çözümleme) |
| Bellek (model yüklü, iki uygulama birlikte) | ~2,80 GB PSS | ~3,70 GB PSS (WebView + ONNX embedding + şablon/konuşma + ek native kütüphaneler) |
| Araçlar | AI Chat araçsız; MCP/Agent Chat ayrı | 7 kompakt yerel araç (not/görev/takvim/hafıza/hava/saat/e-posta), çevrimdışı, sunucu senkronlu |
| İlk açılış hissi | Daha hızlı: 14,6 sn sonra doğrudan sohbet | 10,6 sn'de model hazır; şablon 14,5 sn arka planda sürerken gönderilen ilk mesaj şablonu bekler (~25 sn) |

Sonuç: çözümleme hızı Gallery seviyesine yakın (4-6 tok/s); Gallery kısa sohbette soğuk açılışta
~10 sn daha hızlı ve ~0,9 GB daha az RAM kullanıyor. Bizim farkımız yerel araçlar + çevrimdışı
not/görev/takvim + sunucu senkronu. Sonraki iyileştirme adayları: embedding modelini ilk
kullanımda tembel yükleme, şablon preface boyutunu küçültme / soğuk açılışta şablonu erteleme,
soğuk açılış durumunu arayüzde gösterme.
