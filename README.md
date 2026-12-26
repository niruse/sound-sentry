# Sound Sentry for Home Assistant

A Home Assistant App (add-on) that listens to a microphone and tells Home Assistant what
it hears: a dog barking, a baby crying, a door bell — or any sound you add or teach it.
Each event is kept with its sound clip and with pictures and video from the cameras you
choose, so you can hear and see the moment together.

![The events page](examples/images/events-page.png)

## What it does

- **Sounds are a list you edit**, not code. Three kinds:
  - the **dog bark**, detected by the original Woofalytics model;
  - any of the **521 sounds of a general model** (YAMNet): baby crying, door bell,
    breaking glass, smoke alarm, speech… pick from a searchable list, no training;
  - a **sound of your own**, by any name in any language, learned from your labels. It
    can have a name in each of the page's languages.
- **You teach it.** Every event has a button per sound to say what it really was, and
  **Another sound…** to label it with anything else. With 8 clips of your sound and 8 of
  other things the App learns it by itself, checks itself, and starts listening for it —
  on your machine, in seconds.
- **Collecting examples**: **Record now** keeps the last seconds as an event, and a loud
  sound that nothing recognised is kept too, so you can label it.
- **Bypass a sound**: teach it the door that sounds like a bark (or pick a sound from the
  list) and tick **bypass**. When it is heard nothing is announced - also not when the
  bark model takes it for a bark - and the moment is kept apart, under **Bypassed**, where
  you can still hear it. Real barks are announced as usual.
- **Missed barks are not lost**: when the bark model gets most of the way to its threshold
  without confirming a bark, the moment is kept as an **almost a bark** event - without a
  notification - so you can hear it, label it, and see what a lower threshold or a louder
  microphone would have caught.
- **Cameras**: at each event a picture, and optionally a video with the microphone's
  sound in it, from the cameras you choose — per sound, or per microphone.
- **Home Assistant entities** over MQTT: a sensor for every sound that is switched on,
  one event entity that fires with the sound's name, the last picture, the input level,
  and a "second opinion" of the general model on each event.
- **Several microphones** at once: every connected microphone is listened to, or the ones
  you tick on the App's page, each with a name, its own sensors and its own cameras.
- **Its own page**: live level, events with their sound (played louder than recorded, so
  quiet clips can be heard), pictures and videos, the list of sounds, the microphones, and
  status. In English, and in Hebrew and Russian when you add them in the `languages` option.
- **Private**: everything runs and stays on your machine, and the page is reachable only
  through Home Assistant.
- **Light**: a few percent of one core on a Raspberry Pi 5, about 330 MB of memory.
- Works with any microphone Home Assistant's audio service sees, on 64-bit machines
  (Raspberry Pi 4/5, Home Assistant Green/Yellow, Intel/AMD). With a 2-microphone array it
  also gives the bark's direction.

## Install
1. Settings → Apps → App store → ⋮ → Repositories → add
   `https://github.com/niruse/sound-sentry`.
2. Install **Sound Sentry**, plug in the microphone, start it.
3. Open its page (**Open web UI**). Barks are detected at once; other sounds are added on
   the **Sounds** tab.

The Home Assistant entities need an MQTT broker (for example the Mosquitto App).

What is set where:

| Where | What |
|---|---|
| The App's page, **Sounds** tab | which sounds are listened for, their cameras, your own sounds and their names |
| The App's page, **Status** tab | which microphones are listened to, and each one's name, volume, gain and cameras |
| The App's options (**Configuration**) | the general microphone volume and gain, the bark threshold, the usual cameras, how long clips are, how many events and labelled clips are kept, the page's languages |

