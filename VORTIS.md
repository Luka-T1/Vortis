# Vortis feature guide

Vortis is an extension of Mark LVII: the "Chaos core" reactor HUD, hand-gesture control, and mouse-free Inventor modelling.

## Install and launch

Once, from the project folder:

```
Vortis.cmd
```

or `powershell -ExecutionPolicy Bypass -File scripts\install-vortis.ps1`. The script creates `.venv`, installs the dependencies, shortcuts and autostart.

After that, Vortis can be started in any of these ways:

| Way | What it does |
|---|---|
| `Ctrl+Alt+J` | anywhere in Windows: opens Vortis, or brings it to the front and wakes it |
| `Win+R` then `vortis` | the same, and it works from any terminal too |
| Vortis icon | desktop and Start menu |
| Windows sign-in | Vortis starts hidden in the tray and waits for the wake word |

Only one copy runs at a time; every later launch just shows the window. `vortis --quit` shuts Vortis down, `scripts\install-vortis.ps1 -Uninstall` removes the shortcuts and autostart.

## HUD

The home screen is the reactor HUD (`gui/web_hud/hud.html`) inside the app window. It shows the state (listening, thinking, speaking, asleep), per-core load, network, events, devices, models, hand tracking and tasks. While Vortis speaks, the vortex speeds up and the core pulses crimson.

The bottom left corner shows the task strip while Vortis is working: up to three jobs with their latest step, how long they have run, and a progress bar where the amount of work is known. A job that needs an answer comes first in amber, and a finished or failed one stays for 20 or 60 seconds. The strip is empty when nothing runs and hidden while the modelling desk is open; "close the window" leaves it alone, because it is a status and not a window.

Holding a click or a pinch opens the revolver of the foreground app (see "Revolver"). Double-click the reactor to listen.

The same HUD is available on the network for a TV and a phone: `http://<computer-ip>:8766/?k=<key>` (the key is in `~/.vortis/hud_key`, and the link is shown in the "Phone" menu). To open it automatically on a Fox Android TV, enable network debugging on the TV and add `"tv_adb": "<tv-ip>"` to `config/api_keys.json`. The TV's camera and microphone are never used. `"hud_web": false` brings back the old screen.

The look is changed in the settings under HUD LOOK or by voice: background, motion, glow, scanlines, and three options that are off or neutral until chosen. "Put the core in the middle" shows the Arc Core, with processor and memory as arcs and a voice line that follows the sound; it gives way to panels, cards, documents and the modelling desk. "Clearer panels" or "solid panels" sets how see-through the panels are. "Parallax on" makes the core lean towards the pointer, and with a graphics card the background moves too.

### Lock and PIN

SETUP, UNLOCK PIN sets a PIN of your own, and LOCK NOW (or "lock yourself") covers the window and stops the microphone, typing and commands from the dashboard until the PIN is entered or Face Lock sees you. The lock survives a restart. Only a salted hash of the PIN is kept; it is never entered by voice, and after five wrong tries each new one has to wait longer. Without a PIN nothing changes and Vortis never locks by itself at start. Forgotten PIN: close Vortis and delete `lock_pin` and `lock_on` from `config/api_keys.json`.

### Language

Vortis speaks the language you chose. Say "answer in the language I write" and it follows you instead: a typed message is recognised on this computer, the first answer is already in that language, and one foreign word does not move the conversation. Choosing a language turns this off.

### Code on the TV

Say "show the code on the TV", then what you want: "write me a function that …", "make the button red", "undo". Vortis changes the file that is open in front in VS Code (or the one you name), the TV types the new lines out in large letters and then shows a live picture of the VS Code window.

- The page is `http://<computer-ip>:8766/tv?k=<key>`; with `tv_adb` set it opens on the TV by itself. Without it, press `Win+K` on the computer and pick the TV to mirror the whole screen; writing code works the same.
- Save the file first: Vortis refuses to touch a file with unsaved changes in the front tab.
- The picture is of the editor only. "Show the whole screen on the TV" shows everything except messengers, social networks, mail, banking and password managers, which are blacked out. "Stop the TV picture" ends it.
- The file goes to the coding model chosen in the settings; files with keys or passwords are refused.

