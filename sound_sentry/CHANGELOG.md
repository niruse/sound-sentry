# Changelog

## 0.31.1
- A long recording whose file could no longer be written (the converter stopped, or the
  disk gave an error) now ends by itself within half a minute, and the switch goes off
  with the reason "stopped: writing failed". Before, the switch stayed on while nothing
  was recorded, and switching it off never finished. With several microphones, the
  others go on recording when one file fails.

## 0.31.0
- **Long recordings are cleaner.** The microphone's steady hiss (white noise) is taken out,
  rumble under 80 Hz is cut and quiet voices are brought up. `long_record_denoise` sets
  how strongly (20 dB by default, 0 = as recorded). Event clips are not changed.

## 0.30.1
- The end of a long recording no longer logs a false "closing failed" (the MP3 was fine).

## 0.30.0
- **Long recording.** A new switch in Home Assistant, **Long recording**, records every
  microphone without a break from when it is switched on until it is switched off. Each
  microphone gets one MP3 file (about 22 MB an hour) in Media, `sound_sentry/recordings`.
  The bark detection and the events go on as before while it records.
- It stops by itself after `long_record_max_minutes` (240 by default) or when less than
  1 GB is free on the disk, so a forgotten switch does not fill it. The newest
  `long_record_keep` recordings (20) are kept.
- **Long recording minutes** (sensor) shows how long it has been recording; its attributes
  hold the file names and why the last one stopped. The page has `api/longrec` too.

## 0.29.0
- **People talking and music are no bark.** On the evening of 11 Dec, 35 of the 36 barks
  were talk and a television: the bark model scores them above its threshold. Now the
  second around each bark is also checked for speech (0.4 or more) and music (0.33 or
  more). When either is that high and the dog score is under 0.2, the bark is not
  announced. It is kept under "Bypassed" as "judged not a bark", and labelling it a bark
  brings it back.
- Tested on the labelled clips from 28 Nov to 12 Dec: it lost none of the 20 real barks
  and caught 11 of the 22 wrong ones. On 11 Dec it would have dropped 13 of the 34
  unlabelled barks. The rest are quieter talk, and labelling those teaches
  "learn from corrections".
- `reject_voices` (on by default) turns it off.

## 0.28.0
- **Thunder is no bark.** The bark model was trained on one dog and takes any sharp,
  loud sound for a bark. Now every bark waits half a second and the second around it is
  shown to the general sound model (YAMNet). When that second is thunder or a bang
  (thunderstorm, explosion, boom, fireworks, firecracker, gunshot, rumble) at 0.2 or
  more, and more than it is a dog, the bark is not announced. It is kept under
  "Bypassed" as "judged not a bark", and labelling it a bark brings it back. A dog
  barking during a storm is still announced, because the dog scores higher there.
- `reject_thunder` (on by default) turns it off. Barks are announced half a second later.
## 0.27.0
- **It learns from your corrections, by itself, for every sound.** When an event of a
  sound (a bark, a door bell, a sound of your own) is labelled as something else, that
  is a correction. From 8 events labelled as the sound and 8 of its events labelled as
  something else, the App learns to tell them apart and checks itself on clips it never
  saw. Only when that check passes (it drops at most 5% of the real ones and catches at
  least 30% of the wrong ones) does it act: an event that is surely not the sound is not
  announced and is kept under "Bypassed", marked "judged not ..., from your labels".
  Label such an event as the sound and it returns to the events and teaches further.
- The **Sounds** tab says for each sound how this stands: how many labels are missing,
  or what its check found.
- `learn_from_corrections` (on by default) turns it off.

## 0.26.0
- **Ignore… on an event**: a noise that is not worth an event gets a name of its own and
  the event moves under "Bypassed" at once. Each noise is a sound of its own with bypass
  ticked, so two different noises are not mixed. The page says plainly that the noise is
  ignored by itself only after it was learned (8 clips of it and 8 of other things) and
  how many are still missing.
- **"Sounds like"**: when a sound that was already learned fits an event's clip, it is
  offered first, with how well it fits.
- **Not recognised**: loud moments and "almost a bark" moments that nobody has named are
  no longer in "All events". They are kept under their own filter.
- An event with one picture no longer fills the whole width of a wide screen.

## 0.25.0
- **An event's pictures and videos in one row.** Each camera's picture and video were
  stacked one under the other, so an event with two cameras was four frames tall. Now an
  event shows one camera at a time, its picture and its video side by side; the other
  cameras are a tap on their name, or a swipe, away. A tap on the picture shows it large.