The "Audio" card that Home Assistant shows under the options is Home Assistant's own; leave
it on "Default". Every option is explained in [the App's docs](sound_sentry/DOCS.md).

**Coming from Woofalytics?** Install Sound Sentry from this repository and remove
Woofalytics; the events you kept and your labels move over at the first start. See the
[changelog](sound_sentry/CHANGELOG.md).

## The microphone
Any microphone Home Assistant's audio service sees works for detection. The original
project used the two-microphone **Andrea PureAudio USB array**, because it needs no driver
on a Raspberry Pi; this App was tried with the same one, and it also gives the bark's
direction. More in [the App's docs](sound_sentry/DOCS.md#the-microphone).

![Andrea PureAudio USB array microphone](https://andreaelectronics.com/wp-content/uploads/2020/09/Andrea-PureAudio-New-USB-Array-Microphone-1024x424-1.jpg)

**Check how loud it hears.** The bark model was trained on loud sound, and a quiet
microphone is the usual reason for a missed bark. On the **Live** tab a bark near the
microphone should reach about -10 dB. If it stays far below, raise `microphone_volume` in
the options in steps, and listen to a clip after each one: the noise rises with the sound.

## Adding and teaching sounds

| You want | Do this |
|---|---|
| A sound the general model knows (baby crying, door bell, glass…) | **Sounds** tab → tap the box, search, tap the sound. It is listened for from then on. |
| A sound of your own | **Sounds** tab → type any name → *Add as a sound of my own*. Then label events with it. |
| To say what an event was | On the event: tap the sound's button, or **Another sound…** for one that is not in your list yet. |
| Examples of a sound | **Record now** right after it happens; loud unrecognised sounds and "almost a bark" moments are kept by themselves. |
| A sound that should NOT alert (a door taken for a bark) | Teach it as a sound of your own, then **Sounds** tab → tick **bypass** on it. Its events go under **Bypassed** in the Events filter, not in "All events". |
| A noise that is not worth an event (a truck, the neighbour's gate) | On its event press **Ignore…** and give the noise a name of its own - one name for each noise. The event moves under **Bypassed** at once. The noise is ignored by itself only after it was learned: 8 clips of it and 8 of other things; until then mark each one the same way. |
| See what was loud but not recognised | Events filter → **Not recognised**. Those moments are kept there and not in "All events". |
| A name for your sound in another language | **Sounds** tab → the boxes under the sound (shown when the page has more than one language). |
| To see how the learning stands | **Sounds** tab: how many clips, how well it did in its own check, and **Learn now**. |

A sound of your own is used only after it was right about at least 75% of the clips held
back in its own check; until then it stays a label. More about it in
[the docs](sound_sentry/DOCS.md).

## The App's page

Open it with **Open web UI** (or from the sidebar). It has four tabs, each opening with a
short "What am I looking at?" explanation. The page is in English; add `he` and/or `ru` to
the `languages` option and it gets a language chooser with Hebrew and Russian.

### Live
How sure the bark model is right now against its threshold, and how loud the microphone
hears over the last five minutes — the first place to look when nothing is detected
(too quiet?) or too much is (too loud a room?).

![The Live tab](examples/images/page-live.png)

### Events
Everything that was heard, newest first. Each event has the **wave** of its clip with a
line at the moment the App reacted (tap the wave to play from there), the clip itself —
played louder than recorded — the general model's **second opinion**, the cameras' pictures
and videos, and the **What was it?** buttons that teach the App. The pictures and videos
take one row: one camera at a time, its picture beside its video, with the other cameras a
tap on their name (or a swipe) away; tap the picture to see it large. The events come ten
to a page, with **Previous** and **Next** under the list. **Record now** keeps the
last seconds as an event of your own. The filter chooses what is shown: all events, the
ones not labelled yet, one label, **Not recognised** - the loud or nearly-a-bark moments
nobody has named yet - or **Bypassed** - the moments a bypassed sound was heard and the
events you marked as a noise to ignore. Both are kept out of "All events", and both stay
there to be looked at, so nothing that was missed is lost.

**Ignore…** on an event is for a noise that is not worth an event. Give it a name of its
own - two different noises should not share a name, because each is learned by itself -
or pick one you named before; when a noise that was already learned fits the clip, it is
offered first ("Sounds like: Garbage truck 86%"). The event is hidden at once. Noises like
it are ignored by themselves only after the App has learned the noise, which takes 8 clips
of it and 8 of other things: until then they keep appearing and each has to be marked.
One clip is not enough to tell a noise from the rest - on real recordings, unrelated
sounds came out more alike than two clips of the same noise.

![An unnamed noise, with Ignore… open](examples/images/page-ignore.png)

![The Events tab](examples/images/events-page.png)

### Sounds
The list of sounds: the bark, the ones you added from the general model's list, and your
own. Each can be switched on or off, set to **bypass**, and has its own cameras. A sound of your own shows how
its learning stands — how many labelled clips it has, how it did in its own check — and a
**Learn now** button. A long list comes eight sounds to a page. The box at the bottom adds
a sound: search the 521, or type a name.

![The Sounds tab](examples/images/page-sounds.png)

### Status
The microphone in use and its level, how long the bark model works on each piece of
sound, the self-test, the version and how many events are kept. Below it, **Microphones**:
the connected microphones, to tick the ones to listen to and give each a name, volume, gain
and cameras of its own. With none ticked, all of them are listened to.

![The Status tab](examples/images/page-status.png)

### In Hebrew (and on a phone)
The same page, right to left, with the sounds' names translated (with `he` in the
`languages` option).

<img src="examples/images/page-events-he.png" alt="The Events tab in Hebrew" width="380">

## Dashboard and automations

[`examples/dashboard.yaml`](examples/dashboard.yaml) is a ready dashboard made of built-in cards
only: what was heard last, the bark gauge, the input level, the general model's second
opinion, microphone and self-test, the picture from the last event, history graphs and a log.

1. **Settings → Dashboards → Add dashboard → New dashboard from scratch.**
2. Open it, **✎ → ⋮ → Raw configuration editor**, paste the file.
3. Replace `YOUR_APP_SLUG` as the top of the file explains (it links to the App's events page),
   and add a tile for each sound you switched on (the file shows how).

![Dashboard](examples/images/dashboard.png)

[`examples/automations.yaml`](examples/automations.yaml) has seven automations to copy: a phone
notification with the event's picture, the yard light on a night bark, a warning after a lot of
barking, an unplugged microphone, a catalog sound (the baby is crying), several sounds through
the one event entity (smoke alarm, glass, door bell), and a sound of your own once it is learned.

> The pictures on this page are rendered by
> [`examples/render_screenshots.py`](examples/render_screenshots.py) from the dashboard file and
> the App's real page, with invented readings and drawn camera pictures — no real home, camera
> or account data.

## Long recording

The **Long recording** switch (0.30) records every microphone without a break, from when it is
switched on until it is switched off: one MP3 per microphone (about 22 MB an hour) in Media,
`sound_sentry/recordings`. Detection goes on meanwhile. It stops by itself after
`long_record_max_minutes` (240), when less than 1 GB is free or when its files can no
longer be written, and keeps the newest
`long_record_keep` (20) recordings. **Long recording minutes** shows how long it has run.
To start at a set time, turn the switch on from an automation, for example with a time
helper and an "only once" toggle:

```yaml
triggers: [{trigger: time, at: input_datetime.long_record_start}]
conditions: [{condition: state, entity_id: input_boolean.long_record_scheduled, state: "on"}]
actions:
  - action: switch.turn_on
    target: {entity_id: switch.sound_sentry_long_recording}
  - action: input_boolean.turn_off
    target: {entity_id: input_boolean.long_record_scheduled}
```

## How it decides, in short
- **Bark**: sound is scored in 80 ms windows; a bark is confirmed when 3 of the last 5
  windows pass the threshold (0.88), then rate-limited to 4 events a minute.
- **Bypassed sounds**: heard the same way, but they make no announcement. A bark is
  dropped only when the second around it is itself a bypassed sound; other barks are
  announced as usual, half a second later while a bypassed sound is switched on.
- **Thunder is no bark** (0.28.0): every bark waits half a second, and the general
  model is shown the second around it. When it hears thunder or a bang (explosion,
  fireworks…) more than a dog, the bark is bypassed and not announced (`reject_thunder`).
- **Talk and music are no bark** (0.29.0): the same check drops a bark that is clearly
  people talking or music and hardly a dog (`reject_voices`).
- **Almost a bark**: a window over about two thirds of the threshold with no bark confirmed
  in the next second is kept as an event of its own - no notification, no sensor.
- **Catalog sounds and your own**: twice a second the general model is shown the last
  second — only when it stands out from the room — and two of three looks over the
  sound's threshold make an event, at most one every 10 seconds per sound.

Every one of those numbers is an option or a per-sound setting — see
[the App's docs](sound_sentry/DOCS.md), which also has a table of symptoms and the option
to change for each.

## Where it comes from
Sound Sentry grew out of [Woofalytics](https://github.com/mdoulaty/woofalytics) by
@mdoulaty (MIT) and was called Woofalytics until version 0.11. His bark model and its
detection logic are still what detects barks here. A copy of his README, with its pictures
and its MIT license, is kept unchanged in [docs/original](docs/original/README.md).

## License
MIT — see [LICENSE](sound_sentry/rootfs/opt/sound_sentry/LICENSE).
