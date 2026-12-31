# Xenon Smart X8612

[English](xenon-x8612.md) · **Türkçe**

4.2.8 yazılımlı bir kapta denendi.

| | |
|---|---|
| Tuya ürün kimliği | `mdcksua3gt0y2sl6` |
| Bağlantı | 2,4 GHz Wi-Fi (Tuya 3.3, TCP 6668) ve Bluetooth LE |
| Porsiyon | Ağırlık kuru mamanın boyutuna ve şekline göre değişir; entegrasyon gram değil porsiyon sayısıyla çalışır. |
| Kaptaki öğün sayısı | 10 |
| Motor süresi | 4.2.8 yazılımlı tek cihazda bir porsiyon için yaklaşık 4 saniye gözlendi; üretici teknik özelliği değildir. |

## Veri noktaları

| DP | Tuya kodu | Ne yapar | Değer | Varlık |
|---|---|---|---|---|
| 1 | `meal_plan` | Öğün planı | ham | Sonraki öğün, Öğünleri veren, Son öğünün durumu |
| 2 | `quick_feed` | 1 porsiyon verir | açık/kapalı | Hızlı besle (kapalı gelir) |
| 3 | `manual_feed` | Porsiyon verir | 1-16 | Mama ver, Verilecek porsiyon |
| 4 | `feed_state` | Besleme durumu | `standby`, `feeding`, `done` | Besleme durumu, Son besleme |
| 5 | `feed_report` | Verilen porsiyon | 0-16 | Verilen porsiyon, yalnız internet varken |
| 10 | `battery_percentage` | Pil | %0-100 | Pil |
| 15 | `volume_set` | Ses düzeyi | %0-100 | Ses düzeyi |
| 16 | `voice_times` | Öğün sesinin tekrarı | 0-5 | Ses tekrarı |
| 19 | `fault` | Arızalar | bit | Mama sıkışması, Pil düşük, Arıza kodu |
| 101 | `basic_indicator` | Gösterge ışığı | açık/kapalı | Gösterge ışığı |
| 102 | `auto_feed` | Kabın düğmesinin porsiyonu | 0-16 | Düğme porsiyonu |

**Öğün planı:** öğün başına 5 bayt, base64 ile: günler, saat, dakika, porsiyon, açık (1) ya da kapalı (0). Pazartesi `0x40`, pazar `0x01`, her gün `0x7F`. Boş plan `AA==`.

**Arızalar:** 1 mama sıkışması, 16 düşük pil. Kap boş hazneyi fark etmez.

## Bilmeniz gerekenler

- Besleme, öğünler ve ayarlar internetsiz de çalışır.
- Kap değerleri değişince ya da bulutuna ulaşınca bildirir; ağdan sorularak alınamaz.
- Pil yokken elektrik kesilirse planını korur, saatini kaybeder. Saati Home Assistant Bluetooth'tan verir; bu yüzden **Bağlantı yolu** **Otomatik**'te kalsın.
- Prizdeyken boş pil için yüksek yüzde bildirebilir.
- Telefon uygulaması açıkken Bluetooth bağlantısını tutabilir.
- Ses yükleme desteklenmez: kap kayıtları yalnız kendi uygulamasından alır.
