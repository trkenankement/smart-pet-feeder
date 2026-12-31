# Smart Pet Feeder

**English** · [Türkçe](README.tr.md)

[![Tests](https://github.com/trkenankement/smart-pet-feeder/actions/workflows/tests.yml/badge.svg)](https://github.com/trkenankement/smart-pet-feeder/actions/workflows/tests.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

Control smart cat and dog feeders from Home Assistant over your home network and Bluetooth. No cloud is needed after setup.

## Features

- **Meals:** up to 10 meals with time, portions and days. Add, change, pause and delete them in one window.
- **Who gives the meals:** the feeder, Home Assistant, or Automatic. Automatic hands the meals to Home Assistant when the battery is low.
- **Manual feeding:** choose the portions and press a button. A command is sent only once; without a connection it is not kept for later.
- **No meal is lost unnoticed:** every meal is checked. When Home Assistant restarts, the feeder takes over; after a power cut or a lost connection a missed meal can be given late.
- **Status:** feeding now, last feeding, next meal, last meal given or missed.
- **Settings:** volume and repeats of the meal call, indicator light, portions of the button on the feeder.
- **Warnings:** food jam and low battery, if the feeder reports them.
- **Reminders:** replace the desiccant and clean the feeder, every 7 to 90 days or never.
- **Works without internet:** Bluetooth takes over when the network is down, and keeps the feeder's clock right.
- **Languages:** English and Turkish.

What you see depends on what your feeder can do.

## Supported feeders

| Brand | Model | Details |
|---|---|---|
| Xenon Smart | X8612 | [Data points and behavior](docs/feeders/xenon-x8612.md) |

Yours is not listed? See [adding a feeder](docs/adding-a-feeder.md).

## Known limits

- **Recording or uploading a voice is not supported.** Use the phone app for that. Volume and repeats can be set in Home Assistant.
- Battery and faults can be "unknown" until the feeder reports them.
- The battery level can be wrong while the feeder is plugged in.
- Setup by QR code has not been tried with a real account yet. Setup by hand has.

## Installation

Needs Home Assistant 2026.12 or newer. The feeder must already be in the Smart Life or Tuya Smart app.

1. In Home Assistant, go to **Settings → Marketplace → Add from link**. Enter `https://github.com/trkenankement/smart-pet-feeder` and select **Add**. Connect GitHub if prompted; choose **Integration** if asked. Open **Smart Pet Feeder**, install it and restart Home Assistant if prompted.
2. Open **Settings → Devices & services → Add integration → Smart Pet Feeder**.

Step by step: [installation guide](docs/installation.md) · [Changes](CHANGELOG.md)

## Thanks

The local connection uses [tinytuya](https://github.com/jasonacox/tinytuya). The Bluetooth protocol follows [ha_tuya_ble](https://github.com/PlusPlus-ua/ha_tuya_ble) (MIT). [Third-party notices](THIRD_PARTY_NOTICES.md).

This project is not affiliated with Tuya or any feeder brand.
