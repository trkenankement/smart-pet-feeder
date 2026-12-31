# Installation

**English** · [Türkçe](installation.tr.md)

## You need

- Home Assistant 2026.12 or newer
- [A supported feeder](../README.md#supported-feeders)
- The feeder already added to the Smart Life or Tuya Smart app. That step gives the feeder its local key; without the key there is no local connection.

## Getting the files

**With Marketplace (recommended):** Home Assistant 2026.12 includes the [Marketplace](https://www.home-assistant.io/integrations/marketplace/). Smart Pet Feeder is a community integration, not an official Home Assistant integration.

1. As an administrator, open **Settings → Marketplace** and review the community-content notice if shown.
2. Select **Add from link** in the upper-right corner and enter `https://github.com/trkenankement/smart-pet-feeder` under **GitHub link**.
3. Select **Add**. Connect GitHub if prompted; if asked for the type, choose **Integration** and select **Add** again.
4. Open **Smart Pet Feeder**, install it, and restart Home Assistant if prompted.

**Manual installation:** download the source code of the [latest release](https://github.com/trkenankement/smart-pet-feeder/releases/latest), copy its `custom_components/smart_pet_feeder` folder to `/config/custom_components/` in Home Assistant and restart Home Assistant.

If the feeder is set up in Tuya Local or LocalTuya, **disable** it there first. You do not have to delete it. The feeder may accept only one local connection.

## By QR code (easy)

If it fails, set up by hand.

1. **Settings → Devices & services → Add integration → Smart Pet Feeder → Scan a QR code**
2. Enter the value from **Me → Settings → Account and Security → User Code** in the app.
3. Scan the QR code with the app and confirm, then press **Submit**.
4. Choose the feeder. Its address is searched on the network; if it is not found, look it up in your router.

The Tuya sign-in is used once, only to read the feeder's key. It is not stored.

## By hand

If you have the IP address, device ID and local key, choose to enter the details by hand.

## After setup

- Reserve the feeder's IP address in your router.
- **Meals** is a button on the integration page. Add, change and delete meals in the window it opens; **Save** applies everything at once. The list is empty at first: the feeder reports its plan only when the first planned meal starts, and the list fills then. If you add meals before that, your list replaces the old plan in the feeder.
- A plan changed in the phone app reaches the list once the feeder reports it. While Home Assistant gives the meals, the list in Home Assistant wins.
- **Who gives the meals?** is behind the gear icon. *Automatic*: Home Assistant once the battery is below the limit (20% at first) or the feeder reports a low battery, the feeder again 10 points above the limit. While *Home Assistant* gives the meals, the plan in the feeder is switched off. It is switched on again before Home Assistant stops or restarts, and when the integration is disabled or removed.
- **Give a missed meal late?** is on the same page. It applies after a power cut or a lost connection. A meal is never given twice: once the command is sent, it is not repeated.
- **Delete the integration while the feeder is connected.** The feeder then takes over the meals; without a connection, its plan can stay switched off.
- Leave **Connection mode** on **Automatic**. Without internet, Bluetooth keeps the feeder's clock right.
- Adding the feeder to the app again changes its key: choose **Reconfigure** in the menu of the integration.