- **Pages.** The events are shown ten to a page and the sounds eight to a page, with
  Previous and Next under the list.

## 0.24.0
- **`keep_labelled`**: how many labelled sound clips are kept of each label. Labelled
  clips are never removed with the old events, because the App learns from them, so they
  only grew. Now the newest `keep_labelled` of each label are kept and older ones go.
  The default, 0, keeps all of them as before; it is never fewer than 10.

## 0.23.1
- **`unknown_noise_per_day` is really per day.** The count of "loud sound" and "almost a
  bark" clips started again at every restart of the App, so a day with a few restarts
  kept many more than the limit. The day's count is now kept across restarts, and it is
  one count for all microphones.

## 0.23.0
- **Bypass is about the sound itself, not the moment.** A bark used to be dropped when a
  bypassed sound was heard within about three seconds of it, so a real bark next to the
  door was lost too. Now each confirmed bark is compared by itself: the second around it
  is shown to the general model, and the bark is dropped only when that second is the
  bypassed sound. Every other bark is announced as usual.
- With a bypassed sound switched on a bark is now announced 0.5 s later (it was 1.6 s).

## 0.22.1
- **A learned sound stays learned while it is taught more.** When a new learning did not
  pass its check, or labels were taken off its clips, the sound stopped being
  listened for - and a bypassed sound stopped being bypassed. Now the learning that passed
  stays in use until a new one passes, and the Sounds tab says so.

## 0.22.0
- **Bypass a sound.** A sound - one of your own that the App learned, or one from the
  general model's list - can be ticked **bypass** on the Sounds tab. When it is heard,
  nothing is announced, and a bark confirmed at the same moment is not announced either:
  for the door that sounds like a bark. The moment is kept as a **bypassed** event, shown
  only under the Events tab's **Bypassed** filter, not in "All events".
- With a bypassed sound switched on, a bark is announced about 1.6 s later, so the general
  model has time to say what it was.

## 0.21.0
- **Microphones are chosen on the App's page** (Status tab): a list of the microphones
  that are connected, to tick, with a name, volume, gain and cameras for each - the
  cameras picked from Home Assistant's. Saving restarts the App with the new choice.
  Nothing ticked still means every connected microphone.
- The `microphones` option is gone (its form could not offer the connected microphones
  or the cameras). **If you had microphones listed there, tick them on the page.**

## 0.20.0
- **One place for microphones.** The separate `device` option is gone: the `microphones`
  list is where a microphone is chosen, with one row or several, and a row needs no name.
  **If you had `device` set, add a row with it.**
- **An empty list means every microphone.** With several connected and none listed, all
  are listened to, each named after its device. One microphone works as before.
- **`microphone_volume` and `gain_db` are for all microphones**, listed or not; a row's own
  `volume` / `gain_db` replaces them for that microphone.

## 0.19.0
- **"Almost a bark" events.** When the bark model gets most of the way to the threshold
  but no bark is confirmed, the moment is saved as an event with its sound, the highest
  probability reached and the general model's opinion - so a missed bark is no longer
  lost: it can be heard and labelled, and it shows what a lower threshold or a louder
  microphone would have caught. No notification, no sensor; at most one a minute, within
  `unknown_noise_per_day`.

## 0.18.0
- **The page's languages are an option** (`languages`): English alone by default; add `he`
  and/or `ru` for Hebrew and Russian. Only the chosen languages appear in the page's
  language chooser, in the search of the sounds list, and as name boxes of a sound of your
  own. **If you used the page in Hebrew or Russian, add the language to the option.**

## 0.17.0
- **Choosing a sound works in all three languages.** The list (on the Sounds tab and in
  "Another sound…") is searched by the English, Hebrew and Russian names at once, whatever
  language the page is in.
- **A sound of your own can have a name in each language.** The name you type becomes its
  name in the page's language; the Sounds tab has a box for each of the three. The page
  shows the one that fits its language.

## 0.16.1
- Fixed: inside Home Assistant the waves of the clips were not drawn.

## 0.16.0
- **Sound waves.** Every event shows the wave of its clip, with a line at the moment the
  App reacted to and a moving line while it plays; tap the wave to play from there.
- The Live tab has a graph of the input level over the last 5 minutes.
- **Explanations.** Every tab opens with "What am I looking at?" - a short explanation of
  what is on it, in the page's language.

