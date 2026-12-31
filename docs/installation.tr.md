# Kurulum

[English](installation.md) · **Türkçe**

## Gerekenler

- Home Assistant 2026.12 veya üstü
- [Desteklenen bir mama kabı](../README.tr.md#desteklenen-kaplar)
- Kabın önce Smart Life ya da Tuya Smart uygulamasına eklenmiş olması. Yerel anahtarı kaba bu adım verir; anahtar olmadan yerel bağlantı kurulamaz.

## Dosyaları koyma

**Marketplace ile (önerilen):** Home Assistant 2026.12, [Marketplace](https://www.home-assistant.io/integrations/marketplace/) özelliğini içerir. Bu, topluluk tarafından geliştirilen bir entegrasyondur; Home Assistant'ın resmî entegrasyonu değildir.

1. Yönetici olarak **Ayarlar → Marketplace** bölümünü açın; topluluk içeriği uyarısı gösterilirse inceleyin.
2. Sağ üstteki **Bağlantıdan ekle (Add from link)** seçeneğinde GitHub bağlantısı olarak `https://github.com/trkenankement/smart-pet-feeder` adresini girin.
3. **Ekle**'yi seçin. İstenirse GitHub hesabınızı bağlayın. Tür seçmeniz gerekirse **Entegrasyon**'u seçip yeniden **Ekle**'ye basın.
4. **Smart Pet Feeder**'ı açıp yükleyin; Home Assistant isterse yeniden başlatın.

**Elle kurulum:** [son sürümün](https://github.com/trkenankement/smart-pet-feeder/releases/latest) kaynak kodunu indirin, içindeki `custom_components/smart_pet_feeder` klasörünü Home Assistant'ın `/config/custom_components/` klasörüne kopyalayın ve Home Assistant'ı yeniden başlatın.

Kap Tuya Local ya da LocalTuya'da kuruluysa önce orada **devre dışı bırakın**. Silmeniz gerekmez. Kap tek bir yerel bağlantı kabul ediyor olabilir.

## QR kod ile (kolay)

Sorun çıkarsa elle kurun.

1. **Ayarlar → Cihazlar ve hizmetler → Entegrasyon ekle → Smart Pet Feeder → QR kod okut**
2. Uygulamadaki **Ben → Ayarlar → Hesap ve Güvenlik → Kullanıcı Kodu** değerini girin.
3. Ekrandaki QR kodu uygulamanın tarayıcısıyla okutup onaylayın, sonra **Gönder**'e basın.
4. Kabı seçin. Adresi ağda aranır; bulunamazsa modeminizden bakıp girin.

Tuya girişi yalnız kabın anahtarını almak için bir kez kullanılır, saklanmaz.

## Elle

IP adresi, cihaz kimliği ve yerel anahtar elinizdeyse **Bilgileri elle gir** seçeneğini kullanın.

## Kurulumdan sonra

- Kabın IP adresini modemde sabitleyin.
- **Öğünler** düğmesi entegrasyon sayfasındadır; öğünler açılan pencerede eklenir, düzenlenir ve silinir, **Kaydet** hepsini birden uygular. Liste başta boştur; kap planını ancak ilk plan öğünü başlarken bildirir ve liste o zaman dolar. Beklemeden öğün eklerseniz liste kaptaki eski planın yerine geçer.
- Telefon uygulamasından yapılan plan değişikliği, kap bildirince listeye işlenir. Öğünleri Home Assistant verirken Home Assistant'taki liste geçerlidir.
- **Öğünleri kim versin?** Entegrasyonun dişli simgesinden seçilir. *Otomatik*: pil sınırın (başta %20) altına inince ya da kap pil düşük deyince Home Assistant, sınırın 10 puan üstüne çıkınca yeniden kap verir. *Home Assistant* verirken kaptaki plan kapalıdır; Home Assistant kapanmadan ya da yeniden başlamadan önce ve entegrasyon devre dışı bırakılırken ya da kaldırılırken yeniden açılır.
- **Kaçan öğün geç verilsin mi?** aynı sayfadadır. Elektrik ya da bağlantı kesintisinde geçerlidir. Öğün iki kez verilmez: komut bir kez gönderildikten sonra yinelenmez.
- **Entegrasyonu kap bağlıyken silin.** Öğünleri o anda kap devralır; bağlı değilse kaptaki plan kapalı kalabilir.
- **Bağlantı yolu**'nu **Otomatik**'te bırakın. İnternet yokken kabın saatini Bluetooth düzeltir.
- Kabı uygulamaya yeniden eklerseniz anahtar değişir: entegrasyonun menüsünden **Yeniden yapılandır**.
