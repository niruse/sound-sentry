# Woofalytics for Home Assistant

A Home Assistant App (add-on) that listens to a microphone and tells Home
Assistant when a dog barks — and, with a 2-microphone array, from which direction.
Works with any microphone Home Assistant's audio service sees, on 64-bit machines
(Raspberry Pi 4/5, Home Assistant Green/Yellow, Intel/AMD). It packages
[Woofalytics](https://github.com/mdoulaty/woofalytics) by @mdoulaty (MIT): the
model and the detection logic are his; this repository adds the App, MQTT
entities, a start-up self-test and an ingress page.

## Install
1. Settings → Apps → App store → ⋮ → Repositories → add
   `https://github.com/niruse/woofalytics-addon`.
2. Install **Woofalytics**, plug in the microphone, start it.

Optionally it photographs (and records) any Home Assistant cameras you choose at
each bark. The entities need an MQTT broker (for example the Mosquitto App). Audio is
processed on your machine; nothing is sent anywhere. See [the App's docs](woofalytics/DOCS.md)
for the entities and options.

## License
MIT — see [LICENSE](woofalytics/rootfs/opt/woofalytics/LICENSE).
