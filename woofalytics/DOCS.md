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

## How a bark is decided — and how to tune it
Everything below is an option on the App's Configuration page; nothing is fixed in
the code.

1. **Window.** The sound is cut into windows of 80 ms. The model gives each one a
   bark probability from 0 to 1. **Bark probability** shows the highest value of
   the last 2 seconds, in %.
2. **Threshold** (`threshold`, default 0.88). A window "counts" when its
   probability reaches the threshold.
3. **Confirmation** (`confirm_hits` of `confirm_windows`, default 3 of 5). A bark
   is confirmed when that many of the last windows count — so one loud click over
   the threshold is not a bark; about a quarter of a second of bark is.
4. **Rate limit** (`min_seconds_between_events`, default 1;
   `max_events_per_minute`, default 4). A confirmed bark becomes a **Bark** event
   unless one just fired or the minute is full.
5. **Barking** stays on for `barking_seconds` (default 10) after the last event.
6. Per event: the audio clip is saved, and the cameras are photographed (see
   Cameras), at most once per `camera_cooldown_seconds`.

| You see | Change |
|---|---|
| Probability reaches 90 % but no Bark event (short or distant barks) | `confirm_hits` 2, or `threshold` 0.8 |
| Probability stays at 40–70 % while your dog barks | lower `threshold` towards what you see |
| Doors, claps or speech become barks | raise `threshold`, or `confirm_hits` 4 |
| One barking fit floods your automations | lower `max_events_per_minute`, raise `min_seconds_between_events` |
| Automations need a longer "is barking" state | raise `barking_seconds` |

The defaults are the original Woofalytics values. The bundled model was trained on
its author's own recordings, so other dogs, rooms and microphones often need a
lower threshold: watch **Bark probability** during a few real barks, then choose.
The log prints the values in use at start (`Detection: {...}`).

## Cameras
List Home Assistant camera entities in `cameras` (for example `camera.front_gate`,
`camera.yard` — any number). At each bark every camera is photographed and the
pictures are saved to the media folder `woofalytics` (Media → My media), named by
time and camera. The first camera's picture is also the **Last bark picture**
entity, ready for a dashboard or a notification. Set `camera_record_seconds` to
also record a video from each camera (the camera must support streaming).
`camera_cooldown_seconds` (default 30) stops a barking fit from filling the disk.

## Options
- `device`: part of the microphone's name to use. Empty (default): the first
  microphone found.
- `threshold`, `confirm_hits`, `confirm_windows`, `barking_seconds`,
  `min_seconds_between_events`, `max_events_per_minute`: the detection logic, see
  "How a bark is decided".
- `save_clips`, `clip_seconds_before`, `clip_seconds_after`: the recording kept
  around each bark.
- `max_clips`: how many clips to keep (default 200, about 1 GB; 0 keeps all). The
  same number of pictures and videos is kept per camera.
- `cameras`, `camera_record_seconds`, `camera_cooldown_seconds`: see Cameras.

The bundled model was trained on the author's own recordings; how well it hears
other dogs has to be checked on yours.
