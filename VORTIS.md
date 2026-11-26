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

Držanje klika ili štipanje otvara radijalni meni: Inventor, TV ekran, telefon, hakatoni, grafik, memorija. Dvoklik na reaktor = slušaj.

Isti HUD je na mreži za TV i telefon: `http://<ip-računara>:8766/?k=<ključ>` (ključ je u `~/.vortis/hud_key`, a link se vidi iz menija „Telefon“). Za automatsko otvaranje na Fox Android TV-u uključi mrežno debagovanje na TV-u i u `config/api_keys.json` dodaj `"tv_adb": "<ip-tv-a>"`. Kamera i mikrofon TV-a se nikad ne koriste. `"hud_web": false` vraća stari ekran.

## Ruke

Kamera računara, MediaPipe, tri režima. Režim prati prozor u prvom planu (Inventor → Inventor, Vortis → HUD, ostalo → desktop), a glas ga zaključava: „ruke na Inventor“, „gestovi za desktop“, „vazdušni miš“, „gestovi automatski“. Glas uvek ima prednost nad gestom.

| Režim | Pokret |
|---|---|
| HUD | kažiprst vodi nišan, štipanje otvara meni, puštanje bira |
| desktop | znak V pali vazdušni miš, kažiprst vodi kursor, štipanje je klik, držanje štipanja je prevlačenje |
| Inventor | pesnica okreće model, štipanje pomera, dve ruke zumiraju, prevlačenje levo/desno = undo/redo, otvoren dlan = ceo model, V = izometrija, palac gore = potvrdi |

Gestovi su promenljivi u `~/.vortis/gestures.json`, a po režimu pod ključem `"modes"`, npr. `{"modes": {"inventor": {"swipe_up": "inventor_top"}}}`.

## Inventor

Glasom, bez dodira Inventora (Inventor 2023, COM preko pywin32). Primeri: „novi deo“, „kutija 60 puta 40, visina 20“, „rupa prečnika 8 na sredini“, „zaobli vertikalne ivice 3 milimetra“, „ljuska 2 milimetra otvorena gore“, „kružni niz 6 komada“, „parametar zid 4“, „pogled spreda“, „izvezi STL“. Svaka komanda je jedan korak i jedan undo; Vortis posle svakog koraka pročita iz modela dimenzije, zapreminu, masu i broj karakteristika. Izvozi idu u `Dokumenti\Vortis\Inventor`.

## Radar hakatona za AID

Svako jutro u 07:00 (ili pri prvom pokretanju posle toga ako je računar bio ugašen) Vortis skenira Devpost i Devfolio, oceni svaki hakaton prema profilu AID-a i pokaže najbolje na HUD-u. Profil je `~/.vortis/aid_profile.md`: ključne reči sa težinama, lokacije i izuzeci, slobodno ga menjaj. Glasom: „koji hakaton odgovara AID-u“, „skeniraj hakatone“.

## Specijalisti

U `specialists/*.md` je po jedan specijalista (mehanika i CAD, strukture i FEA, aero, termika, elektro, embedded, upravljanje i robotika, materijali, neuro, softver, matematika, fizika, biznis, tutor, berza). Svoje dodaješ kao `.md` u `~/.vortis/specialists/`, isti oblik zaglavlja; isto ime zamenjuje ugrađenog. Glasom: „pitaj aero specijalistu ...“, ili samo pitanje pa Vortis bira; „pitaj panel ...“ šalje pitanje dvojici do četvorici odjednom i spaja odgovore. Svaki broj se računa u Python-u (`core/pycalc.py`), odgovor ide na ekran i izgovara se. Bez Claude naloga odgovara lokalni model, uz napomenu.

U `specialists/agency/` su još 22 specijaliste prilagođena iz [agency-agents](https://github.com/msitarzewski/agency-agents) (MIT, licenca u istom folderu): višeagentski sistemi, AI inženjer, softverski arhitekta, pregled koda, brzi prototip, promptovi, RAG, treniranje sopstvenog modela, IoT, tehnička dokumentacija, DevOps, bezbednost, provera realnosti, statističar, pregled literature, finansijski analitičar, investicije, građevina, poslovna strategija, grantovi, MCP serveri, vođenje projekta.

## Berza

Specijalista za berzu koristi alate iz [day-trader-skill](https://github.com/Jakeschincariol/day-trader-skill) (MIT, licenca u `core/market/tools/LICENSE`): skener, vesti, ulaz, izlaz, simulacija od 10.000 ponavljanja, budžet, rizik, upozorenja, izveštaji o zaradi. Podaci su javni i besplatni, radni folder je `~/.vortis/trader/`.

- Samo Alpaca **paper** nalog. Ključeve upiši u `~/.vortis/trader.env` kao `APCA_API_KEY_ID=...` i `APCA_API_SECRET_KEY=...`.
- Granice u `~/.vortis/trader/config.json` (podrazumevano budžet 500 USD, najviše 10 USD gubitka po trgovini, 25 USD dnevno, 2 trgovine dnevno). Proverava ih kod, ne model.
- Nalog ide tek posle provere rizika i tvog CONFIRM na HUD-u. „Stop trading“ odmah gasi trgovanje i otkazuje otvorene naloge.
- Pravi novac je isključen u kodu.
- Nije finansijski savet; simulacija nije predviđanje.
