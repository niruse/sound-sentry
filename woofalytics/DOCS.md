# Woofalytics

Listens to a USB microphone and tells Home Assistant when a dog barks, and from
which direction (with a 2-microphone array such as the Andrea PureAudio USB array).
The model and the detection logic are from
[Woofalytics](https://github.com/mdoulaty/woofalytics) by @mdoulaty (MIT).

## Setup
1. Plug the microphone into the Home Assistant box. Settings → System → Hardware
   should list it; if several inputs exist, make it the default input.
2. Start the App. Its log lists the input devices it sees and which one it uses.

## What you get (MQTT, device "Woofalytics")
- **Barking** (binary sensor): on for 10 s after a confirmed bark (3 of the last 5
  windows over the threshold, at most 4 events a minute).
- **Bark probability** (%), **Bark direction** (°, 0–180, needs 2 microphones).
- **Bark** (event): fires per bark, with probability and direction — use it in
  automations.
- **Microphone** and **Self-test** (diagnostic): the device in use, and how the model
  did on the labelled sample recording at start.

Clips (15 s before + 15 s after a bark) are saved to `/share/woofalytics` when
`save_clips` is on — useful to retrain the model on your own dogs.

## Options
- `device`: part of the microphone's name to prefer (default `Andrea`); otherwise the
  default input is used.
- `threshold`: bark probability needed per window (default 0.88).

The bundled model was trained on the author's own recordings; how well it hears
other dogs has to be checked on yours.
