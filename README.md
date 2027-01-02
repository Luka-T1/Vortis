# Vortis

Vortis is a local-first desktop assistant with a camera-driven HUD. It listens, speaks, sees the screen, follows hand gestures from your webcam and operates the computer on your behalf. The assistant runs on your machine, keeps its memory in local files and lets you choose which speech, language-model and voice providers it talks to, including fully local ones.

It runs on Windows, macOS and Linux. The Windows build has the most features (global hotkey, tray autostart, Autodesk Inventor control).

## Features

- **Voice.** Streaming voice conversation with a wake word, mute and sleep commands, and a configurable speech-to-text and text-to-speech engine (cloud or local).
- **Reactor HUD.** A web-based heads-up display inside the app window showing assistant state, system load, models, events, devices and tasks. The same HUD can be opened on a TV or a phone over the local network.
- **Hand gestures.** The webcam is tracked with MediaPipe. Gestures drive the HUD, the desktop (air mouse, scrolling, dragging) and 3D modelling. A radial "revolver" menu opens on a held pinch and offers context-sensitive actions for the foreground app.
- **Providers.** Gemini Live for native audio, OpenAI-compatible endpoints, Ollama and other local servers, DeepSeek, a Claude account, Whisper for local speech recognition and Piper or system voices for local speech. Requests go to the cheapest suitable model first and escalate only for hard tasks.
- **Plugins and actions.** Around forty plugins and a set of computer-control actions: files, browser, windows and settings, reminders and routines, documents and spreadsheets, charts, study mode, a morning brief, study/work/rest modes switched by voice, and an evening report built on the PC without any model.
- **Background tasks.** Long research and drafting jobs run as checkpointed background agents that survive restarts and produce cited Markdown reports.
- **Specialists.** Domain specialists defined as Markdown files in `specialists/` (engineering, software, maths, business and more) that can be combined into a team for multi-step goals.
- **Privacy controls.** Screens are blurred before they are sent to a model when sensitive windows are open, destructive actions need confirmation, and content from outside (web pages, mail) is marked as untrusted.
- **Camera faces.** Faces (with hair and ears) are blurred on the device before any webcam frame goes to Gemini. Hands are kept sharp so gestures and held objects still work (hand detection uses MediaPipe when it is installed; without it faces are still blurred). If a face cannot be checked, the picture is not sent. To opt out, set `privacy.camera_faces` to `send` in your settings; the default is `hide`. Without MediaPipe, hands are found with a bundled palm detector (OpenCV DNN).
- **Face Lock.** The webcam learns your face for the current run (never saved). While you are away the assistant stops taking input from the PC (microphone, typing, dashboard) until it sees you again; someone else at the PC also locks Windows. A PIN of your own opens the lock screen too.
- **Cameras and sensors.** Pick the webcam by name ("use the Logitech camera"). The HUD shows which sensors are in use, with a STOP ALL button.
- **Apps and windows.** Opens any installed app by name, and lists, focuses, snaps, minimises and closes windows. Works across monitors with different scaling.
- **Weather.** Real numbers from MET Norway (no key), with Open-Meteo as a fallback.
- **Plugins panel.** "Show plugins" (or PLUGINS on the main menu) lists every plugin, what it does and whether it is on; it hides itself after about 20 seconds.

See [VORTIS.md](VORTIS.md) for the feature guide (HUD, gestures, revolver, Inventor, models, team mode).

## Requirements

- Python 3.11, 3.12 or 3.13
- A microphone and speakers for voice interaction; a webcam for hand gestures
- Windows 10/11, macOS or Linux (on Linux use an X11 session; Wayland does not allow synthetic input or screen capture)
- An API key for the engine you choose. A fully local setup (Whisper, Ollama, Piper or system voice) needs no key and no account.
- No GPU is required.

## Install and run

On Windows, from the project folder:

```
Vortis.cmd
```

or

```
powershell -ExecutionPolicy Bypass -File scripts\install-vortis.ps1
```

The script creates a `.venv`, installs `requirements.txt`, and adds a desktop and Start menu shortcut, a global `Ctrl+Alt+J` hotkey and optional autostart. `scripts\install-vortis.ps1 -Uninstall` removes them again.

On any platform you can install and start it by hand:

```
python setup.py        # installs the dependencies for your operating system
python main.py
```

`pip install -r requirements.txt` also works. Optional components (wake word, local speech recognition, local voice) are installed from the settings panel inside the app.

## Configuration

Settings are stored under `config/` and `~/.vortis/`. API keys and provider credentials go in `config/api_keys.json`, which is created on first run and is listed in `.gitignore`. Never commit it. Keys for the optional model cascade go in `~/.vortis/cloud-keys.env`.

