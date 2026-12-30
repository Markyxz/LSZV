import datetime
import html
import math
import re
import shutil
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

PAGE_URL = "https://adventista.hu/szolgalat-es-kuldetes/safarsagi-osztaly/"
DOWNLOAD_DIR = Path(__file__).resolve().parent / "Szombati_videok"

TRIM_END_SECONDS = 5.0
TRIM_REENCODE = False   # False = gyors, veszteségmentes (-c copy); True = pontos újrakódolás
KEEP_ORIGINAL = False   # True = megtartja a vágatlan eredeti videót is

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

MONTHS = {
    "január": 1, "januar": 1, "january": 1, "jan": 1,
    "február": 2, "februar": 2, "february": 2, "febr": 2, "feb": 2,
    "március": 3, "marcius": 3, "march": 3, "márc": 3, "marc": 3, "már": 3, "mar": 3,
    "április": 4, "aprilis": 4, "april": 4, "ápr": 4, "apr": 4,
    "május": 5, "majus": 5, "may": 5, "máj": 5, "maj": 5,
    "június": 6, "junius": 6, "june": 6, "jún": 6, "jun": 6,
    "július": 7, "julius": 7, "july": 7, "júl": 7, "jul": 7,
    "augusztus": 8, "august": 8, "aug": 8,
    "szeptember": 9, "september": 9, "szept": 9, "sept": 9, "szep": 9, "sep": 9,
    "október": 10, "oktober": 10, "october": 10, "okt": 10, "oct": 10,
    "november": 11, "nov": 11,
    "december": 12, "dec": 12,
}
MONTH_PATTERN = "|".join(sorted(MONTHS.keys(), key=len, reverse=True))


def get_target_saturday(today: datetime.date | None = None) -> datetime.date:
    if today is None:
        today = datetime.date.today()
    # hétfő=0 ... szombat=5, vasárnap=6
    return today + datetime.timedelta(days=(5 - today.weekday()) % 7)


def normalize_url(url: str) -> str:
    parts = urllib.parse.urlsplit(url)
    path = urllib.parse.quote(urllib.parse.unquote(parts.path), safe="/:@!$'()*+,;=-._~")
    return urllib.parse.urlunsplit((parts.scheme, parts.netloc, path, parts.query, parts.fragment))


def fetch_html(url: str) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=30) as resp:
        charset = resp.headers.get_content_charset() or "utf-8"
        return resp.read().decode(charset, errors="replace")


def strip_tags(raw_html: str) -> str:
    text = re.sub(r"<[^>]+>", " ", raw_html)
    return re.sub(r"\s+", " ", html.unescape(text)).strip()


def extract_section_year(tag_html: str, max_year: int) -> int | None:
    dm = re.search(r'data-year\s*=\s*["\']?(20\d{2})["\']?', tag_html, re.IGNORECASE)
    if dm:
        y = int(dm.group(1))
        if 2010 <= y <= max_year:
            return y

    text = strip_tags(tag_html)
    if not text or len(text) > 60:
        return None
    # Teljes dátumot tartalmazó sorok/gombok ne írják felül az évszekciót
    if re.search(rf"(?<![a-zöüóőúéáűí])(?:{MONTH_PATTERN})(?![a-zöüóőúéáűí])", text.lower()):
        return None
    if re.search(r"\b20\d{2}\s*[.\-/]\s*\d{1,2}\s*[.\-/]\s*\d{1,2}\b", text):
        return None

    m = re.search(r"\b(20\d{2})\b", text)
    if m:
        y = int(m.group(1))
        if 2010 <= y <= max_year:
            return y
    return None


def guess_year_from_code(text: str, max_year: int, strict_yyww: bool = True) -> int | None:
    if strict_yyww:
        # 1. Teljes dátum a fájlnévben/szövegben (pl. 2026-12-26)
        m = re.search(
            r"\b(20\d{2})[.\-_/](0?[1-9]|1[0-2])[.\-_/](0?[1-9]|[12]\d|3[01])\b",
            text,
        )
        if m:
            y = int(m.group(1))
            if 2010 <= y <= max_year:
                return y

        # 2. Egyértelmű YYWW kód (pl. 2652 -> 2026, 2052 -> 2020, 3001 -> 2030)
        for m in re.finditer(
            r"(?:^|[_\-\s\(/#])(1[5-9]|[2-9]\d)(0[1-9]|[1-4]\d|5[0-3])(?:[_\-\s\.:,\)]|$)",
            text,
        ):
            raw_num = int(m.group(1) + m.group(2))
            yy_year = 2000 + int(m.group(1))
            if (raw_num > max_year or raw_num < 2010) and 2015 <= yy_year <= max_year:
                return yy_year
        return None

    # Végső tartalék: csak érvényes évszámot fogadunk el
    m = re.search(r"\b(20\d{2})\b", text)
    if m:
        y = int(m.group(1))
        if 2010 <= y <= max_year:
            return y
    return None


