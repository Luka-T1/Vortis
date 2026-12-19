# Formula asistent: ovešenje i upravljanje

Komande se izgovaraju ili kucaju. Vrednosti iz početnog setupa su **pretpostavke** i tako su i označene dok ih ne zameniš svojim.

## Vođeni koraci

"Pokreni wizard za" + `opruge`, `amortizere`, `stabilizator`, `geometriju`, `ackermann`, `letvu`, `silu na volanu`, `prenos`, `podešavanje` ili `setup sheet`.

| Kažeš | Šta radi |
|---|---|
| broj, npr. "42" | odgovor na pitanje |
| "dalje" | zadržava ponuđenu vrednost |
| "preskoči" | zadržava je i označava kao pretpostavku |
| "nazad" | vraća prethodno pitanje |
| "objasni mi" | objašnjava pitanje, a na kraju ceo proračun |
| "izvezi" | pravi Markdown i PDF |
| "prekini wizard" | izlazi |

Iste odgovore daju dugmad na panelu. Dugme **Čarobnjaci** nudi sve teme. Dugme se pritiska mišem ili rukom: pinch drži, a puštanje na istom dugmetu je klik.

Neobična vrednost traži potvrdu, a nemoguća se odbija uz razlog.

## Proračun bez vođenja

"Izračunaj" + `opruge`, `amortizere`, `stabilizator`, `prenos`, `ackermann`, `letvu`, `volan`, `geometriju`, `podešavanje` ili `skidpad`.

Svaki proračun daje formulu, ulaze sa jedinicama i poreklom, rezultat, uobičajen opseg i proveru. Ako provera padne, piše "rezultat nije pouzdan" i zašto.

## Setup

| Komanda | Primer |
|---|---|
| promena | "postavi caster na 6", "povećaj prednju oprugu za 5" |
| povratak | "vrati" |
| čuvanje i učitavanje | "sačuvaj kao kiša", "učitaj setup kiša" |
| poređenje | "uporedi setup kiša i suvo" |
| provera poznatih problema | "proveri setup" |
| jedna strana sa svim podešavanjima | "setup sheet", "izvezi setup sheet" |
| ceo izveštaj sa svim proračunima, pretpostavkama i spiskom delova | "design izveštaj", "izvezi design izveštaj" |
| trke i pogledi | "skidpad", "ubrzanje", "autokros", "izdržljivost", "slalom", "prikaži vešanje", "gume" |

## Pravi podaci

Fajlovi idu u `%USERPROFILE%\.vortis\formula\import`.

**Tačke vešanja iz Inventora:** otvori deo ili sklop i reci "uvezi tačke iz Inventora". Čitaju se radne tačke nazvane po osovini i tački, npr. `front_lbj` ili `rear_wheel_center`, i radna osa `front_rocker_axis`. Za svaku osovinu koja se uvozi potrebna je i tačka `wheel_center`. Model može imati osu Z ili osu Y naviše; to se prepoznaje po položaju centra točka. Izmena čeka "primeni predlog".

**Uspravnik:** "napravi prednji uspravnik" ili "napravi zadnji uspravnik" pravi deo u Inventoru tačno na tačkama iz setupa. Prečnici i debljine su pretpostavke, a čvrstoća se ne proverava.

**Tačke vešanja iz fajla:** `hardpoints.csv`, komanda "uvezi tačke". Kolone su `axle;point;x;y;z`:

```
axle;point;x;y;z
front;lca_front;130;230;110
rear;wheel_center;0;585;203
```

- Jedinica je milimetar. `x` je napred, `y` od sredine vozila ka točku, `z` od tla naviše. Početak po `x` je centar točka.
- Obavezne tačke: `lca_front`, `lca_rear`, `lbj`, `uca_front`, `uca_rear`, `ubj`, `tie_in`, `tie_out`, `wheel_center`.
- Poluga i amortizer: `rod_out`, `rocker_pivot`, `rocker_axis` (pravac ose), `rod_in`, `spring_in`, `spring_ch`.
- Tačke koje nedostaju ostaju pretpostavka i biće nabrojane.

**Gume:** `tires.csv`, komanda "uvezi gume". Potrebne su kolone `SA` (stepeni), `FZ` (N) i `FY` (N); `IA` (nagib) je opciona. Trebaju bar dva opterećenja i klizanje preko 4 stepena. Računa se samo bočna sila bez nagiba točka. Fit sa R² ispod 0,9 se odbija. Prijanjanje sa ispitne trake je obično veće nego na stazi.

## Granice

Podrazumevane granice su u `core/formula/data/limits.yaml`, svaka sa jedinicom i izvorom. Svoje upiši u `%USERPROFILE%\.vortis\formula\limits.yaml`. Gde izvor nije poznat piše "iskustvena vrednost, proveriti".

Početni setup ne ispunjava jednu granicu: odnos zadnje i prednje frekvencije je 0,975, a traži se bar 1,0.

## Skidpad i ugao točkova

Na početnom setupu ugao je oko 9,7° do 95% granice, koliko daje i geometrija (L/R). Na samoj granici pada na oko 7,7° jer zadnje gume prve gube prijanjanje. To je preupravljanje, a ne greška u računu.

## Ograničenja

- Proračuni su provereni analitičkim slučajevima. Nisu upoređeni sa merenjima na vozilu ni sa drugim programom.
- Upravljivost u krivini je proverena na jednom zadatku iz Gillespieja, sa podacima iz javno objavljenog rešenja (`tests/test_formula_textbook.py`). Za Milliken nije nađen proverljiv rešen primer, pa navedena literatura upućuje samo na temu.