## Hands

Computer camera, MediaPipe, three modes. The mode follows the foreground window (Inventor selects Inventor, Vortis selects HUD, anything else selects desktop), and a voice command locks it: "hands on Inventor", "gestures for desktop", "air mouse", "gestures automatic". Voice always takes priority over a gesture.

| Mode | Gestures |
|---|---|
| HUD | the index finger steers the crosshair, a pinch opens the menu, releasing selects; a pinch on a document moves it, on the 3D part turns it; two pinched hands make either bigger or smaller; two fingers held together scroll the document |
| desktop | a V sign turns on the air mouse, the index finger moves the cursor, a pinch is a click, holding a pinch is a drag |
| Inventor | a pinch turns the model, two hands apart or together zoom, two hands moving the same way slide it |

The same by voice (`plugins/hud_panels.py`): "move it left", "make it bigger", "back to normal", "scroll down", "turn the part left", "show it again", "show the 3D part", "full screen". In Inventor: "turn the model left", "closer", "slide it right".

If fingers are read badly, close Vortis and run `python scripts/gesture_check.py`: 40 seconds in front of the camera, and it writes speed, light, hand size and steadiness to `~/.vortis/metrics/gesture_check.json`. Numbers only, no pictures.

Gestures can be changed in `~/.vortis/gestures.json`, per mode under the `"modes"` key, for example `{"modes": {"inventor": {"swipe_up": "inventor_top"}}}`.

## Modelling desk

"Give me the display" or "modelujemo deo" opens a 3D desk on the Jarvis screen (`core/clay.py`, `plugins/clay.py`). "Make a cube" puts a body on it: box, cylinder, cone or sphere. Bodies marked CUT (red) are taken away from the others.

| Hand | What it does |
|---|---|
| pinch a body and move | CLAY pulls the skin out or pushes it in under the fingers (the dashed ring is its reach: S, M, L), SMOOTH evens it out, PULL stretches the face under the hand, MOVE slides it over the floor, LIFT raises it, TURN turns it in steps of 15 degrees |
| two pinched hands | apart sideways stretches the selected body across, up and down makes it taller, on a slant scales all of it. With CLAY and both hands on the body, each hand pulls its own spot |
| two pinched hands beside the bodies | apart zooms in, together zooms out, moving both moves the view |
| pinch beside the bodies and move | turns the view |
| pinch a button | adds, copies, deletes, undoes, sends to Inventor |

Sizes snap to 1 mm ("snap 5" for 5 mm) and can be said exactly ("height 25"). The desk is kept in `~/.vortis/clay.json`. "Show me this in Inventor" builds a new part (`core/inventor/clay.py`): each body is a sketch and a feature, touching solids are joined, cuts are taken away, and the volume of every body is checked against the desk. The desk itself stays as it was.

"Pravimo nosač motora, kreni od kocke" (action `blueprint`, `core/clay_plan.py`) shows the starting shape at once and then a starting model laid out by Gemini; if the user has already changed the shape, the model is dropped. By voice the skin can also be smoothed, rounded, tapered, twisted, bent, bulged or pushed on a side, and MIRROR changes both sides alike.

A sculpted body keeps its points in square patches (`core/clay_net.py`), and one cubic spline surface runs through each patch, so it reaches Inventor as a closed solid with 6 or 14 smooth faces.

LIVE (`core/inventor/clay_live.py`) lets Inventor follow: triangles while the hand holds the clay, a real solid a quarter of a second after it lets go. It starts by itself when Inventor is already running, otherwise on "nek se menja i u Inventoru". Closing the desk pauses it and opening it goes on in the same part. Check on the PC: `python scripts/inventor_clay.py`.

## Revolver

