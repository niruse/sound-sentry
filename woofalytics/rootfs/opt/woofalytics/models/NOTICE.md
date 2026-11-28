# The models in this folder

- `traced_model.pt` - the bark model of the original Woofalytics project, by Mortaza (Morrie)
  Doulaty, MIT license (see `../LICENSE`). Unchanged.
- `yamnet.tflite` - YAMNet, an audio event classifier trained on AudioSet, by Google.
  Apache License 2.0 (https://www.apache.org/licenses/LICENSE-2.0). Unchanged, as published
  for MediaPipe:
  https://storage.googleapis.com/mediapipe-models/audio_classifier/yamnet/float32/1/yamnet.tflite
  (SHA-256 4d8b4a53282dc83ef04e3e7dbc4fbc98082e34e44ed798e16c3a0cdd4c584faf). Its 521 class
  names are packed inside the file. Model card: https://www.kaggle.com/models/google/yamnet
