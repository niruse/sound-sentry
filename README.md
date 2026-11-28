# Sound Sentry for Home Assistant

A Home Assistant App (add-on) that listens to a microphone and tells Home Assistant what
it hears: a dog barking, a baby crying, a door bell — or any sound you add. Each event
is kept with its sound clip and with pictures and video from the cameras you choose, so
you can hear and see the moment together.

- **Sounds are a list you edit**, not code: the bark, any of a general sound model's 521
  sounds, or a sound of your own by name. Each sound has its own cameras.
- **You teach it**: every event has a button per sound to say what it really was, and a
  sound of your own is learned from those labels - on your machine, in seconds.
- **Several microphones** at once, each with a name, its own sensors and its own cameras.
- **Private**: everything runs and stays on your machine, and the App's page is reachable
  only through Home Assistant.
- Works with any microphone Home Assistant's audio service sees, on 64-bit machines
  (Raspberry Pi 4/5, Home Assistant Green/Yellow, Intel/AMD). With a 2-microphone array it
  also gives the direction.

Sound Sentry grew out of [Woofalytics](https://github.com/mdoulaty/woofalytics) by
@mdoulaty (MIT) and was called Woofalytics until version 0.11. His bark model and its
detection logic are still what detects barks here.

## The microphone
The original project used the two-microphone **Andrea PureAudio USB array**, because it
needs no driver on a Raspberry Pi; this App was tried with the same one, and it gives the
bark's direction. Any microphone Home Assistant sees works for detection. The original
author's own explanation, and what it means here, is in
[the App's docs](sound_sentry/DOCS.md#the-microphone).

![Andrea PureAudio USB array microphone](https://andreaelectronics.com/wp-content/uploads/2020/09/Andrea-PureAudio-New-USB-Array-Microphone-1024x424-1.jpg)

## The original project
The bark detector is [Woofalytics](https://github.com/mdoulaty/woofalytics) by @mdoulaty. A
copy of its README, with its pictures and its MIT license, is kept unchanged in
[docs/original](docs/original/README.md), so its explanations stay available here.

## Install
1. Settings → Apps → App store → ⋮ → Repositories → add
   `https://github.com/niruse/sound-sentry`.
2. Install **Sound Sentry**, plug in the microphone, start it.

The Home Assistant entities need an MQTT broker (for example the Mosquitto App). See
[the App's docs](sound_sentry/DOCS.md) for the entities and options.

**Coming from Woofalytics?** Install Sound Sentry from this repository and remove
Woofalytics; the events you kept and your labels move over at the first start. See the
[changelog](sound_sentry/CHANGELOG.md).

## Dashboard and automations

[`examples/dashboard.yaml`](examples/dashboard.yaml) is a ready dashboard made of built-in cards
only: the state and the last bark, the probability gauge, direction, microphone and self-test,
the picture from the last bark, history graphs and a bark log.

1. **Settings → Dashboards → Add dashboard → New dashboard from scratch.**
2. Open it, **✎ → ⋮ → Raw configuration editor**, paste the file.
3. Replace `YOUR_APP_SLUG` as the top of the file explains (it links to the App's events page).

![Dashboard](examples/images/dashboard-barks.png)

The App's own page (**Open web UI**) lists every bark event: the microphone's sound beside the
pictures and videos the cameras took at that moment. Videos carry the microphone's sound, so
playing one plays the bark.

![Bark events](examples/images/events-page.png)

[`examples/automations.yaml`](examples/automations.yaml) has four automations to copy: a phone
notification with the bark's picture, the yard light on a night bark, a warning after a lot of
barking, and one for an unplugged microphone.

> The pictures above are rendered by
> [`examples/render_screenshots.py`](examples/render_screenshots.py) from the dashboard file and
> the App's real page, with invented readings and drawn camera pictures — no real home, camera
> or account data.

## How it decides, in short
Sound is scored in 80 ms windows; a bark is confirmed when 3 of the last 5 windows
pass the threshold (0.88), then rate-limited to 4 events a minute. Every one of
those numbers is an option — see "How a bark is decided — and how to tune it" in
[the App's docs](sound_sentry/DOCS.md), which also has a table of symptoms and the
option to change for each.

## License
MIT — see [LICENSE](sound_sentry/rootfs/opt/sound_sentry/LICENSE).