def parse_date(
    text: str,
    default_year: int | None = None,
    max_year: int | None = None,
) -> datetime.date | None:
    if max_year is None:
        max_year = datetime.date.today().year + 1

    def valid_date(y: int, mo: int, d: int) -> datetime.date | None:
        if not (2010 <= y <= max_year):
            return None
        try:
            return datetime.date(y, mo, d)
        except ValueError:
            return None

    lower = text.lower()

    # YYYY-MM-DD / YYYY. MM. DD. / YYYY/MM/DD
    m = re.search(r"\b(20\d{2})\s*[.\-/]\s*(\d{1,2})\s*[.\-/]\s*(\d{1,2})\.?(?!\d)", text)
    if m:
        res = valid_date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        if res:
            return res

    # YYYY. hónap DD.
    m = re.search(rf"\b(20\d{{2}})\.?\s+({MONTH_PATTERN})\.?\s+(\d{{1,2}})\.?(?!\d)", lower)
    if m:
        res = valid_date(int(m.group(1)), MONTHS[m.group(2)], int(m.group(3)))
        if res:
            return res

    # Month DD, YYYY
    m = re.search(rf"\b({MONTH_PATTERN})\.?\s+(\d{{1,2}}),?\s+(20\d{{2}})\b", lower)
    if m:
        res = valid_date(int(m.group(3)), MONTHS[m.group(1)], int(m.group(2)))
        if res:
            return res

    # DD Month YYYY
    m = re.search(rf"\b(\d{{1,2}})\.?\s+({MONTH_PATTERN})\.?\s+(20\d{{2}})\b", lower)
    if m:
        res = valid_date(int(m.group(3)), MONTHS[m.group(2)], int(m.group(1)))
        if res:
            return res

    # DD.MM.YYYY
    m = re.search(r"\b(\d{1,2})\s*[.\-/]\s*(\d{1,2})\s*[.\-/]\s*(20\d{2})\b", text)
    if m:
        res = valid_date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
        if res:
            return res

    # Év nélküli dátum (pl. "dec. 26."), érvényes évszámmal
    if default_year and 2010 <= default_year <= max_year:
        m = re.search(rf"\b({MONTH_PATTERN})\.?\s+(\d{{1,2}})\.?(?!\d)", lower)
        if m:
            res = valid_date(default_year, MONTHS[m.group(1)], int(m.group(2)))
            if res:
                return res

        # Numerikus MM. DD. (pl. "12. 26.")
        m = re.search(
            r"(?<!\d)(0?[1-9]|1[0-2])\.\s*(0?[1-9]|[12]\d|3[01])\.(?!\d|\s*(?:MB|KB|GB)\b)",
            text,
            re.IGNORECASE,
        )
        if m:
            res = valid_date(default_year, int(m.group(1)), int(m.group(2)))
            if res:
                return res

    return None


