# Xenon Smart X8612

**English** · [Türkçe](xenon-x8612.tr.md)

Tried on one feeder with firmware 4.2.8.

| | |
|---|---|
| Tuya product ID | `mdcksua3gt0y2sl6` |
| Connection | 2.4 GHz Wi-Fi (Tuya 3.3, TCP 6668) and Bluetooth LE |
| Portion | The weight varies with kibble size and shape; the integration works with portion counts, not grams. |
| Meals in the feeder | 10 |
| Motor duration | About 4 seconds for one portion, observed on one feeder with firmware 4.2.8; not a manufacturer specification. |

## Data points

| DP | Tuya code | What it does | Value | Entity |
|---|---|---|---|---|
| 1 | `meal_plan` | Meal plan | raw | Next meal, Meals given by, Last meal |
| 2 | `quick_feed` | Give 1 portion | on/off | Quick feed (off by default) |
| 3 | `manual_feed` | Give portions | 1-16 | Feed, Portions to give |
| 4 | `feed_state` | Feeding state | `standby`, `feeding`, `done` | Status, Last feeding |
| 5 | `feed_report` | Portions given | 0-16 | Dispensed portions, only with internet |
| 10 | `battery_percentage` | Battery | 0-100% | Battery |
| 15 | `volume_set` | Volume | 0-100% | Volume |
| 16 | `voice_times` | Repeats of the meal call | 0-5 | Voice repeats |
| 19 | `fault` | Faults | bits | Food jam, Battery low, Fault code |
| 101 | `basic_indicator` | Indicator light | on/off | Indicator light |
| 102 | `auto_feed` | Portions of the button on the feeder | 0-16 | Button portions |

**Meal plan:** 5 bytes per meal in base64: days, hour, minute, portions, on (1) or off (0). Monday is `0x40`, Sunday `0x01`, every day `0x7F`. An empty plan is `AA==`.

**Faults:** 1 food jam, 16 low battery. The feeder does not notice an empty hopper.

## Good to know

- Feeding, meals and settings also work without internet.
- The feeder reports values when they change or when it reaches its cloud. It cannot be asked for them over the network.
- After a power cut without batteries it keeps the plan but loses the time. Home Assistant sets the clock over Bluetooth, so leave **Connection mode** on **Automatic**.
- On mains it can report a high level for empty batteries.
- The phone app can hold the Bluetooth connection while it is open.
- Uploading a voice is not supported: the feeder takes recordings only from its own app.
