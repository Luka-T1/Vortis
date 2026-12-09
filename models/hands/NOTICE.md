# Hand model (core/hands_dnn.py)

Comes unchanged from the OpenCV Model Zoo (https://github.com/opencv/opencv_zoo),
converted there from Google's MediaPipe Hands, and runs in OpenCV's own DNN module on
this computer only: no picture of a hand leaves it. Apache License 2.0
(`LICENSE-Apache-2.0.txt`). The pre- and post-processing in core/hands_dnn.py follows
the Model Zoo's reference code (mp_palmdet.py), Apache License 2.0.

- `palm_detection_mediapipe_2023feb.onnx` — MediaPipe palm detector, 192x192.
  sha256 `78ff51c38496b7fc8b8ebdb6cc8c1abb02fa6c38427c6848254cdaba57fcce7c`

It is used only as a fallback for the privacy face blur (keeping hands sharp) when
MediaPipe is not installed; the MediaPipe gesture recognizer stays the primary detector.