def parse_videos(page_html: str) -> list[dict]:
    max_year = datetime.date.today().year + 1
    videos = []
    seen_urls = set()
    current_year = None

    token_re = re.compile(
        r"(?P<tr_block><tr\b[^>]*>.*?</tr>)"
        r"|(?P<year_tag><(?P<tag>h[1-6]|summary|button|caption)\b[^>]*>.*?</(?P=tag)>)"
        r"|(?P<data_year>data-year\s*=\s*[\"']?(?P<dy>20\d{2})[\"']?)",
        re.IGNORECASE | re.DOTALL,
    )

    sda_match = re.search(
        r'<div\b[^>]*class\s*=\s*["\'](?:[^"\']*\s)?sda-sv(?:\s[^"\']*)?["\'][^>]*>',
        page_html,
        re.IGNORECASE,
    )
    search_html = page_html[sda_match.start():] if sda_match else page_html

    for match in token_re.finditer(search_html):
        if match.group("data_year"):
            y = int(match.group("dy"))
            if 2010 <= y <= max_year:
                current_year = y
            continue

        if match.group("year_tag"):
            maybe_year = extract_section_year(match.group("year_tag"), max_year)
            if maybe_year:
                current_year = maybe_year
            continue

        row_html = match.group("tr_block")
        hrefs = [
            urllib.parse.urljoin(PAGE_URL, html.unescape((h1 or h2).strip()))
            for h1, h2 in re.findall(
                r'href\s*=\s*(?:"([^"]+)"|\'([^\']+)\')',
                row_html,
                re.IGNORECASE,
            )
        ]

        direct_mp4 = [
            u for u in hrefs
            if urllib.parse.urlsplit(u).path.lower().endswith(".mp4")
        ]
        download_links = [u for u in hrefs if "sda_sv_download=" in u.lower()]

        if not direct_mp4 and not download_links:
            maybe_year = extract_section_year(row_html, max_year)
            if maybe_year:
                current_year = maybe_year
            continue

        url = normalize_url(direct_mp4[0] if direct_mp4 else download_links[0])
        if url in seen_urls:
            continue
        seen_urls.add(url)

        row_text = strip_tags(row_html)
        fn_candidate = urllib.parse.unquote(Path(urllib.parse.urlsplit(url).path).name)

        default_year = (
            current_year
            or guess_year_from_code(fn_candidate, max_year, strict_yyww=True)
            or guess_year_from_code(row_text, max_year, strict_yyww=True)
            or guess_year_from_code(fn_candidate, max_year, strict_yyww=False)
            or guess_year_from_code(row_text, max_year, strict_yyww=False)
        )
        video_date = None
        when_match = re.search(
            r'<span\b[^>]*class\s*=\s*["\'](?:[^"\']*\s)?sda-sv-when(?:\s[^"\']*)?["\'][^>]*>(.*?)</span>',
            row_html,
            re.IGNORECASE | re.DOTALL,
        )
        if when_match:
            video_date = parse_date(
                strip_tags(when_match.group(1)),
                default_year=default_year,
                max_year=max_year,
            )
        if video_date is None:
            video_date = parse_date(row_text, default_year=default_year, max_year=max_year)

        videos.append({
            "date": video_date,
            "title": row_text[:120],
            "url": url,
        })

    return videos


def choose_filename(video: dict, headers) -> str:
    cd = headers.get("Content-Disposition", "")
    m = re.search(r"filename\*=UTF-8''([^;]+)", cd, re.IGNORECASE)
    if m:
        name = urllib.parse.unquote(m.group(1).strip().strip('"'))
    else:
        m = re.search(r'filename\s*=\s*"([^"]*)"', cd, re.IGNORECASE)
        if m:
            name = m.group(1).strip()
        else:
            m = re.search(r"filename\s*=\s*([^;\s]+)", cd, re.IGNORECASE)
            if m:
                name = m.group(1).strip().strip("'\"")
            else:
                candidate = urllib.parse.unquote(Path(urllib.parse.urlsplit(video["url"]).path).name)
                if candidate.lower().endswith(".mp4"):
                    name = candidate
                else:
                    date_str = video["date"].isoformat() if video["date"] else "szombati"
                    name = f"{date_str}_safarsagi_video.mp4"

    name = Path(name.replace("\\", "/")).name
    name = re.sub(r'[\x00-\x1f<>:"/\\|?*]+', "_", name).strip().rstrip(" .")
    if not name or name.lower() == ".mp4":
        date_str = video["date"].isoformat() if video["date"] else "szombati"
        name = f"{date_str}_safarsagi_video.mp4"
    elif not name.lower().endswith(".mp4"):
        name += ".mp4"
    return name


def find_tool(name: str) -> str | None:
    script_dir = Path(__file__).resolve().parent
    for candidate in (script_dir / f"{name}.exe", script_dir / name):
        if candidate.is_file():
            return str(candidate)
    return shutil.which(name)


