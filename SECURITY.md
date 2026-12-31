# Güvenlik Politikası / Security Policy


Smart Pet Feeder ile ilgili güvenlik sorunlarını herkese açık issue veya PR'larda paylaşmayın. GitHub'ın [özel bildirim yolunu](https://github.com/trkenankement/smart-pet-feeder/security/advisories/new) kullanın. Bu yol etkin değilse doğrulanmış özel iletişim kanalını önce proje yöneticisinden isteyin. Bildirimlere mümkün olduğunca kısa sürede yanıt verilmeye çalışılır; belirli yanıt süresi taahhüt edilmez.

Bildirimde etkilenen sürümü, yüksek seviyede etkiyi ve sorunun bağlamını belirtin. Gerçek kişisel belgeleri, anahtarları, kimlikleri, kullanıcı verilerini veya tam yedekleri göndermeyin. Gerekiyorsa sentetik örnek kullanın.

## Desteklenen sürümler / Supported versions

Güncel kararlı 2027.01 serisi için bildirimler kabul edilir. Önceki sürümlere düzeltme sağlanacağı garanti edilmez. / Reports are accepted for the current stable 2027.01 series; fixes to older versions are not guaranteed.

## Veri ve çalışma ortamı / Data and runtime

Entegrasyon yerel ağ ve Bluetooth ile çalışır; ilk kurulumda Tuya hesabından cihaz bilgileri alınabilir. Home Assistant yapılandırma kayıtları ve yedekleri kimlik bilgisi içerebilir. Yedekleri herkese açık paylaşmayın; bildirimlerden cihaz kimlikleri, adresler, yerel anahtarlar ve hesap bilgilerini çıkarın. / Local network and Bluetooth are used after setup; treat Home Assistant configuration and backups as sensitive.

For security reports, use private disclosure rather than a public issue. Share only the affected version and relevant high-level impact; do not include private files or secrets.
## Bağımlılıklar ve cihaz uyumu / Dependencies and device compatibility

Home Assistant'ın güncel güvenlik yamalarını kullanın (2026.12.2 veya daha yeni bir kararlı sürüm önerilir). Test ortamı Home Assistant'ın sabitlediği bağımlılıkları kullanır; CI, düzeltilmiş JSON bileşenine yönlendirmenin etkinliğini kontrol eder. Bu önlem, bağımlılık bildirimlerinin tamamının kapandığı anlamına gelmez. Bluetooth uyumluluğu üreticinin mevcut protokolüne bağlıdır; protokolün sınırlamalarını tek başına değiştiremeyiz. Cihaz yazılımı güncellemelerini takip edin.

Use the latest stable Home Assistant security patches (2026.12.2 or newer recommended). The test environment inherits Home Assistant's pinned dependencies; CI verifies that the patched JSON implementation is active. This does not resolve every dependency alert. Bluetooth compatibility depends on the vendor's existing protocol and retains its limitations; keep device firmware up to date.