Holding a finger (or a click) opens a cylinder with chambers around the finger. Moving the finger onto a chamber pops out its bullets, releasing on a bullet fires it, and releasing in the centre cancels. The content depends on the foreground app (`core/revolver.py`). Bullets only navigate and adjust the app; none of them launches, opens or closes an application, which is voice-only, and `revolver.check()` verifies this.

| Inventor | Bullets |
|---|---|
| VIEW | ISO, TOP (bird's-eye), FRONT, RIGHT, FIT, SECTION (X/Y/Z cut, moved from the chip) |
| PLAN | DRAW, HOLE, POCKET, SLOT, BOSS: the hologram switches to a top-down view with a grid, the finger draws on the top face and it becomes a hole, pocket, slot or boss at that spot; LIGHTEN: lightening holes through the top face |
| SHAPE | PULL, FILLET, CHAMFER, SHELL, MIRROR (across YZ), PATTERN (circular, 4) |
| MEASURE | DIMS (dimensions on the hologram, always on), MEASURE (two points), MASS (mass, volume, centre of gravity), MATERIAL (Al 7075-T6 → Ti-6Al-4V → CFRP → 4340), PARAMS, CHECK |
| REF | IMAGE (the newest picture from Pictures/Downloads/Desktop as a backdrop on the top plane, at the part's width), PHOTO (photograph a paper sketch with the camera), TRACE (Vortis reads the dimensions from the picture and waits for your yes), SNAP (grid 0.5/1/5/10 mm) |
| OUT | UNDO, REDO, SAVE, STEP, STL, STATUS |

Vortis proposes the sizes (`core/inventor/sizes.py`): holes at ISO clearance sizes M2-M20 or a drill series, wall, radius and chamfer taken from the part's smallest dimension, a pocket leaves a floor, and lightening holes keep their distance from the edge and from each other.

## Inventor

By voice, without touching Inventor (Inventor 2023, COM through pywin32). Examples: "new part", "box 60 by 40, height 20", "hole diameter 8 in the centre", "fillet the vertical edges 3 millimetres", "shell 2 millimetres open at the top", "circular pattern of 6", "parameter wall 4", "front view", "export STL", "mirror across YZ", "material titanium", "what is the mass", "lighten the part", "hole with M6 thread, 12 deep, at 10 and 15", "make a technical drawing". Every command is one step and one undo; after each step Vortis reads the dimensions, volume, mass and feature count back from the model. Exports go to `Documents\Vortis\Inventor`.

The technical drawing (`core/inventor/drawing.py`) is an A3 PDF with three views and an isometric. It dimensions the overall size, holes, threads and the positions of straight edges; each value is checked against the model, and Vortis says what it could not dimension. Fillets, chamfers and pocket depths are not dimensioned. `python scripts/inventor_drawing.py` checks threads M4-M12 and the drawing in real Inventor.

Versions (`core/inventor/versions.py`): "save a version called before the holes", "list the versions", "compare version 2 with the part now", "go back to version 2". Each version is a full `.ipt` copy in `Documents\Vortis\Inventor\Versions` with its size, volume, mass, material, features and parameters. Going back replaces the open part and its file, but first keeps the current state as a version. It refuses while an open assembly or drawing uses the part. `python scripts/inventor_versions.py` checks it in real Inventor.

## Specialists

`specialists/*.md` holds one specialist each (mechanics and CAD, structures and FEA, aero, thermal, electrical, embedded, control and robotics, materials, neuro, software, maths, physics, business, tutor, markets). Add your own as a `.md` in `~/.vortis/specialists/` with the same header format; the same name replaces the built-in one. By voice: "ask the aero specialist ...", or just ask and Vortis picks one; "ask the panel ..." sends the question to two to four at once and merges the answers. Every number is computed in Python (`core/pycalc.py`), and the answer is shown on screen and spoken. Without a Claude account a local model answers, with a note saying so.

`specialists/agency/` holds 22 more specialists adapted from [agency-agents](https://github.com/msitarzewski/agency-agents) (MIT, licence in the same folder): multi-agent systems, AI engineer, software architect, code review, rapid prototype, prompts, RAG, training your own model, IoT, technical writing, DevOps, security, reality check, statistician, literature review, financial analyst, investment, civil engineering, business strategy, grants, MCP servers, project management.

## TV by voice

Once: turn on Network debugging on the TV (Developer options), run `winget install Google.PlatformTools` on the computer, make sure the TV has a web browser (for example TV Bro), then say "connect the TV" and choose "Always allow" on the TV. Vortis finds the TV on the home network and saves its address as `tv_adb`.

After that: "put this on the TV", "take it off the TV", "is the TV connected?". Vortis says the HUD is on the TV only after the TV has loaded the page; otherwise it names what is missing. "Show the HUD on my phone" opens the phone link. Without any setup, `Win+K` mirrors the whole screen of the computer to the TV.

## Discord

"What is new on Discord" reads the servers where your own bot was added and shows a short summary with a button to each message. It only reads: the code has no call that sends, replies or reacts. It does not see your private messages; those, like mentions, are known only from Windows notifications.

Once: at discord.com/developers/applications make an application, on the *Bot* page turn on *Message Content Intent* and copy the token, put `DISCORD_BOT_TOKEN=...` in `~/.vortis/cloud-keys.env`, then say "connect Discord" and pick a server. That needs the *Manage Server* permission there. For a server that is not yours, make a small private server, add the bot to it, and press *Follow* on the other server's announcement channel (megaphone icon): its posts then arrive in your server and Vortis reads them.

The first reading covers the last 24 hours, later ones everything since. "Skip the channel general", "follow the word hackathon on Discord" shape what counts. Texts go to Claude without author names, e-mails, phone numbers and keys, and never to a free model, because Discord forbids training on them; without Claude the strongest messages are shown as they are. Vortis stores only the reading position, not the messages.

## Saved videos and suggestions

Instagram has no API for saved posts and does not allow automated access, so Vortis reads the official export instead. Say "open the Instagram export" and confirm it once: only *Saved*, JSON, weekly, to Google Drive. Vortis finds the file in the Drive folder next to the Duet folder or in Downloads (`INSTAGRAM_EXPORT_DIR` in `~/.vortis/cloud-keys.env` names another one). "Process my saved videos" takes topics and ideas from the captions of the five newest posts and sends them to Duet. The video itself is not in the export.

"Suggest videos" adds two YouTube videos to the private playlist *Vortis predlozi*. Removing one from the playlist lowers its topic. Once: make a Google Cloud project, enable YouTube Data API v3, make an OAuth client of type *Desktop app*, add yourself as a test user, put `YOUTUBE_CLIENT_ID=...` and `YOUTUBE_CLIENT_SECRET=...` in `~/.vortis/cloud-keys.env`, then say "connect YouTube". While the Google app is in testing the sign-in lasts seven days.

"Do this every week" turns on both steps on Sundays at 10:00; until then only the export is read, on this computer.

## F1 rules

Open a part and say what it is, for example "this is a front brake disc, check the F1 rules". Vortis measures it, names the article for each limit, and lists what it could not check. It remembers the part and checks it again after every change, also one made by hand in Inventor (once Vortis has connected to Inventor in that session). It speaks up only when the list of broken rules changes; every result is shown on the HUD. "Stop checking the F1 rules for this part" turns it off.

| Part | Measured | Needs |
|---|---|---|
| brake disc, front or rear | diameter, thickness, round cooling holes | |
| upright, front or rear | material, joint positions, nothing inboard of the rim plane, wheel origin from the car centre | work points such as `front_wheel_center` and `front_lbj` in vehicle axes, and the distance from the wheel centre to the inner rim plane |
| brake caliper | material | |
| suspension fairing, front or rear | largest dimension, symmetry, aspect ratio, load line, in 25 sections | work points `load_line_in` and `load_line_out` |

The limits come from the FIA 2027 F1 Regulations, Section C, Issue 05 of 10 December 2026, and sit at the top of `core/inventor/f1_rules.py`. A new issue has to be entered there by hand. This is a help while designing, not proof that a part is legal: FIA reference volumes, loads, tests and everything listed as not checked stay open.

## Social networks

"Make a LinkedIn and X post about ..." puts a draft on the HUD card. "Change post 2: ...", "drop post 1", "remind me on Friday at 18 to publish 1", "what have I published" work by voice too. A planned time only brings the card back; nothing is ever published without your click on that exact text, and every button does nothing while `VORTIS_SEND_ENABLED` is not `1`. To publish on X alone, leave that at `0` and put `VORTIS_SOCIAL_SEND=x` in `~/.vortis/cloud-keys.env` (`x,linkedin` for both): it opens only *Objavi direktno* on the named networks, while messages, mail and clicks in other windows stay blocked.

| Network | What the click does |
|---|---|
| LinkedIn, X (connected) | publishes the text through the official API, one attempt; replies and drafts with media still open the page |
| LinkedIn, X (not connected), GitHub | opens the network's page with the text filled in |
| Instagram, Facebook | copies the text and opens the page; their APIs do not publish text to a personal profile |

To connect, make your own app on the network's developer page and put its id in `~/.vortis/cloud-keys.env`, then say "connect LinkedIn" or "connect X":

- LinkedIn: products *Share on LinkedIn* and *Sign In with LinkedIn using OpenID Connect*, redirect URL `http://localhost:8917/callback`, `LINKEDIN_CLIENT_ID=...` and `LINKEDIN_CLIENT_SECRET=...`. The sign-in lasts 60 days.
- X: app type *Native App*, *Read and write*, callback `http://127.0.0.1:8917/callback`, `X_CLIENT_ID=...`. X charges each post to your API credit (about 0.015 USD, 0.20 USD with a link, December 2026).

### What you saved

- "Read my X bookmarks" shows a card with the price and reads only after your click: the newest 20 by default, at most 100 at a time. A bookmark costs 0.001 USD when the X app is yours, otherwise up to 0.005 USD. Vortis counts the higher price and stops at 0.50 USD a month; `VORTIS_X_READ_LIMIT=1` in `~/.vortis/cloud-keys.env` changes the limit.
- "Open the LinkedIn export" opens the page where you ask for your data; when the file is in Downloads, say "load the LinkedIn export". It holds only links and dates, so the topic comes from the words in the link, or you name it: "the topic of post 2 is aerodynamics".
- "Process my saved posts" turns the texts into topics and ideas. Only the text of the posts goes to the model.

If the answer from the network never arrives, Vortis says the outcome is unknown and does not try again; check the network first.

## WhatsApp and mail

**Locked for now.** WhatsApp, mail, Discord, Telegram, Signal and Messenger are on a list in the code (`LOCKED_NETWORKS` in `core/send_guard.py`). No switch or click opens them; they stay there until sending has been proven on the less important networks and you say so. Vortis never types or clicks in a messaging or mail window, whatever the switches say.

After a network is taken off that list, Vortis can still reach only you: WhatsApp only in your own chat with yourself, mail only in your own mailbox.

- WhatsApp, one time: `python -m scripts.connect_own whatsapp` and enter your number. After that "write to myself on WhatsApp" opens your own chat with the text ready, and you press Enter.
- Gmail, one time: in Google Cloud make a project, turn on the Gmail API and make an OAuth client of the type Desktop app; then `python -m scripts.connect_own gmail <downloaded file>`. Google gives Vortis only the permission to add a mail to your mailbox (`gmail.insert`), which cannot send or read.
- Vortis has no code that presses Enter in WhatsApp.

## Models

Every job goes first to the cheapest model that fits: Gemini, then DeepSeek, then local Ollama. Claude comes last and only for hard tasks (analysis, design, proofs, comparisons), or when you ask for "deep". An empty answer or a call to a tool that does not exist goes straight to the next model; a model that returns an error rests for 45 s, and after a rate limit (429, quota) for 10 min. On the HUD, the MODELS panel shows which model is working and on what, and the MIND satellite shows the same in brief.

The easiest way to add a DeepSeek, Groq or OpenRouter key is the wizard: say "add an API key" or open SETUP, API KEYS. It opens the page where the key is made, checks the pasted key with the service itself and saves it, encrypted, in `config/api_keys.json`. The new model is used at once, without a restart. A key saved there wins over the file below.

By hand, keys go in `~/.vortis/cloud-keys.env`: `DEEPSEEK_API_KEY=...` and `MANUS_API_KEY=...`. Ollama uses the address and model from the existing settings (`llm_url`, `llm_model`). Everything else is optional, in `config/api_keys.json`:

```json
"cascade": {
  "order": ["gemini", "deepseek", "ollama"],
  "claude": "hard",
  "deepseek": {"model": "deepseek-flash", "strong_model": "deepseek-v4-pro"},
  "ollama": {"base_url": "http://127.0.0.1:11434/v1", "model": "qwen3:8b"},
  "manus": {"profile": "standard"}
}
```

`claude` can be `hard` (default), `always` (Claude rescues easy tasks too when all the cheap models fail) or `never`. With `hard`, normal analyses (with their charts) and specialists still reach Claude when every cheaper model fails, for example on a Gemini 503; the daily Claude budget still applies. For hard steps DeepSeek uses `strong_model`.

### Does it pick the right tool

`python scripts/eval_tools.py` asks the real model 109 requests in eight languages, with the app's own prompt and tool list, and writes which tool it chose. No tool is run and nothing personal is sent. It uses your Gemini key and quota; `--only sr` or `--limit 20` asks fewer. The report goes to `~/.vortis/tests`, and requests that got no answer are listed separately, not counted as wrong.

## Claude

"Pitaj Claude-a ..." or "ask Claude ..." continues one lasting conversation with Claude on your own subscription, without an API key. It survives a restart; "new conversation with Claude" starts over. Claude can look at files, run commands and use the calendar, Todoist and Drive through your claude.ai connectors. Every change waits for your CONFIRM. It counts towards `claude_daily_tokens`.

Mail: Claude can list what arrived in the last 24 hours (sender, subject, time). It opens a mail only when you ask in your own words for that mail or for a number of days ("pročitaj mejl od profesora", "pročitaj mejlove iz poslednja 3 dana"). Each request opens mail once. The text appears on the screen only and is not saved or spoken.

Jobs for the cloud (`delegate_to_duet`) can wake Duet at once instead of waiting for 7:00 or 21:00. Set it up once with `python scripts/duet_wake.py`. At most 10 wakes a day; the answer comes back through the duet folder.

## Team

"Build a team for ..." or any goal that spans several fields: a lead splits the goal into at most six steps and gives each to the matching specialist. Steps that do not depend on each other run at the same time (up to three); dependent ones wait for the previous result. A reviewer checks the work; a weak step is sent back once, at a harder tier and on another model. In the end one merged answer is shown on screen and spoken. The lead rates each step as easy, medium or hard, so easy and medium steps stay on cheap models. "Stop team" cancels.

For long jobs on the internet (broad research, a report, a small app) there is Manus: it runs in its own cloud, Vortis follows the progress and shows the result when it finishes. "Stop Manus" cancels.

## Markets

The markets specialist uses the tools from [day-trader-skill](https://github.com/Jakeschincariol/day-trader-skill) (MIT, licence in `core/market/tools/LICENSE`): scanner, news, entry, exit, a 10,000-run simulation, budget, risk, alerts, earnings reports. The data is public and free, and the working folder is `~/.vortis/trader/`.

- Alpaca **paper** account only. Put the keys in `~/.vortis/trader.env` as `APCA_API_KEY_ID=...` and `APCA_API_SECRET_KEY=...`.
- Limits live in `~/.vortis/trader/config.json` (by default a 500 USD budget, at most 10 USD loss per trade, 25 USD per day, 2 trades per day). The code enforces them, not the model.
- An order goes out only after the risk check and your CONFIRM on the HUD. "Stop trading" immediately halts trading and cancels open orders.
- Real money is disabled in the code.
- This is not financial advice; a simulation is not a prediction.
