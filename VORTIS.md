# Vortis (Mark LIX)

Vortis je nadogradnja Mark LVII: reaktor HUD „Haos jezgro“, upravljanje rukama, Inventor bez miša i dnevni radar hakatona za AID.

## Instalacija i pokretanje

Jednom, iz foldera projekta:

```
Vortis.cmd
```

ili `powershell -ExecutionPolicy Bypass -File scripts\install-vortis.ps1`. Skripta pravi `.venv`, instalira zavisnosti, prečice i autostart.

Posle toga Vortis se pokreće na bilo koji od ovih načina:

| Način | Šta radi |
|---|---|
| `Ctrl+Alt+J` | bilo gde u Windowsu: otvara Vortis ili ga vraća u prvi plan i budi |
| `Win+R` → `vortis` | isto, a radi i u svakom terminalu |
| ikonica Vortis | radna površina i Start meni |
| prijava u Windows | Vortis se pali skriven u tray-u i čeka reč za buđenje |

Uvek radi samo jedna kopija; svako sledeće pokretanje samo prikaže prozor. `vortis --quit` gasi Vortis, `scripts\install-vortis.ps1 -Uninstall` uklanja prečice i autostart.

## HUD

Početni ekran je reaktor HUD (`gui/web_hud/hud.html`) u prozoru aplikacije. Pokazuje stanje (slušam, razmišljam, govorim, spavam), opterećenje po jezgru, mrežu, događaje, uređaje, modele, praćenje ruke i zadatke. Dok Vortis govori vrtlog ubrzava i jezgro pulsira grimizno.

Držanje klika ili štipanje otvara revolver aplikacije koja je u prvom planu (vidi „Revolver“). Dvoklik na reaktor = slušaj.

Isti HUD je na mreži za TV i telefon: `http://<ip-računara>:8766/?k=<ključ>` (ključ je u `~/.vortis/hud_key`, a link se vidi iz menija „Telefon“). Za automatsko otvaranje na Fox Android TV-u uključi mrežno debagovanje na TV-u i u `config/api_keys.json` dodaj `"tv_adb": "<ip-tv-a>"`. Kamera i mikrofon TV-a se nikad ne koriste. `"hud_web": false` vraća stari ekran.

## Ruke

Kamera računara, MediaPipe, tri režima. Režim prati prozor u prvom planu (Inventor → Inventor, Vortis → HUD, ostalo → desktop), a glas ga zaključava: „ruke na Inventor“, „gestovi za desktop“, „vazdušni miš“, „gestovi automatski“. Glas uvek ima prednost nad gestom.

| Režim | Pokret |
|---|---|
| HUD | kažiprst vodi nišan, štipanje otvara meni, puštanje bira |
| desktop | znak V pali vazdušni miš, kažiprst vodi kursor, štipanje je klik, držanje štipanja je prevlačenje |
| Inventor | pesnica okreće model, štipanje pomera, dve ruke zumiraju, otvoren dlan = ceo model, V = izometrija |

Gestovi su promenljivi u `~/.vortis/gestures.json`, a po režimu pod ključem `"modes"`, npr. `{"modes": {"inventor": {"swipe_up": "inventor_top"}}}`.

## Revolver

Držanje prsta (ili klika) otvara cilindar sa komorama oko prsta. Prst na komori izbacuje njene metke, puštanje na metku ga ispaljuje, puštanje u centru odustaje. Sadržaj zavisi od aplikacije u prvom planu (`core/revolver.py`). Meci samo navigiraju i podešavaju aplikaciju; nijedan ne pokreće, ne otvara i ne zatvara aplikaciju, to ide samo glasom, a `revolver.check()` to proverava.

| Inventor | Meci |
|---|---|
| VIEW | ISO, TOP (ptičja perspektiva), FRONT, RIGHT, FIT, SECTION (presek X/Y/Z, pomera se sa čipa) |
| PLAN | DRAW, HOLE, POCKET, SLOT, BOSS: hologram prelazi u pogled odozgo sa mrežom, prst crta po gornjoj površini i to postaje rupa, džep, žleb ili ispust na tom mestu; LIGHTEN: olakšavajuće rupe kroz gornju površinu |
| SHAPE | PULL, FILLET, CHAMFER, SHELL, MIRROR (preko YZ), PATTERN (kružni, 4) |
| MEASURE | DIMS (kote na hologramu, uključene stalno), MEASURE (dve tačke), MASS (masa, zapremina, težište), MATERIAL (Al 7075-T6 → Ti-6Al-4V → CFRP → 4340), PARAMS, CHECK |
| REF | IMAGE (najnovija slika iz Pictures/Downloads/Desktop kao podloga na gornjoj ravni, širine dela), PHOTO (slika papirne skice kamerom), TRACE (Vortis čita mere sa slike i čeka tvoje da), SNAP (mreža 0,5/1/5/10 mm) |
| OUT | UNDO, REDO, SAVE, STEP, STL, STATUS |

Mere predlaže Vortis (`core/inventor/sizes.py`): rupe na ISO prolazne mere M2–M20 ili niz burgija, zid, radijus i oborena ivica iz najmanje dimenzije dela, džep ostavlja dno, olakšavajuće rupe drže razmak od ivice i između rupa.

## Inventor

