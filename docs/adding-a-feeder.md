# Adding a feeder

**English** · [Türkçe](adding-a-feeder.tr.md)

Feeders do similar things with different data points (DP). To support one, it is enough to know which number does what.

## Ask for your feeder

Try the setup by QR code. If the feeder is not supported, the screen shows its product ID and the list of data points. Open an [issue](https://github.com/trkenankement/smart-pet-feeder/issues) with these and the brand and model. **Do not share the device ID or the local key.**

## Add it in code

1. Add a file for the feeder in `custom_components/smart_pet_feeder/models/`. Example: [`xenon_x8612.py`](../custom_components/smart_pet_feeder/models/xenon_x8612.py)
2. List only what the feeder has. What is left out gets no entity. Write `None` for a fault bit the feeder never reports.
3. Add the model to `MODELS` in `models/__init__.py`.
4. Describe the feeder in `docs/feeders/`.

A feeder is recognized by its exact product ID, never by likeness: the same number can do something else in another feeder. The device definitions of [Tuya Local](https://github.com/make-all/tuya-local) are a good place to look numbers up.
