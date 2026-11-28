# Changelog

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
