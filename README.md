# LSZV

Automata Python szkript, amely lekéri a [Hetednapi Adventista Egyház Sáfársági Osztályának](https://adventista.hu/szolgalat-es-kuldetes/safarsagi-osztaly/) oldaláról az aktuális (legközelebbi) szombathoz tartozó videót, majd opcionálisan FFmpeg segítségével levágja a végéről az outrót (alapértelmezetten az utolsó 5 másodpercet).

Külső Python-csomagot (`pip install`) nem igényel, kizárólag a Python standard könyvtárára támaszkodik.

## Funkciók

- **Dátum alapú keresés:** Kiszámolja a legközelebbi szombat dátumát (szombaton az adott napit), és az oldal `<div class="sda-sv">` táblázataiból megkeresi a hozzá tartozó videót (elsőként a `<span class="sda-sv-when">` mezőből, szükség esetén a szekcióév és az `ÉÉHH` fájlnévkód alapján).
- **Megbízható letöltés:** A közvetlen `.mp4` hivatkozásokat részesíti előnyben (tartalékként a `?sda_sv_download=` linket használja), ellenőrzi a `Content-Type` fejlécet és a letöltött bájtméretet, valamint `.part` ideiglenes fájlon keresztül atomikusan ment.
- **Dupla letöltés elkerülése:** A már letöltött és megvágott videókat nem tölti le újra.
- **Outro levágása (FFmpeg):** Letöltés után lekéri a videó hosszát `ffprobe`-bal, majd `ffmpeg`-gel eltávolítja az utolsó `TRIM_END_SECONDS` másodpercet (`_vagott.mp4` végződéssel). Hiba esetén az eredeti, vágatlan fájl megmarad.
- **Évváltás és nem interaktív mód kezelése:** Ha a célzott szombati videó még nem érhető el az oldalon, interaktív futtatáskor rákérdez a legfrissebb videó letöltésére (`i/n`), zárt bemenetnél (`EOFError`) pedig érthető üzenettel, `1`-es kilépési kóddal áll le.

## Követelmények

- **Python 3.10+** (külső Python-csomag nem szükséges)
- **FFmpeg és FFprobe** *(csak az outro levágásához kell; `--no-trim` használatakor nem szükséges)*:
  - Telepítés Windowsra:
    ```powershell
    winget install Gyan.FFmpeg
    ```
    *(Telepítés után érdemes új terminálablakot nyitni, hogy bekerüljön a `PATH`-ba.)*
  - Hordozható megoldás: másold az `ffmpeg.exe` és `ffprobe.exe` fájlokat közvetlenül a `letolt_szombati_video.py` mellé.

## Használat

```powershell
# Aktuális szombati videó letöltése és az utolsó 5 mp levágása
py letolt_szombati_video.py

# Csak a 10 legfrissebb talált videó listázása (letöltés nélkül)
py letolt_szombati_video.py --list

# Ha nincs pontos találat az adott szombatra, kérdés nélkül a legfrissebbet tölti le
py letolt_szombati_video.py --latest

# Letöltés az outro levágása nélkül (FFmpeg nem szükséges)
py letolt_szombati_video.py --no-trim
```

A kapcsolók kombinálhatók is (pl. `py letolt_szombati_video.py --latest --no-trim`).

A letöltött fájlok a szkript melletti **`Szombati_videok`** mappába kerülnek.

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
| `TRIM_REENCODE` | `False` | `False`: gyors, veszteségmentes másolás (`-c copy`, GOP-tól függően enyhe pontatlansággal). `True`: ezredmásodperc-pontos vágás újrakódolással (`libx264` + `aac`). |
| `KEEP_ORIGINAL` | `False` | `True` esetén sikeres vágás után is megtartja a vágatlan eredeti `.mp4` fájlt. |

## Automatizálás (Windows Feladatütemező)

A szkript heti automatikus futtatáshoz (pl. péntek este) beállítható a Feladatütemezőben:

- **Program:** `py` (vagy a `python.exe` teljes elérési útja)
- **Argumentumok:** `"C:\teljes\utvonal\letolt_szombati_video.py"` *(vagy a végén `--latest`, ha csúszás esetén a legfrissebb videó kell)*
- **Indítás helye:** `C:\teljes\utvonal`

## Megjegyzések

- A szkript működése az `adventista.hu` Sáfársági Osztály aloldalának aktuális HTML-szerkezetére épül. Ha a későbbiekben megváltozik az oldal felépítése, a `--list` kapcsolóval gyorsan ellenőrizhető, hogy helyesen olvassa-e be a videókat.
- A program kizárólag a forrásoldalon nyilvánosan elérhető letöltési linkeket használja.