Glasom, bez dodira Inventora (Inventor 2023, COM preko pywin32). Primeri: „novi deo“, „kutija 60 puta 40, visina 20“, „rupa prečnika 8 na sredini“, „zaobli vertikalne ivice 3 milimetra“, „ljuska 2 milimetra otvorena gore“, „kružni niz 6 komada“, „parametar zid 4“, „pogled spreda“, „izvezi STL“, „preslikaj preko YZ“, „materijal titanijum“, „kolika je masa“, „olakšaj deo“. Svaka komanda je jedan korak i jedan undo; Vortis posle svakog koraka pročita iz modela dimenzije, zapreminu, masu i broj karakteristika. Izvozi idu u `Dokumenti\Vortis\Inventor`.

## Radar hakatona za AID

Svako jutro u 07:00 (ili pri prvom pokretanju posle toga ako je računar bio ugašen) Vortis skenira Devpost i Devfolio, oceni svaki hakaton prema profilu AID-a i pokaže najbolje na HUD-u. Profil je `~/.vortis/aid_profile.md`: ključne reči sa težinama, lokacije i izuzeci, slobodno ga menjaj. Glasom: „koji hakaton odgovara AID-u“, „skeniraj hakatone“.

## Specijalisti

U `specialists/*.md` je po jedan specijalista (mehanika i CAD, strukture i FEA, aero, termika, elektro, embedded, upravljanje i robotika, materijali, neuro, softver, matematika, fizika, biznis, tutor, berza). Svoje dodaješ kao `.md` u `~/.vortis/specialists/`, isti oblik zaglavlja; isto ime zamenjuje ugrađenog. Glasom: „pitaj aero specijalistu ...“, ili samo pitanje pa Vortis bira; „pitaj panel ...“ šalje pitanje dvojici do četvorici odjednom i spaja odgovore. Svaki broj se računa u Python-u (`core/pycalc.py`), odgovor ide na ekran i izgovara se. Bez Claude naloga odgovara lokalni model, uz napomenu.

U `specialists/agency/` su još 22 specijaliste prilagođena iz [agency-agents](https://github.com/msitarzewski/agency-agents) (MIT, licenca u istom folderu): višeagentski sistemi, AI inženjer, softverski arhitekta, pregled koda, brzi prototip, promptovi, RAG, treniranje sopstvenog modela, IoT, tehnička dokumentacija, DevOps, bezbednost, provera realnosti, statističar, pregled literature, finansijski analitičar, investicije, građevina, poslovna strategija, grantovi, MCP serveri, vođenje projekta.

## Modeli

Svaki posao prvo ide najjeftinijem modelu koji odgovara: Gemini, pa DeepSeek, pa lokalni Ollama. Claude dolazi poslednji i samo za teške zadatke (analiza, dizajn, dokaz, poređenje), ili kad tražiš „deep“. Prazan odgovor ili poziv alata koji ne postoji odmah ide sledećem modelu; model koji vrati grešku odmara 45 s, a posle limita (429, kvota) 10 min. Na HUD-u panel MODELS pokazuje koji model trenutno radi i na čemu, a satelit MIND isto to ukratko.

Ključevi idu u `~/.vortis/cloud-keys.env`: `DEEPSEEK_API_KEY=...` i `MANUS_API_KEY=...`. Ollama koristi adresu i model iz postojećih podešavanja (`llm_url`, `llm_model`). Sve ostalo je opciono, u `config/api_keys.json`:

```json
"cascade": {
  "order": ["gemini", "deepseek", "ollama"],
  "claude": "hard",
  "deepseek": {"model": "deepseek-flash", "strong_model": "deepseek-v4-pro"},
  "ollama": {"base_url": "http://127.0.0.1:11434/v1", "model": "qwen3:8b"},
  "manus": {"profile": "standard"}
}
```

`claude` može biti `hard` (podrazumevano), `always` (Claude spasava i lake zadatke kad svi jeftini padnu) ili `never`. Za teške korake DeepSeek koristi `strong_model`.

## Tim

„Napravi tim za ...“ ili bilo koji cilj koji traži više oblasti: vođa podeli cilj na najviše šest koraka i svaki da odgovarajućem specijalisti. Koraci koji ne zavise jedan od drugog rade istovremeno (do tri), zavisni čekaju rezultat prethodnog. Recenzent proveri rad; slab korak se vraća jednom, na težem nivou i drugom modelu. Na kraju jedan spojen odgovor ide na ekran i izgovara se. Vođa ocenjuje svaki korak kao lak, srednji ili težak, pa laki i srednji ostaju na jeftinim modelima. „Stop team“ prekida.

Za duge poslove na internetu (široko istraživanje, izveštaj, mala aplikacija) postoji Manus: radi u svom oblaku, Vortis prati tok i pokaže rezultat kad završi. „Stop Manus“ prekida.

## Berza

Specijalista za berzu koristi alate iz [day-trader-skill](https://github.com/Jakeschincariol/day-trader-skill) (MIT, licenca u `core/market/tools/LICENSE`): skener, vesti, ulaz, izlaz, simulacija od 10.000 ponavljanja, budžet, rizik, upozorenja, izveštaji o zaradi. Podaci su javni i besplatni, radni folder je `~/.vortis/trader/`.

- Samo Alpaca **paper** nalog. Ključeve upiši u `~/.vortis/trader.env` kao `APCA_API_KEY_ID=...` i `APCA_API_SECRET_KEY=...`.
- Granice u `~/.vortis/trader/config.json` (podrazumevano budžet 500 USD, najviše 10 USD gubitka po trgovini, 25 USD dnevno, 2 trgovine dnevno). Proverava ih kod, ne model.
- Nalog ide tek posle provere rizika i tvog CONFIRM na HUD-u. „Stop trading“ odmah gasi trgovanje i otkazuje otvorene naloge.
- Pravi novac je isključen u kodu.
- Nije finansijski savet; simulacija nije predviđanje.
