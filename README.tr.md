# Smart Pet Feeder

[English](README.md) · **Türkçe**

[![Testler](https://github.com/trkenankement/smart-pet-feeder/actions/workflows/tests.yml/badge.svg)](https://github.com/trkenankement/smart-pet-feeder/actions/workflows/tests.yml)
[![Lisans: MIT](https://img.shields.io/badge/lisans-MIT-blue.svg)](LICENSE)

Akıllı kedi ve köpek mama kaplarını Home Assistant'tan, ev ağı ve Bluetooth üzerinden yönetin. Kurulumdan sonra bulut gerekmez.

## Özellikler

- **Öğünler:** saat, porsiyon ve günleriyle 10 öğüne kadar. Tek pencerede eklenir, düzenlenir, durdurulur ve silinir.
- **Öğünleri kim versin:** kap, Home Assistant ya da Otomatik. Otomatik, pil azalınca öğünleri Home Assistant'a geçirir.
- **Elle besleme:** porsiyonu seçip düğmeye basın. Komut yalnız bir kez gönderilir; bağlantı yoksa sonraya bırakılmaz.
- **Kaçan öğün fark edilir:** her öğün denetlenir. Home Assistant yeniden başlarken öğünleri kap üstlenir; elektrik ya da bağlantı kesintisinde kaçan öğün geç verilebilir.
- **Durum:** beslenme anı, son besleme, sonraki öğün, son öğün verildi mi.
- **Ayarlar:** öğün sesinin düzeyi ve tekrarı, gösterge ışığı, kabın düğmesinin porsiyonu.
- **Uyarılar:** mama sıkışması ve düşük pil, kap bildirirse.
- **Hatırlatmalar:** nem alıcı değişimi ve kabın temizliği, 7–90 günde bir ya da hiç.
- **İnternetsiz çalışır:** ağ kesilince Bluetooth devreye girer ve kabın saatini doğru tutar.
- **Diller:** Türkçe ve İngilizce.

Görünen özellikler kabınızın yapabildiklerine göre değişir.

## Desteklenen kaplar

| Marka | Model | Ayrıntı |
|---|---|---|
| Xenon Smart | X8612 | [Veri noktaları ve davranışı](docs/feeders/xenon-x8612.tr.md) |

Kabınız listede yok mu? [Yeni kap ekleme](docs/adding-a-feeder.tr.md)

## Bilinen sınırlar

- **Ses kaydetme ve yükleme desteklenmez.** Bunun için telefon uygulamasını kullanın. Ses düzeyi ve tekrarı Home Assistant'tan ayarlanır.
- Pil ve arıza, kap bildirene kadar "bilinmiyor" görünebilir.
- Kap prizdeyken pil yüzdesi yanlış olabilir.
- QR kod ile kurulum gerçek hesapla henüz denenmedi. Elle kurulum denendi.

## Kurulum

Home Assistant 2026.12 veya üstü gerekir. Kap önce Smart Life ya da Tuya Smart uygulamasına eklenmiş olmalı.

1. Home Assistant'ta **Ayarlar → Marketplace → Bağlantıdan ekle (Add from link)** yolunu izleyin. `https://github.com/trkenankement/smart-pet-feeder` adresini girip **Ekle**'yi seçin. İstenirse GitHub hesabınızı bağlayın ve tür olarak **Entegrasyon**'u seçin. **Smart Pet Feeder**'ı açıp yükleyin; Home Assistant isterse yeniden başlatın.
2. **Ayarlar → Cihazlar ve hizmetler → Entegrasyon ekle → Smart Pet Feeder** yolunu izleyin.

Adım adım: [kurulum rehberi](docs/installation.tr.md) · [Değişiklikler (İngilizce)](CHANGELOG.md)

## Teşekkür

Yerel bağlantı [tinytuya](https://github.com/jasonacox/tinytuya) ile kurulur. Bluetooth protokolünde [ha_tuya_ble](https://github.com/PlusPlus-ua/ha_tuya_ble) (MIT) izlendi. [Üçüncü taraf bildirimleri](THIRD_PARTY_NOTICES.md).

Bu proje Tuya ya da herhangi bir mama kabı markasıyla bağlantılı değildir.