Minimal example:

```json
{
  "gemini_api_key": "YOUR_KEY",
  "cascade": {
    "order": ["gemini", "deepseek", "ollama"],
    "claude": "hard"
  }
}
```

To run Vortis on your own model, leave the Gemini key empty on the setup screen. The ENGINE & PROVIDERS panel opens; choose Ollama, LM Studio, llama.cpp, vLLM, another hosted service or "Something else" with your own address, then press TEST. That model then also answers side jobs, such as summaries and questions about documents. A model on your own computer is given only the most important tools at first; raise "Tool limit" in the same panel if it can handle more.

Optional values in `.env` or `~/.vortis/cloud-keys.env`:

| Name | Meaning |
| --- | --- |
| `VORTIS_BLOCKED_REPOS` | GitHub repositories Vortis must never show or touch, separated by commas |
| `DUET_DIR` | Folder shared with a second agent in the cloud. Without it that feature stays hidden and Vortis runs every routine itself |

Engines, voices, languages and the wake word are chosen in the app under the settings panel (ENGINE & PROVIDERS, WAKE WORD). The default assistant language is English; say "let's work in Serbian" (or any other language) to change it for a session.

## Customizing the main menu

The radial menu on the HUD is yours to arrange, by voice. It holds up to eight entries.

- "Put the weather on the main menu."
- "Make the menu for studying." / "Change the main menu to work mode."
- "Take INVENTOR off the menu." / "Move Camera to first place."
- "What is on my menu?" / "Reset the menu."

Each entry is a built-in HUD feature (holo, tv, phone, camera, view, memory, inventor, clay), a panel (logger, devices, models, tasks, hands, plugins), an allowed app, a web address, or a sentence that is sent to the assistant as if you had typed it (for example "What's the weather today?"). Typed sentences follow the same rules as typed commands, so the assistant must be awake.

| Template | Entries |
| --- | --- |
| essentials (default) | Camera, Holo, View, Memory, Weather, Agenda, Music, Notes |
| work | Mail, Agenda, Focus, Notes, Files, Browser, Tasks, View |
| study | Focus, Cards, Quiz, Notes, Search, View, Camera, Memory |
| media | Music, TV, Phone, Camera, Volume Up, Volume Down, View, Holo |
| maker | Inventor, Holo, Camera, View, TV, Phone, Devices, Models |

The menu is saved in `~/.vortis/home_menu.json`. Delete the file, or say "reset the menu", to return to the essentials. The row of circles on the holo desk is a separate list, the dock (`~/.vortis/dock.json`).

## Your data

Everything stays on your machine unless you choose a hosted provider. There is no Vortis server and no telemetry.

| What | Where |
|---|---|
| API keys and provider credentials (encrypted with Windows DPAPI on Windows and AES-256-GCM on Linux and macOS; stored as plain text only when the system offers no place for the encryption key) | `config/api_keys.json` |
| Dashboard TLS certificate and key | `config/certs/` |
| What the assistant remembers | `memory/long_term.json` |
| Background tasks and checkpoints | `memory/tasks/` |
| Task reports | `reports/` |
| Routines and quiet hours | `memory/routines.json` |
| Weather places and forecasts (cache) | `~/.vortis/weather_cache.json` |

All of these are ignored by git. If you ever commit a key, revoke it; deleting the file in a later commit does not remove it from history.

## Testing

```
python -m pytest -q
```

The suite runs without a microphone, camera or network access. Add `-x` to stop at the first failure.

## Project layout

| Path | Contents |
|---|---|
| `main.py`, `ui.py` | Application entry point and Qt window |
| `core/` | Voice session, routing, memory, gestures, HUD state, task engine |
| `gui/` | Qt widgets and the web HUD (`gui/web_hud/`) |
| `providers/` | Speech, language-model and voice provider adapters |
| `plugins/`, `actions/` | Tools the assistant can call |
| `specialists/`, `agents/` | Specialist and background-agent definitions |
| `dashboard/` | Phone and TV dashboard server |
| `tests/` | pytest suite |

Contributor rules for code changes are in [AGENTS.md](AGENTS.md).

## License

Vortis is based on Mark LVII by FatihMakes and is licensed under CC BY-NC 4.0 (non-commercial use only). Portions come from [MARK 58](https://github.com/FatihMakes/Mark-LVIII) by FatihMakes (CC BY-NC 4.0). `core/face_model.obj` and `models/hands/` come from MediaPipe and the OpenCV model zoo (Apache 2.0).

See [LICENSE](LICENSE) and [NOTICE](NOTICE).
