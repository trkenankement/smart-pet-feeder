# Katkı Rehberi / Contribution Guide

Smart Pet Feeder için katkılarınızı bekliyoruz. Hata ve özellik taleplerini [formlar](https://github.com/trkenankement/smart-pet-feeder/issues/new/choose) üzerinden gönderin.

## Geliştirme

1. Büyük bir değişiklik için önce ilgili issue üzerinde kapsamı konuşun.
2. `dev` tabanından kısa ömürlü bir çalışma dalı açın. Kararlı yayın dalı `main`.
3. Yalnız ilgili kaynak ve gerekli testleri değiştirin. Gerektiğinde kullanım belgelerini güncelleyin.
4. Mevcut proje testlerini çalıştırın; test edilmemiş/kısmi senaryoları açıkça yazın.
5. PR şablonunu doldurun, güncel CI sonuçlarını ve inceleme isteklerini tamamlayın.

Gizli değerler, gerçek kişisel dosyalar ve geçici test çıktıları depoya eklenmez. Sentetik test belgeleri kullanılır. Var olan lisans ve üçüncü taraf bildirimleri korunur. Güvenlik sorunlarını [özel bildirim kanalına](SECURITY.md) yönlendirin.

## Tests

Python 3.14 with the locked test requirements:

```sh
python -m pip install --no-deps -r requirements_test.txt
ruff check .
ruff format --check custom_components
python -m pytest -q
```

Use simulated feeder fixtures for automated tests. Do not connect an actual feeder for automated tests; avoid unattended feeding during development. Keep manifest versions and release tags in sync (e.g. `2027.01`, `v2027.01`).

## English

Use the issue forms, keep changes focused, branch from `dev`, test your changes, and complete the PR checklist. Do not include private documents, secrets, or transient QA artifacts. Report security concerns privately.
