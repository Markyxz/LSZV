# LSZV

Automata Python szkript, amely lekéri a [Hetednapi Adventista Egyház Sáfársági Osztályának](https://adventista.hu/szolgalat-es-kuldetes/safarsagi-osztaly/) oldaláról az aktuális (legközelebbi) szombathoz tartozó videót, FFmpeg segítségével levágja a végéről az outrót (alapértelmezetten az utolsó 5 másodpercet), majd a [God First Videos - GC Stewardship Ministries](https://www.youtube.com/@godfirstvideos-gcstewards/videos) YouTube-csatornáról megkeresi, letölti és olvasható, legfeljebb 2 soros formátumra tisztítja az angol feliratot (`.srt`).

Külső Python-csomagot (`pip install`) nem igényel, kizárólag a Python standard könyvtárára támaszkodik.

## Funkciók

- **Dátum alapú videókeresés:** Kiszámolja a legközelebbi szombat dátumát (szombaton az adott napit), és az oldal `<div class="sda-sv">` blokkjából kikeresi a megfelelő videót (elsőként a `<span class="sda-sv-when">` mezőből, szükség esetén a szekcióév és az `ÉÉHH` fájlnévkód alapján).
- **Megbízható letöltés és duplikátumszűrés:** A közvetlen `.mp4` linkeket részesíti előnyben (tartalékként a `?sda_sv_download=` hivatkozást használja), ellenőrzi a `Content-Type` fejlécet és a bájtméretet, valamint `.part` fájlon keresztül atomikusan ment. Közvetlen `.mp4` URL-nél már a HTTP-kérés előtt ellenőrzi, hogy létezik-e a `_vagott.mp4` fájl, így a kész videót nem tölti le újra.
- **Outro levágása (FFmpeg):** Letöltés után `ffprobe`-bal lekéri a videó hosszát (érvényesség-ellenőrzéssel), majd `ffmpeg`-gel eltávolítja az utolsó `TRIM_END_SECONDS` másodpercet (`_vagott.mp4` végződéssel). Hiba esetén az eredeti, vágatlan fájl megmarad; újrakódolásnál `yuv420p` pixelformátumot használ a széles körű lejátszói kompatibilitás érdekében.
- **Automatikus angol YouTube-felirat (`yt-dlp`):** A `God First Videos` csatorna legfrissebb videólistájából a hétkód és a cím (többek között kétnyelvű `[...]` / `-` fájlnevek és `&` / `and` eltérések) alapján megkeresi a megfelelő videót. Elsőként kézi angol feliratot keres (`en`, `en-orig`, `en-US`, `en-GB`), ennek hiányában automatikusan generáltat tölt le.
- **Felirattisztítás (max. 2 sor):**
  - Eltávolítja a `[Music]` és hasonló szögletes zárójeles részeket, a HTML/VTT/ASS jelölőket (`<...>`, `{\...}`), és feloldja a HTML-entitásokat.
  - Kiszűri a YouTube automatikus felirataira jellemző gördülő (rolling) ismétléseket, a rövid (≤ 120 ms) villanó blokkokat, és összevonja az egysoros, szavanként bővülő sorokat.
  - Legfeljebb `2` sorra és soronként `42` karakterre tördel, megszünteti az időbeli átfedéseket, és újraszámozza a blokkokat.
  - Üres tisztítási eredmény esetén nem írja felül a meglévő `.srt` fájlt.
- **Biztonságos hibakezelés és ütemezhető futás:** A `.tmp.mp4` és `.tmp.srt` ideiglenes fájlok megszakításkor (`Ctrl+C`) is törlődnek, zárolt eredeti fájl esetén Windows alatt csak figyelmeztetést ad. Nem interaktív futtatáskor (`EOFError`) stack trace helyett érthető üzenettel lép ki, és a `--yt-url` vagy `--latest` kapcsolókkal teljesen automatizálható.

## Követelmények

- **Python 3.10+** (külső Python-csomag nem szükséges)
- **FFmpeg és FFprobe** *(az outro levágásához és VTT → SRT feliratkonvertáláshoz szükséges)*:
  ```powershell
  winget install Gyan.FFmpeg
  ```
- **yt-dlp** *(az angol YouTube-felirat letöltéséhez szükséges; `--no-sub` használatakor nem kell)*:
  ```powershell
  winget install yt-dlp.yt-dlp
  ```

*(Telepítés után nyiss új terminálablakot, hogy a parancsok bekerüljenek a `PATH`-ba.)*

**Hordozható megoldás:** ha nem szeretnéd globálisan telepíteni őket, másold az `ffmpeg.exe`, `ffprobe.exe` és `yt-dlp.exe` fájlokat közvetlenül a `letolt_szombati_video.py` mellé – a szkript ott is megkeresi őket, és a `--ffmpeg-location` kapcsolót is automatikusan átadja a `yt-dlp`-nek.

## Használat

```powershell
# Aktuális szombati videó letöltése, outro levágása és angol felirat letöltése
py letolt_szombati_video.py

# Csak a 10 legfrissebb talált videó listázása (letöltés nélkül)
py letolt_szombati_video.py --list

# Ha nincs pontos találat az adott szombatra, kérdés nélkül a legfrissebbet tölti le
py letolt_szombati_video.py --latest

# Letöltés az outro levágása nélkül
py letolt_szombati_video.py --no-trim

# Letöltés és vágás YouTube-felirat nélkül
py letolt_szombati_video.py --no-sub

# Konkrét YouTube-link megadása automatikus keresés helyett
py letolt_szombati_video.py --yt-url "[https://www.youtube.com/watch?v=](https://www.youtube.com/watch?v=)..."

# Egy már meglévő SRT feliratfájl megtisztítása (max. 2 sorosra, átfedések nélkül)
py letolt_szombati_video.py --clean-srt "Szombati_videok\fajlnev - angol_felirat.srt"
```

A kapcsolók kombinálhatók is (pl. `py letolt_szombati_video.py --latest --no-trim --no-sub`).

A letöltött videók és feliratok a szkript melletti **`Szombati_videok`** mappába kerülnek. Ha nincs elég biztos YouTube-egyezés, interaktív futtatáskor rákérdez a linkre (`Enter` = kihagyás); ha a feliratletöltés hibára fut, a videó ettől függetlenül megmarad, és a szkript `1`-es kilépési kóddal jelez.

### Egykattintásos indító (Windows, opcionális)

Egy `Szombati_video_letoltes.bat` fájlban a szkript mellé téve dupla kattintással is indítható:

```bat
@echo off
py "%~dp0letolt_szombati_video.py"
pause
```

## Beállítások

A `letolt_szombati_video.py` elején található konstansokkal testreszabható a működés:

| Konstans | Alapérték | Leírás |
| :--- | :--- | :--- |
| `PAGE_URL` | `https://adventista.hu/.../safarsagi-osztaly/` | A forrásoldal URL-je. |
| `DOWNLOAD_DIR` | `<szkript mappája>/Szombati_videok` | A letöltési mappa útvonala. |
| `TRIM_END_SECONDS` | `5.0` | A videó végéről levágandó idő másodpercben (`0.0` = nincs vágás). |
| `TRIM_REENCODE` | `False` | `False`: gyors, veszteségmentes másolás (`-c copy`). `True`: pontos újrakódolás (`libx264`, `yuv420p`, `aac`). |
| `KEEP_ORIGINAL` | `False` | `True` esetén sikeres vágás után is megtartja a vágatlan eredeti `.mp4` fájlt. |
| `DOWNLOAD_SUBTITLE` | `True` | `False` esetén alapból kikapcsolja a YouTube-felirat letöltését. |
| `YT_CHANNEL_URL` | `https://www.youtube.com/@godfirstvideos-gcstewards/videos` | A keresett YouTube-csatorna címe. |
| `YT_PLAYLIST_LIMIT` | `120` | Hány legfrissebb videót kérjen le a csatornáról párosításhoz. |
| `YT_MIN_MATCH_SCORE` | `0.58` | A minimális címegyezési pontszám az automatikus párosításhoz. |
| `SUBTITLE_SUFFIX` | `" - angol_felirat.srt"` | A feliratfájl végződése (VLC/MPV automatikus betöltéséhez állítsd `".srt"`-re). |
| `SUBTITLE_MAX_LINES` | `2` | Egy feliratblokk maximális sorszáma. |
| `SUBTITLE_MAX_CHARS` | `42` | Maximális karakterszám soronként (nagy betűméretnél érdemes `34`–`38` közé venni). |

## Automatizálás (Windows Feladatütemező)

Heti automatikus futtatáshoz (pl. péntek este) beállítható a Feladatütemezőben:

- **Program:** `py` (vagy a `python.exe` teljes elérési útja)
- **Argumentumok:** `"C:\teljes\utvonal\letolt_szombati_video.py"` *(opcionálisan `--latest`, ha csúszás esetén a legfrissebb videó kell)*
- **Indítás helye:** `C:\teljes\utvonal`

Nem interaktív futásnál, ha nincs elég biztos YouTube-egyezés, a szkript kihagyja a feliratot és megtartja a letöltött videót.

## Megjegyzések

- A videókeresés az `adventista.hu` Sáfársági Osztály aloldalának aktuális HTML-szerkezetére épül; változás esetén a `--list` kapcsolóval ellenőrizhető a felismerés.
- A szkript kizárólag nyilvánosan elérhető letöltési linkeket és feliratokat használ.
