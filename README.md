# Woofalytics for Home Assistant

A Home Assistant App (add-on) that listens to a USB microphone and tells Home
Assistant when a dog barks, and from which direction. It packages
[Woofalytics](https://github.com/mdoulaty/woofalytics) by @mdoulaty (MIT): the
model and the detection logic are his; this repository adds the App, MQTT
entities, a start-up self-test and an ingress page.

## Install
1. Settings → Apps → App store → ⋮ → Repositories → add
   `https://github.com/niruse/woofalytics-addon`.
2. Install **Woofalytics**, plug in the microphone, start it.

Needs an MQTT broker (the Mosquitto App). See [the App's docs](woofalytics/DOCS.md)
for the entities and options.

## License
MIT — see [LICENSE](woofalytics/rootfs/opt/woofalytics/LICENSE).
