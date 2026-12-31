# Yeni bir mama kabı ekleme

[English](adding-a-feeder.md) · **Türkçe**

Kaplar benzer işleri farklı veri noktalarıyla (DP) yapar. Bir kabı desteklemek için hangi numaranın ne yaptığını bilmek yeterlidir.

## Kabınızın eklenmesini isteme

QR kod ile kurulumu deneyin. Kap desteklenmiyorsa ekranda ürün kimliği ve veri noktası listesi çıkar. Bunları ve kabın marka modelini yazıp bir [kayıt](https://github.com/trkenankement/smart-pet-feeder/issues) açın. **Cihaz kimliğini ve yerel anahtarı paylaşmayın.**

## Kodla ekleme

1. `custom_components/smart_pet_feeder/models/` içinde kap için bir dosya açın. Örnek: [`xenon_x8612.py`](../custom_components/smart_pet_feeder/models/xenon_x8612.py)
2. Yalnız kapta olan özellikleri yazın. Yazılmayan özellik için varlık oluşmaz. Kabın hiç bildirmediği arıza bitinin yerine `None` yazın.
3. Modeli `models/__init__.py` içindeki `MODELS` listesine ekleyin.
4. Kabı `docs/feeders/` altında anlatın.

Kap ürün kimliğiyle tanınır, benzerliğe bakılmaz: aynı numara başka bir kapta başka iş yapabilir. Numaralara [Tuya Local](https://github.com/make-all/tuya-local) cihaz tanımlarından bakabilirsiniz.