## 0.15.2
- Fixed: labelling an event threw the page back to the top and stopped whatever was
  playing. The events list is no longer redrawn: a label changes only its own row of
  buttons, and a new event is slipped in without touching the others.

## 0.15.1
- Fixed: a sound of your own could not be given a name in Hebrew, Russian or any other
  non-Latin alphabet ("the name needs at least two letters or digits").
- The page's error messages are in the page's language.
- The example dashboard and the README cover every sound, not only barks.

## 0.15.0
- **The 521 sounds of the general model have Hebrew and Russian names.** The list for
  adding a sound, the sounds' descriptions and the second opinion on each event are shown
  in the page's language; searching finds a sound by either name.
- **Label an event with any sound.** Next to the label buttons, **Another sound…** opens
  the same searchable list (or takes a name you type). A sound that is not in your list
  yet is added - switched off, so nothing new is listened for - and the event gets its
  label.

## 0.14.2
- **Clips can be heard.** The page plays each sound clip as loud as it can be without
  distortion (up to 32 dB louder), so a quiet microphone's clips are audible on a phone.
  The kept file is not changed, and learning still uses it as recorded.
- A clip now plays from its start. The player no longer jumps by itself to just before
  the moment; a **Play the moment** button does that.

## 0.14.1
- **Much less processor use.** The App kept about three processor cores busy doing
  nothing: helper threads of PyTorch, waiting by spinning. They are no longer started.
  On a Raspberry Pi 5 the App went from about 280% of a core to a few percent. (The
  Supervisor shows the figure divided by the number of cores, so it read "70%".)
- The earlier note that every extra microphone costs as much as the first still holds,
  but that cost is now small.

## 0.14.0
- **Sounds of your own are learned from your labels.** Add a sound by name, label at
  least 8 events as that sound and 8 as anything else, and the App learns it: a small
  model on top of the general model's description of the sound. It learns by itself a
  little after you label, or at once with **Learn now** on the Sounds tab.
- A learned sound is listened for only after it passed its own check (trained several
  times with some clips held back; it must be right about at least 75% of them). The
  Sounds tab shows how many clips it has and how the check went.
- Once learned and switched on, it is detected live like a catalog sound: an event with
  its clip and cameras, a sensor of its own, and the event entity.

## 0.13.1
- For looking into the App's processor use: `api/profile?seconds=10` on the App's page
  measures where the time goes (per thread, and the lines most often found at).

## 0.13.0
- **Several microphones.** List them in the new `microphones` option, each with a name
  and a part of its device name; each gets a listener of its own, its name on its
  events, its own sensors (microphone, input level, bark probability), and - if you
  like - its own cameras. With the option empty nothing changes: one microphone, as
  before. Every microphone costs about as much processor as the first.
- The general model is always loaded, so catalog sounds are detected even with the
  second opinion switched off.
- The Status tab shows how long the bark model takes per 80 ms of sound.
- Fixed: with a catalog sound switched on, the listener could stop for good when the
  microphone was unplugged.

## 0.12.0
- **The catalog sounds are detected live.** A sound you add from the general model's list
  (a baby crying, a door bell, glass...) and switch on is now listened for all the time:
  twice a second the general model is shown the last second, when it stands out from the
  room. Two of three looks over the sound's threshold make an event - with its clip, the
  cameras chosen for that sound, a sensor of its own in Home Assistant, and the event
  entity firing with the sound's id.
- The bark is still detected by the original model. Sounds of your own (learned from
  labels) are not detected yet.
- The original model now uses one processor thread.

## 0.11.0 - the App is now called Sound Sentry
- It listens for more than dogs, so **Woofalytics is now Sound Sentry**. The bark model
  of the original Woofalytics project is still what detects barks, and its author is
  still credited.
- The Home Assistant entities are named `..._sound_sentry_...`, the App's identifier is
  `sound_sentry`, and events are kept in the media folder `sound_sentry`.
- Coming from Woofalytics: install Sound Sentry from this repository and remove
  Woofalytics. At its first start Sound Sentry moves the events you kept (with your
  labels) and removes the old entities. Automations and dashboards that name the old
  entities need the new names; the options have to be set again.

(Entries below are from when the App was called Woofalytics.)

## 0.10.1
- Adding a sound: the catalog opens as a list under the box and narrows as you type
  (the previous list did not open on phones). The Sounds tab fits a narrow screen.

