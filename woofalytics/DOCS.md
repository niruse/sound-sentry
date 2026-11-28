# Woofalytics

Listens to a microphone and tells Home Assistant when a dog barks. With a
2-microphone array (such as the Andrea PureAudio USB array) it also reports the
direction; with an ordinary one-channel microphone barks are detected just the
same and the direction stays unknown.
The model and the detection logic are from
[Woofalytics](https://github.com/mdoulaty/woofalytics) by @mdoulaty (MIT).

## Setup
1. Plug the microphone into the machine that runs Home Assistant. Any microphone
   that Home Assistant's audio service sees works (USB microphones, USB sound
   cards, webcams with a microphone).
2. Start the App. Its log lists the microphones it sees and which one it uses. With
   no microphone it waits and checks again every 30 seconds; nothing has to be
   restarted after plugging one in.
3. Several microphones? Put part of the wanted one's name (as the log shows it) in
   the `device` option.

Runs on 64-bit machines (`aarch64`: Raspberry Pi 4/5, Home Assistant Green/Yellow,
ODROID; `amd64`: Intel/AMD PCs and VMs). 32-bit systems are not supported — PyTorch
has no builds for them. The first install builds the App on your machine and takes
a few minutes.

An MQTT broker (for example the Mosquitto App) is needed for the entities below.
Without one the App still runs: the web page and the saved clips work.

## What you get (MQTT, device "Woofalytics")
- **Barking** (binary sensor): on for 10 s after a confirmed bark (3 of the last 5
  windows over the threshold, at most 4 events a minute).
- **Bark probability** (%), **Bark direction** (°, 0–180, needs 2 microphones).
- **Bark** (event): fires per bark, with probability and direction — use it in
  automations.
- **Microphone** and **Self-test** (diagnostic): the device in use, and how the model
  did on the labelled sample recording at start.

Clips (15 s before + 15 s after a bark) are saved to `/share/woofalytics` when
`save_clips` is on — useful to retrain the model on your own dogs. Only the newest
`max_clips` are kept. Clips are recordings of your surroundings: they stay on your
machine and nothing is sent anywhere.

## Options
- `device`: part of the microphone's name to use. Empty (default): the first
  microphone found.
- `threshold`: bark probability needed per window (default 0.88). Lower it if barks
  are missed, raise it on false alarms; watch **Bark probability** while your dog
  barks to choose.
- `save_clips`, `clip_seconds_before`, `clip_seconds_after`: the recording kept
  around each bark.
- `max_clips`: how many clips to keep (default 200, about 1 GB; 0 keeps all).

The bundled model was trained on the author's own recordings; how well it hears
other dogs has to be checked on yours.
