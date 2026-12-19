# BékaMet – európai helyzetkép (műholdkép + DWD frontok)

Óránként lefut a GitHub-on, és a `gh-pages` ágra (GitHub Pages) kirakja:

- `meta.json` – az aktuális hurok leírása (elemzés ideje, a képek listája, felirat, forrásmegjelölés)
- `frames/…_s.webp` (840 px, kb. 85 kB) és `frames/…_l.webp` (1680 px, kb. 300 kB) – a hurok képei, retro színezéssel
- `overlay_…_s.webp` / `overlay_…_l.webp` – átlátszó front-réteg (frontok, nyilak, A/M betűk), a megtervezett TV-s stílusban
- `index.html` – teszt-nézegető (hurok, a végén megáll és rákerül a front, kattintásra nagyobb kép)

A Netlify oldal ugyanezt a két réteget teszi egymásra a böngészőben (a `viewer/index.html` mutatja a módját).

## Egyszeri beállítás (kb. 10 perc)

1. **Fiók:** github.com → Sign up (ingyenes).
2. **Új repó:** jobb felül `+` → *New repository*. Név pl. `bekamet-sat`, **Public**, a többit hagyd. *Create repository*.
3. **Fájlok feltöltése:** a repó oldalán *uploading an existing file* → húzd be a zip **kicsomagolt tartalmát** (a `scripts`, `assets`, `viewer` mappákat és a `requirements.txt`, `README.md` fájlokat), *Commit changes*.
4. **Az ütemezett feladat (a rejtett `.github` mappa):** *Add file → Create new file*, a névhez pontosan ezt írd: `.github/workflows/update.yml`, majd másold bele a zipben lévő `.github/workflows/update.yml` tartalmát. *Commit changes*. (Ha a mappa húzással is feljön, ez a lépés kihagyható.)
5. **Jogosultság:** *Settings → Actions → General → Workflow permissions → Read and write permissions → Save*.
6. **Első futtatás:** *Actions* fül → *Helyzetkép frissítése* → *Run workflow*. Kb. 1–2 perc. A naplóban ezt kell látni: `Elemzés érvényessége: …`, `Új kép: …`, `Front-réteg kész: {…}`.
7. **Pages bekapcsolása:** *Settings → Pages → Build and deployment → Source: Deploy from a branch → Branch: `gh-pages` / `(root)` → Save*. Pár perc múlva a címe: `https://<felhasználó>.github.io/<repó>/` (ott a teszt-nézegető, a `…/meta.json` pedig az adat).

Ha az első futtatás hibával áll meg, másold ide a napló utolsó 20–30 sorát.

## Mit csinál a script (`scripts/build.py`)

- Letölti a DWD színes elemzést (`…LATEST_WV12.png`). A Last-Modified időt 00/06/12/18-ra kerekíti lefelé: ez az érvényességi idő.
- Az ODP `InfraCloud` mappából kiválasztja az elemzés előtti 6 órát (óránként egy kép; ±30 percen belüli legközelebbi), a már meglévőket nem tölti le újra.
- A DWD képből kiszedi a hideg-, meleg- és okklúziós frontot, a T/H betűket (→ A/M), és a jóváhagyott stílusban rajzolja:
  kék nyíl a hidegfront mögött, piros nyíl a hidegfront előtt, piros nyíl az önálló okklúzió alsó harmadánál.
- Az illesztés a `scripts/calib.json`-ban van (a DWD-kép és az ODP-kép közötti affin transzformáció).
- Beállítások a `build.py` elején: `HOURS_BACK`, `STEP_H` (a hurok hossza és lépése), `SMALL_W`.

## Kipróbálás helyben (hálózat nélkül)

```
pip install -r requirements.txt
python scripts/build.py --site teszt --local-sat muhold.png --local-dwd dwd_szines.png --valid 2026-12-18T12:00:00Z
```

## Forrásmegjelölés

`Műholdkép: EUMETSAT / HungaroMet · Fronthelyzet: Datenbasis: Deutscher Wetterdienst, eigene Bearbeitung`
(a DWD a GeoNutzV szerint módosított adatnál „Datenbasis: Deutscher Wetterdienst, eigene Bearbeitung"-t kér). Ez a `meta.json` `attribution` mezőjében van, a nézegető a kép alatt írja ki.
