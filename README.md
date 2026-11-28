# Woofalytics for Home Assistant

A Home Assistant App (add-on) that listens to a microphone and tells Home
Assistant when a dog barks — and, with a 2-microphone array, from which direction.
Works with any microphone Home Assistant's audio service sees, on 64-bit machines
(Raspberry Pi 4/5, Home Assistant Green/Yellow, Intel/AMD). It packages
[Woofalytics](https://github.com/mdoulaty/woofalytics) by @mdoulaty (MIT): the
model and the detection logic are his; this repository adds the App, MQTT
entities, a start-up self-test and an ingress page.

## The microphone
The original project used the two-microphone **Andrea PureAudio USB array**, because it
needs no driver on a Raspberry Pi; this App was tried with the same one, and it gives the
bark's direction. Any microphone Home Assistant sees works for detection. The original
author's own explanation, and what it means here, is in
[the App's docs](woofalytics/DOCS.md#the-microphone).

![Andrea PureAudio USB array microphone](https://andreaelectronics.com/wp-content/uploads/2020/09/Andrea-PureAudio-New-USB-Array-Microphone-1024x424-1.jpg)

## The original project
This App packages [Woofalytics](https://github.com/mdoulaty/woofalytics) by @mdoulaty. A copy
of its README, with its pictures and its MIT license, is kept unchanged in
[docs/original](docs/original/README.md), so its explanations stay available here.

## Install
1. Settings → Apps → App store → ⋮ → Repositories → add
   `https://github.com/niruse/woofalytics-addon`.
2. Install **Woofalytics**, plug in the microphone, start it.

Optionally it photographs (and records) any Home Assistant cameras you choose at
each bark, and its page shows each bark's sound next to what the cameras saw. The entities need an MQTT broker (for example the Mosquitto App). Audio is
processed on your machine; nothing is sent anywhere. See [the App's docs](woofalytics/DOCS.md)
for the entities and options.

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
[the App's docs](woofalytics/DOCS.md), which also has a table of symptoms and the
option to change for each.

## License
MIT — see [LICENSE](woofalytics/rootfs/opt/woofalytics/LICENSE).
