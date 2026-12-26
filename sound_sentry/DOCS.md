# Sound Sentry

Listens to a microphone and tells Home Assistant what it hears: a dog barking, or any
sound you add from a general model's 521 (a baby crying, a door bell, breaking glass…) or
teach it yourself. Every event is kept with its sound clip and with pictures and video
from the cameras you choose.

With a 2-microphone array (such as the Andrea PureAudio USB array) it also reports the
direction; with an ordinary one-channel microphone sounds are detected just the same and
the direction stays unknown.

The bark model and its detection logic are from
[Woofalytics](https://github.com/mdoulaty/woofalytics) by @mdoulaty (MIT), which this App
grew out of; until version 0.11 the App itself was called Woofalytics.

## Setup
1. Plug the microphone into the machine that runs Home Assistant. Any microphone
   that Home Assistant's audio service sees works (USB microphones, USB sound
   cards, webcams with a microphone).
2. Start the App. Its log lists the microphones it sees and which one it uses. With
   no microphone it waits and checks again every 30 seconds; nothing has to be
   restarted after plugging one in.
3. Several microphones connected? All of them are listened to. To choose which, or to
   name them, see [Several microphones](#several-microphones).

The "Audio" card that Home Assistant shows under the options (audio input, audio output)
is Home Assistant's, shown for every App that uses sound. Leave both on "Default": the App
chooses its microphones by itself and plays nothing.

Runs on 64-bit machines (`aarch64`: Raspberry Pi 4/5, Home Assistant Green/Yellow,
ODROID; `amd64`: Intel/AMD PCs and VMs). 32-bit systems are not supported — PyTorch
has no builds for them. The first install builds the App on your machine and takes
a few minutes.

An MQTT broker (for example the Mosquitto App) is needed for the entities below.
Without one the App still runs: the web page and the saved clips work.

## The microphone

From the original project's README, by @mdoulaty
([Hardware Setup](https://github.com/mdoulaty/woofalytics#hardware-setup)):

> I deployed this solution on a Raspberry Pi 4 computer equipped with a dual-channel
> microphone array. The Raspberry Pi is running the 64-bit version of the Raspberry Pi OS.
> The microphone array utilised in this setup is manufactured by Andrea Electronics. It is
> a linear array of two microphones. For additional information about the microphone,
> please visit the [Andrea Electronics website](https://andreaelectronics.com/array-microphone/).
> A sample photo of the microphone array:
>
> ![PureAudio™ USB Array Microphone](https://andreaelectronics.com/wp-content/uploads/2020/09/Andrea-PureAudio-New-USB-Array-Microphone-1024x424-1.jpg)
>
> The reason for using this microphone array is that it doesn't require any driver
> installation on the Raspberry Pi 4 (I used 64-bit version of the Raspberry Pi OS).

The photo is the manufacturer's, linked from their site the way the original README
does: the array itself (two microphones in one bar) and the USB sound adapter it plugs
into. In case that link stops working, the same thing as a drawing, with how the
direction reads:

![A two-microphone array and its direction scale](https://raw.githubusercontent.com/niruse/sound-sentry/main/docs/images/microphone-array.svg)

The original project's whole README — why it was made, the hardware, how its program
ran and how the model can be retrained — is kept in this repository, unchanged, in
[docs/original](https://github.com/niruse/sound-sentry/blob/main/docs/original/README.md),
so the explanations stay available here.

What that means for this App:

- **The Andrea PureAudio USB array** is the microphone the model was built and tested
  with, and the one this App was tried on. It needs no driver on Home Assistant OS either:
  plug it in and it appears as `…Andrea…analog-stereo` with 2 channels.
- **Direction** comes from the two microphones of an array, set in a line. It is reported
  as 0–180°: 90° is straight in front of the array, 0° and 180° are its two ends. A line
  of two microphones cannot tell front from back.
- **Any other microphone** Home Assistant's audio service sees works for detection. One
  with a single channel gives no direction. A different microphone hears differently
  from the one the model was trained with, so expect to tune `threshold`.
- **Where to put it:** facing the place the barking comes from, away from a TV or a
  speaker. The model answers to sharp, loud, bark-like sounds — on the test install a
  crying baby was confirmed as a bark once the confirmation was loosened to 2 windows.

## Several microphones
The App listens to every microphone that is connected when it starts (after plugging
another one in, restart the App). One microphone is simply listened to; several each get a
name made from the device's name.

To choose which ones, open the App's page, **Status** tab, **Microphones**: it lists the
microphones that are connected. Tick the ones to listen to; a ticked one can be given a
name, a volume and a gain of its own, and cameras of its own, picked from Home Assistant's
cameras. **Save and restart listening** restarts the App with the new choice. With none
ticked, every connected microphone is listened to.

- Each microphone has a listener of its own; the name is shown on its events and sent
  with the Home Assistant event (`microphone`).
- Each gets three sensors: `<name> microphone`, `<name> input level` and
  `<name> bark probability`. The App's own sensors (Barking, the sound sensors, the event)
  react to every microphone; its Microphone, Input level and Bark probability show the
  first one in the list.
- `cameras` are the cameras for what that microphone hears, unless the sound has cameras
  of its own (the Sounds tab), which come first.
- A chosen microphone that is not plugged in shows "not connected" and is looked for
  again every 30 seconds.
- `microphone_volume` and `gain_db` in the options are for every microphone. A volume
  or gain given to one microphone on the page replaces them for it (empty: the general one).
- A microphone without a name is called by its device.
- Every microphone costs about as much processor as the first - a few percent of one
  core on a Raspberry Pi 5. The Status tab shows the time the bark model takes for each.

## What you get (MQTT, device "Sound Sentry")
- **Barking** (binary sensor): on for 10 s after a confirmed bark (3 of the last 5
  windows over the threshold, at most 4 events a minute).
- **Bark probability** (%), **Bark direction** (°, 0–180, needs 2 microphones).
- **Bark** (event): fires per bark, with probability and direction — use it in
  automations.
- **Microphone** and **Self-test** (diagnostic): the device in use, and how the model
  did on the labelled sample recording at start.
- **Long recording** (switch): records every microphone without a break until it is
  switched off, as MP3 files in Media, `sound_sentry/recordings`. It stops by itself
  after `long_record_max_minutes`, when less than 1 GB is free or when its files can
  no longer be written. **Long recording
  minutes** (sensor) says for how long it has been recording. To record from a set time,
  turn the switch on from an automation.

## Bark events: what was heard next to what was seen
Every bark is one **event**, named by its time (`20260101-213005`). Everything that
belongs to it is saved together in the media folder `sound_sentry` (Media → My media):

- `<event>.wav` — the sound, 15 s before the bark and 15 s after (`save_clips`);
- `<event>_<camera>_<time>.jpg` — a picture from each chosen camera;
- `<event>_<camera>_<time>.mp4` — a video from each camera, when recording is on;
- `<event>.json` — probability, direction, how many barks the event holds, and your
  label once you give one.

Barks that follow while the sound clip is still being collected join the same
event, so a barking fit is one event with several pictures, not ten events.

The App's own page (**Open web UI**) lists the events newest first: the sound
player beside the pictures and videos of the same moment, with the camera names. An event shows
one camera at a time - its picture beside its video - and the other cameras are a tap on
their name, or a swipe, away; a tap on the picture shows it large. The events are shown
ten to a page and the sounds eight to a page.

**The bark plays with the video.** With `video_with_sound` on (the default), each
camera video gets the microphone's sound, lined up in time, so playing the video
— on the page, in Media, or from a notification — plays the bark you heard with
the picture you saw. The camera's own sound is replaced; the picture is not
re-encoded. The sound clip is lengthened to cover the video. The line-up is
estimated from when the recording ended and how long it is, so expect it to be
right to about a second, not to the frame. The separate sound clip also stays: it
starts 15 s *before* the bark, the videos start just after it.

`keep_events` (default 100) is how many events back are kept; older events go with
all their files. Clips are recordings of your surroundings: they stay on your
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

## How loud the microphone is
The model was trained on recordings in which a bark nearly fills the scale (0 dB). If
your microphone is much quieter, the model is judging faint noise, and its answers mean
little — on the test install the input peaked at -36 dB and speech, laughter and a
crying baby were all "barks".

- **Input level** (sensor, and on the App's page) is the loudest moment of the last two
  seconds, in dB below full scale. A bark near the microphone should reach about -10 dB;
  a quiet room sits around -50.
- `microphone_volume` sets the microphone's input volume at start and unmutes it; the
  log says what it was before. 0, the default, leaves it alone. **Raising it raises the
  noise by as much as the sound**: on the test install going from 27 % to 100 % brought
  the level to where the model expects it, and filled every clip with hiss. Change it in
  steps and listen to a clip each time; a microphone closer to the sound does more.
- `gain_db` amplifies in software when the microphone is still quiet at full volume. The
  log suggests a value after three quiet minutes. 20 dB is ten times louder; noise rises
  with it, so prefer the volume first.

## A second opinion
After each event the three seconds around it are also given to **YAMNet**, a general
sound model from Google trained on AudioSet (521 kinds of sound). Its answer is shown
with the event — for example "a dog — dog 41 %, baby cry 1 %; heard: Bow-wow 33 %" — and
as the **Second opinion** sensor, with the scores as attributes.

It is an experiment and decides nothing: an event is still an event when YAMNet
disagrees. Compare its answers with your own labels for a while before trusting either.
On the original project's sample it never took silence for a dog, but it also missed
about half of the barks, so it is better at "this was not a dog" than at finding them.
It runs once per event and takes a few milliseconds. `second_opinion: false` turns it off.

### Thunder is no bark

The bark model takes any sharp, loud sound for a bark, and thunder is one of them. With
`reject_thunder` on (the default), every bark waits half a second. Then the second
around it is shown to the general model. When that second is thunder or a bang
(thunderstorm, explosion, boom, fireworks, firecracker, gunshot, rumble) at 0.2 or more,
and more than it is a dog, the bark is not announced. It is kept under "Bypassed",
marked "judged not a bark". The log says `A bark (p=…) sounds like Thunder (…)`.

### Talk and music are no bark

The bark model also takes people talking, a television or music for barks. With
`reject_voices` on (the default), the same half-second check drops a bark when the
general model hears speech at 0.4 or more, or music at 0.33 or more, and a dog at
under 0.2. On the clips labelled so far it lost no real bark and caught half of the
wrong ones. Label the rest: "learn from corrections" learns them.

## Teaching it your sounds
The bundled model was trained on a handful of recordings of its author's dog. In another
home it can take other sharp sounds for a bark — a crying baby, for one. What fixes that
is training it on recordings from your home, and those need someone to say what each was.

On the App's page every event has a button for each sound the App knows, and
**Something else**. Press the right one after listening (press it again to take the
answer off). The answer is written into the event's JSON (`"label"`: the sound's id, or
`"other"`) next to its sound clip.

**Adding a sound.** The **Sounds** tab lists the sounds and adds new ones: pick one of the
general model's 521 sounds from the list (door bell, glass, smoke alarm...), or type any
name for a sound of your own. A new sound is a new button on every event. The list is kept
in the App's data, not in the options.

**Getting examples of a sound it does not know yet.** Nothing makes an event for a sound
the App cannot recognise, so there are two other ways to get a clip to label:
**Record now** on the Events tab keeps the last 15 seconds and the next ones; and a loud
sound in which nothing was recognised is saved by itself, at most
`unknown_noise_per_day` times a day (default 20; 0 turns it off). These clips have no
camera pictures.

**Learning from corrections.** Labelling an event of a sound as something else is a
correction: a "bark" event that you label Speech, a "door bell" event that you label
Other. The App learns from them by itself, for every sound that is switched on. It needs
8 events labelled as the sound and 8 of the sound's events labelled as something else.
Then it checks itself on clips it never saw, and acts only when it would have dropped at
most 5% of the real ones and caught at least 30% of the wrong ones. From then on an event
that is surely not the sound is not announced; it is kept under **Bypassed** with
"judged not ..., from your labels". Label such an event as the sound and it comes back
and teaches further. The **Sounds** tab says how this stands for each sound. Until the
check passes nothing is dropped. `learn_from_corrections: false` turns it off.

**Bypassing a sound.** Some sounds are not worth an alert, and worse, are taken for
something else: a door closing that the bark model calls a bark. Teach the App that sound
like any other (add it on the Sounds tab, label events with it until it is learned) and
tick **bypass** on it. From then on, when it is heard:

- nothing is announced - no notification, no sensor, no camera pictures;
- a bark is not announced when the bark itself is that sound: the second with the bark in
  its middle is shown to the general model, and only when that second passes the bypassed
  sound's own threshold is the bark dropped. Any other bark - also one a moment before or
  after the door - is announced as usual;
- the moment is still kept, as a **bypassed** event. Bypassed events are not in "All
  events": choose **Bypassed** in the Events tab's filter to see them, hear them, and label
  one that was a real bark after all - that teaches the App the difference.

**A noise not worth an event.** On any event, **Ignore…** names the noise in it: type a
name for a new noise, or pick one you named before (each shows how many clips it has, or
"learned"). Give every noise its own name - a truck and a gate under one name would be
learned as one sound, badly. What happens then:

- the event is hidden at once: it moves under **Bypassed**;
- the noise becomes a sound of your own with **bypass** ticked, listed on the Sounds tab;
- noises like it are ignored by themselves only after it is learned - 8 clips of it and 8
  of other things. Until then they keep appearing; mark each one the same way. The page
  says how many are still missing;
- once a noise is learned, an event that sounds like it offers it first ("Sounds like:
  ... 86%"), so marking is one tap.

Loud moments and "almost a bark" moments that nobody has named are not in "All events"
either: they are under **Not recognised** in the filter, kept, so you can check there
that nothing was missed.

A sound from the general model's list can be bypassed the same way. While any bypassed
sound is switched on, a bark is announced half a second later than otherwise: the time it
takes to have the whole second around it to compare.

**Almost a bark.** A bark is confirmed when 3 of 5 windows in a row are over the
threshold. When the bark model gets most of the way there (about two thirds of the
threshold, 60% for the default) and no bark is confirmed in the next second, the moment
is saved as an event marked "almost a bark", with the highest probability reached and
the general model's opinion. It makes no notification and switches no sensor: it is
there so a missed bark can be heard and labelled, and so you can see whether a lower
`threshold` or a louder microphone would have caught it. At most one a minute, and they
count towards `unknown_noise_per_day`.

- A labelled clip is kept: when the event gets older than `keep_events`, its pictures and
  videos are removed but the sound clip and its JSON stay. They are about 5–8 MB each.
  `keep_labelled` says how many are kept of each label - the newest ones; 0, the default,
  keeps them all. It is never fewer than 10, because a sound needs 8 clips to be learned.
  A sound that was learned stays learned when its older clips go.
- The clips that are not barks matter as much as the barks: they are what teaches the
  model to stay quiet for the baby or the door. Crying has its own button because it is
  the usual mix-up, and because it is a sound worth recognising by itself.
- A few dozen of each is a sensible amount before retraining.

**Catalog sounds are detected live.** A sound added from the general model's list and
switched on gets its own "heard" sensor in Home Assistant (`binary_sensor.sound_sentry_<id>`),
and the event entity fires with the sound's id as its type. Twice a second the general
model is shown the last second of sound - only when that second stands out from the room
by 10 dB, so the room's own noise is not judged - and two of three looks over the sound's
threshold (0.3 unless changed) make an event, at most one every 10 seconds per sound.

**Sounds of your own are learned from your labels.** Add a sound by any name on the
Sounds tab; it starts as a label. When at least 8 events carry that label and 8 carry any
other label ("Something else" counts), the App learns it - by itself a little after you
label, or at once with **Learn now**:

- The general model describes each second of sound with 1024 numbers. Your sound is a
  small model on top of those numbers, learned from the loudest three seconds around the
  moment each labelled event noted. That is why a few dozen clips are enough and learning
  takes seconds, on the same machine. Nothing leaves it.
- Before it is used, the small model checks itself: it is trained several times with
  some clips held back and must be right about at least 75% of them (the two kinds
  weighing the same). The Sounds tab shows the number. Under that, it is not listened for;
  label more clips - especially of things that are *not* the sound but get mistaken for it.
- A sound that was learned stays learned while you teach it more. If a later learning does
  not pass its check, or you take labels off its clips, the one that passed goes on
  being used - so a bypassed sound goes on being bypassed - until a new one passes. The
  Sounds tab says so.
- Once it passed and is switched on, it is detected live exactly like a catalog sound:
  its own sensor, the event entity, a clip, and its cameras. Its threshold is "how sure",
  never under 0.5.
- Use **Record now** and the "loud sound, not recognised" events to collect examples.
- The bark itself is still decided by the original bark model; your labels do not change
  it yet. The original project's notebook
(`notebooks/woofalytics-model.ipynb`, see [docs/original](https://github.com/niruse/sound-sentry/blob/main/docs/original/README.md))
does it on a computer, from clips and a list of where the barks are.

## Cameras
List Home Assistant camera entities in `cameras` (for example `camera.front_gate`,
`camera.yard` — any number). At each bark every camera is photographed and the
pictures are saved with the bark's event (see above). The first camera's picture is also the **Last bark picture**
entity, ready for a dashboard or a notification. Set `camera_record_seconds` to
also record a video from each camera (the camera must support streaming).
**Per sound.** The `cameras` option is the default for every sound. On the page's
**Sounds** tab each sound can instead use its own cameras (ticked from Home Assistant's
list) or none, and say whether a video is recorded - a bark may film the yard while a
crying baby films nothing.

Every event is captured at its first bark; `camera_cooldown_seconds` (default 30)
only limits further captures while the same event goes on, so a barking fit does
not fill the disk.

## Privacy and security
- Sound clips, pictures and videos are saved in Home Assistant's media folder
  (`/media/sound_sentry`), which is served only to a logged-in user. Nothing is written to
  `config/www` (the folder Home Assistant serves at `/local/` without a login).
- The App's page is reachable only through Home Assistant (ingress): it has no port on
  your network and refuses every caller except the ingress gateway.
- Nothing leaves your machine: the model runs locally and no file is uploaded.
- The **Last bark picture** is also kept on your MQTT broker (a retained message), so
  whoever can sign in to the broker can see the last picture.
- Whoever can open the media folder another way (the Samba or SSH App, a backup) can
  read the files. Lower `keep_events` to keep less.

## Options
- `microphone_volume`, `gain_db`: for every microphone; see "How loud the microphone is".
- `second_opinion`: see "A second opinion".
- `reject_thunder`: see "Thunder is no bark" (on by default).
- `reject_voices`: see "Talk and music are no bark" (on by default).
- `unknown_noise_per_day`: see "Teaching it your sounds".
- `learn_from_corrections`: see "Learning from corrections"; on by default.
- `languages`: the languages of the App's page - `en`, `he`, `ru`; English alone by
  default. With several, the page gets a language chooser, the list of sounds is searched
  in all of them, and a sound of your own has a box for its name in each (any may stay
  empty: the page then shows the name the sound was added with).
- `threshold`, `confirm_hits`, `confirm_windows`, `barking_seconds`,
  `min_seconds_between_events`, `max_events_per_minute`: the detection logic, see
  "How a bark is decided".
- `save_clips`, `clip_seconds_before`, `clip_seconds_after`: the recording kept
  around each bark.
- `keep_events`: how many events back to keep (default 100; 0 keeps all). A
  sound clip is about 5 MB; pictures and videos depend on your cameras.
- `keep_labelled`: how many labelled sound clips to keep of each label once they are
  older than that (default 0: all of them; never fewer than 10).
- `cameras`, `camera_record_seconds`, `camera_cooldown_seconds`: see Cameras.
- `video_with_sound`: put the microphone's sound into the camera videos (default on).

The bundled model was trained on the author's own recordings; how well it hears
other dogs has to be checked on yours.