def get_video_duration(ffprobe_cmd: str, path: Path) -> float:
    proc = subprocess.run(
        [
            ffprobe_cmd,
            "-v", "error",
            "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1",
            str(path),
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if proc.returncode != 0:
        raise RuntimeError(f"ffprobe hiba: {proc.stderr.strip()}")
    raw = proc.stdout.strip()
    try:
        duration = float(raw)
    except ValueError as e:
        raise RuntimeError(f"Nem sikerült kiolvasni a videó hosszát ({raw!r}).") from e
    if not math.isfinite(duration) or duration <= 0:
        raise RuntimeError(f"Érvénytelen videóhossz ({raw!r}).")
    return duration


def trim_video_end(
    source_path: Path,
    output_path: Path,
    trim_seconds: float,
    reencode: bool = False,
) -> Path:
    ffmpeg_cmd = find_tool("ffmpeg")
    ffprobe_cmd = find_tool("ffprobe")
    if not ffmpeg_cmd or not ffprobe_cmd:
        raise RuntimeError(
            "Nem található az ffmpeg vagy ffprobe. Telepítsd (pl. winget install Gyan.FFmpeg), "
            "vagy másold az ffmpeg.exe és ffprobe.exe fájlokat a szkript mellé."
        )

    if not math.isfinite(trim_seconds) or trim_seconds <= 0:
        raise RuntimeError(f"Érvénytelen levágandó hossz: {trim_seconds!r}")
    duration = get_video_duration(ffprobe_cmd, source_path)
    target_duration = duration - trim_seconds
    if not math.isfinite(target_duration) or target_duration <= 0:
        raise RuntimeError(
            f"A videó rövidebb ({duration:.1f} mp), mint a levágandó {trim_seconds:.1f} mp."
        )

    temp_output = output_path.with_name(f"{output_path.stem}.tmp.mp4")
    cmd = [
        ffmpeg_cmd,
        "-y",
        "-hide_banner",
        "-loglevel", "error",
        "-i", str(source_path),
        "-t", f"{target_duration:.3f}",
        "-map", "0:v:0",
        "-map", "0:a?",
    ]
    if reencode:
        cmd += [
            "-c:v", "libx264", "-preset", "fast", "-crf", "18",
            "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "192k",
        ]
    else:
        cmd += ["-c", "copy"]
    cmd += ["-movflags", "+faststart", "-f", "mp4", str(temp_output)]

    mode_label = "újrakódolással" if reencode else "veszteségmentesen"
    print(
        f"Outro levágása ({trim_seconds:.1f} mp, {mode_label}): "
        f"{duration:.1f} mp -> {target_duration:.1f} mp"
    )

    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        if proc.returncode != 0:
            raise RuntimeError(f"FFmpeg hiba: {proc.stderr.strip()}")
        if not temp_output.exists() or temp_output.stat().st_size == 0:
            raise RuntimeError("Az FFmpeg üres kimeneti fájlt hozott létre.")

        temp_output.replace(output_path)
    except BaseException:
        temp_output.unlink(missing_ok=True)
        raise

    print(f"Vágott videó kész: {output_path}")
    return output_path


def download_video(video: dict, trim_seconds: float = TRIM_END_SECONDS) -> Path:
    DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)

    # Ha közvetlen .mp4 URL-nél már megvan a vágott fájl, felesleges HTTP GET-et indítani
    if trim_seconds > 0 and urllib.parse.urlsplit(video["url"]).path.lower().endswith(".mp4"):
        hint_target = DOWNLOAD_DIR / choose_filename(video, {})
        hint_trimmed = hint_target.with_name(f"{hint_target.stem}_vagott{hint_target.suffix}")
        if hint_trimmed.exists() and hint_trimmed.stat().st_size > 0:
            print(f"Már le van töltve és vágva: {hint_trimmed}")
            return hint_trimmed

    req = urllib.request.Request(video["url"], headers={"User-Agent": USER_AGENT})

    with urllib.request.urlopen(req, timeout=60) as resp:
        content_type = resp.headers.get("Content-Type", "").split(";", 1)[0].strip().lower()
        if content_type and not (
            content_type.startswith("video/") or content_type == "application/octet-stream"
        ):
            raise RuntimeError(
                f"A szerver videó helyett váratlan típust küldött: {content_type}"
            )

        total = int(resp.headers.get("Content-Length") or 0)
        filename = choose_filename(video, resp.headers)
        target_path = DOWNLOAD_DIR / filename
        trimmed_path = (
            target_path.with_name(f"{target_path.stem}_vagott{target_path.suffix}")
            if trim_seconds > 0
            else None
        )

        if trimmed_path and trimmed_path.exists() and trimmed_path.stat().st_size > 0:
            print(f"Már le van töltve és vágva: {trimmed_path}")
            return trimmed_path

        already_downloaded = (
            target_path.exists()
            and target_path.stat().st_size > 0
            and (total == 0 or target_path.stat().st_size == total)
        )

        if already_downloaded:
            print(f"Már le van töltve: {target_path}")
        else:
            part_path = target_path.with_suffix(target_path.suffix + ".part")
            downloaded = 0
            print(f"Letöltés indul: {filename}")

            try:
                with open(part_path, "wb") as f:
                    while True:
                        chunk = resp.read(256 * 1024)
                        if not chunk:
                            break
                        f.write(chunk)
                        downloaded += len(chunk)
                        mb_done = downloaded / (1024 * 1024)
                        if total > 0:
                            mb_total = total / (1024 * 1024)
                            pct = downloaded * 100 / total
                            print(
                                f"\r  {mb_done:.1f} / {mb_total:.1f} MB ({pct:.0f}%)",
                                end="",
                                flush=True,
                            )
                        else:
                            print(f"\r  {mb_done:.1f} MB letöltve", end="", flush=True)
                print()

                if downloaded == 0:
                    raise RuntimeError("Üres fájl érkezett a szervertől.")
                if total > 0 and downloaded != total:
                    raise RuntimeError(f"Hiányos letöltés: {downloaded} / {total} bájt.")

                part_path.replace(target_path)
            except Exception:
                if part_path.exists():
                    part_path.unlink(missing_ok=True)
                raise

            print(f"Kész: {target_path}")

    if trimmed_path:
        try:
            trim_video_end(
                target_path,
                trimmed_path,
                trim_seconds=trim_seconds,
                reencode=TRIM_REENCODE,
            )
        except Exception:
            print(f"Az eredeti (vágatlan) fájl megmaradt itt: {target_path}")
            raise
        if not KEEP_ORIGINAL:
            try:
                target_path.unlink(missing_ok=True)
            except OSError as e:
                print(
                    f"Figyelem: az eredeti fájl nem törölhető ({e}), "
                    f"a vágott videó viszont elkészült: {trimmed_path}"
                )
        return trimmed_path

    return target_path


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")

    list_only = "--list" in sys.argv
    allow_latest = "--latest" in sys.argv
    trim_seconds = 0.0 if "--no-trim" in sys.argv else TRIM_END_SECONDS
    target = get_target_saturday()

    print(f"Célzott szombat: {target.isoformat()}")
    print("Oldal lekérése...")

    try:
        page_html = fetch_html(PAGE_URL)
    except (urllib.error.URLError, TimeoutError) as e:
        print(f"Hiba az oldal elérésekor: {e}")
        return 1

    videos = parse_videos(page_html)
    if not videos:
        print("Nem található videólink az oldalon (lehet, hogy megváltozott a HTML-szerkezet).")
        return 1

    dated = sorted(
        [v for v in videos if v["date"] is not None],
        key=lambda v: v["date"],
        reverse=True,
    )

    if list_only:
        print(f"\nTalált videók száma: {len(videos)} (dátummal: {len(dated)})")
        for v in (dated[:10] if dated else videos[:10]):
            d = v["date"].isoformat() if v["date"] else "ismeretlen"
            fn = Path(urllib.parse.urlsplit(v["url"]).path).name
            print(f"  {d} | {fn}")
        return 0

    exact = [v for v in dated if v["date"] == target]
    if exact:
        selected = exact[0]
        print(f"Megvan a szombati videó: {selected['date'].isoformat()}")
    else:
        print(f"Nincs pontos találat erre a dátumra: {target.isoformat()}")
        if not dated:
            print("Egyik sorból sem sikerült dátumot kiolvasni. Futtasd --list kapcsolóval ellenőrzéshez.")
            return 1

        latest = dated[0]
        fn = Path(urllib.parse.urlsplit(latest["url"]).path).name
        print(f"A legfrissebb elérhető videó: {latest['date'].isoformat()} | {fn}")
        print(f"  Cím/sor: {latest['title']}")

        if allow_latest:
            selected = latest
        else:
            try:
                answer = input("Letöltsem inkább ezt a legfrissebb videót? (i/n): ").strip().lower()
            except EOFError:
                print(
                    "Nem interaktív futtatás: nincs pontos találat erre a dátumra "
                    "(használd a --latest kapcsolót, ha a legfrissebbet szeretnéd)."
                )
                return 1
            if answer != "i":
                return 0
            selected = latest

    try:
        download_video(selected, trim_seconds=trim_seconds)
    except Exception as e:
        print(f"Hiba: {e}")
        return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())