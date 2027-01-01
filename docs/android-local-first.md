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

## Açık noktalar / sonraki adımlar

- Eski oturumları yeniden açmak ilk seferde geçmiş prefill'i nedeniyle yavaş
  olabilir (konuşma başına LRU önbellek eklenebilir).
- Template prefill'i (~14 s) uygulama açılışında arka planda; kullanıcı çok
  erken yazarsa ilk tur eski (yavaş) yola düşer.
- Yerel takvimde RRULE alt kümesi desteklenir (DAILY/WEEKLY/MONTHLY/YEARLY +
  COUNT/UNTIL/INTERVAL/BYDAY/BYMONTH/BYMONTHDAY); BYSETPOS sunucuda olduğu
  gibi kabul edilir ama genişletmede uygulanmaz.
- MCP yazma araçları + Ayarlar'daki Bağlı uygulamalar (MCP) web'de canlı;
  telefonda MCP sunucu ayarları web arayüzünde yönetilir (native'de ilgili
  paneller gizli).