## 0.10.0
- **Cameras per sound.** On the Sounds tab each sound chooses its cameras - the ones from
  the options, its own selection, or none - and whether a video is recorded. The list of
  cameras comes from Home Assistant.

## 0.9.1
- `microphone_volume` now defaults to 0 (leave the volume as it is). 0.8.0 set it to
  100 % by default, which on a quiet microphone filled the recordings with noise.
- A loud-sound clip is no longer made in the first half minute after start, while the
  room's usual level is still being learned.

## 0.9.0
- **Sounds are a list, not code.** The page's new Sounds tab shows the sounds the App
  knows and adds new ones: any of the general model's 521 sounds, or a sound of your own
  by name. Every sound is a label; the label "Not a bark" became "Something else".
- **Record now** keeps the last seconds and the next ones as an event, and a loud sound
  nothing recognised is saved too (`unknown_noise_per_day`, default 20, 0 = off) - both
  are how examples of a new sound are collected.
- The page has tabs (Live, Events, Sounds, Status), a filter by label, and three
  languages: English, Hebrew (right to left) and Russian, following the browser.
- New sounds are not detected live yet: this version collects and labels. Detection by
  the general model and learning from the labels come next.

## 0.8.0
- **Input level**: a new sensor shows how loud the microphone is, and the log warns when
  it is too quiet for the model (it was trained on sound near full scale; a microphone
  35 dB below that was being judged on noise). `microphone_volume` sets the input volume
  at start (default 100 %) and `gain_db` amplifies in software.
- **Second opinion** (an experiment, decides nothing): after each event a general sound
  model, YAMNet, says what it heard - a dog, a baby crying, speech, music... It is shown
  with the event and as a sensor. `second_opinion: false` turns it off.

## 0.7.1
- A third label, **Baby crying**, beside **Bark** and **Something else** (was "Not a
  bark"): the sound the model most often takes for a bark gets its own answer, so the
  clips can later teach a model to tell the two apart, or to report crying itself.

## 0.7.0
- Label events on the App's page: **Bark** or **Not a bark**. The answer is kept with
  the sound clip, and a labelled clip is not removed with old events (its pictures and
  videos are), so the clips add up to a set the model can be retrained on.

## 0.6.2
- Docs: the microphone — the original author's explanation of the Andrea array, how the
  direction reads, and what to expect from other microphones.

## 0.6.1
- The App's page (and with it the recordings) answers only Home Assistant's ingress
  gateway. Before, another App on the same machine could read it without a login.

## 0.6.0
- The bark plays with the video: each camera video gets the microphone's sound,
  lined up in time (`video_with_sound`, on by default). The sound clip is
  lengthened to cover the video.

## 0.5.1
- Every bark event gets its camera pictures: the cooldown now only limits repeated
  captures inside one event (an event 20 s after another had sound but no pictures).
- The log no longer fills with ALSA device-probe lines at every start.

## 0.5.0
- Bark events: the sound clip, the camera pictures and the videos of one bark are
  saved together under the bark's time, in the media folder `woofalytics`.
- The App's page lists the events: the sound next to the pictures and videos.
- `keep_events` (default 100) replaces `max_clips`: how many events back are kept.
- Sound clips moved from `/share/woofalytics` to the media folder; clips already in
  `/share/woofalytics` are left where they are.

## 0.4.0
- The whole detection logic is configurable: confirmation (`confirm_hits` of
  `confirm_windows`), rate limits, how long Barking stays on; `threshold` can go
  down to 0.05. Defaults are unchanged. The docs explain each step and how to tune.

## 0.3.0
- Cameras: choose any number of Home Assistant cameras in the options; each bark
  saves a picture from every one to the media folder `woofalytics`, and optionally
  a video. New **Last bark picture** entity.

## 0.2.0
- Works with any microphone, not only the Andrea array: the default `device` is now
  empty (first microphone found). Existing installs keep their saved option.
- One-channel microphones: barks are detected as before; the direction is reported
  as unknown instead of a meaningless number.
- The log lists every microphone with its channels, and says so when the `device`
  option matches none of them.
- MQTT is optional: without a broker the App runs with its web page and clips.
- New `max_clips` option (default 200): older clips are removed.
- Option names and descriptions in the configuration page.

## 0.1.1
- Only a real microphone counts: no more "listening" with nothing plugged in.

## 0.1.0
- First version.
