import argparse
import datetime
import difflib
import html
import json
import math
import re
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

PAGE_URL = "https://adventista.hu/szolgalat-es-kuldetes/safarsagi-osztaly/"
DOWNLOAD_DIR = Path(__file__).resolve().parent / "Szombati_videok"

TRIM_END_SECONDS = 5.0
TRIM_REENCODE = False   # False = gyors, veszteségmentes (-c copy); True = pontos újrakódolás
KEEP_ORIGINAL = False   # True = megtartja a vágatlan eredeti videót is

DOWNLOAD_SUBTITLE = True
YT_CHANNEL_URL = "https://www.youtube.com/@godfirstvideos-gcstewards/videos"
YT_PLAYLIST_LIMIT = 120
YT_MIN_MATCH_SCORE = 0.58
# VLC/MPV automatikus betöltéséhez állítsd ".srt"-re
SUBTITLE_SUFFIX = " - angol_felirat.srt"
SUBTITLE_MAX_LINES = 2
SUBTITLE_MAX_CHARS = 42  # Ha nagy betűméret mellett így is 3 sorba töri, vedd lejjebb (pl. 34-38)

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

_SRT_TIME_RE = re.compile(r"(\d{1,2}):(\d{2}):(\d{2})[,.](\d{1,3})")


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
        m = re.search(
            r"\b(20\d{2})[.\-_/](0?[1-9]|1[0-2])[.\-_/](0?[1-9]|[12]\d|3[01])\b",
            text,
        )
        if m:
            y = int(m.group(1))
            if 2010 <= y <= max_year:
                return y

        for m in re.finditer(
            r"(?:^|[_\-\s\(/#])(1[5-9]|[2-9]\d)(0[1-9]|[1-4]\d|5[0-3])(?:[_\-\s\.:,\)]|$)",
            text,
        ):
            raw_num = int(m.group(1) + m.group(2))
            yy_year = 2000 + int(m.group(1))
            if (raw_num > max_year or raw_num < 2010) and 2015 <= yy_year <= max_year:
                return yy_year
        return None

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

    m = re.search(r"\b(20\d{2})\s*[.\-/]\s*(\d{1,2})\s*[.\-/]\s*(\d{1,2})\.?(?!\d)", text)
    if m:
        res = valid_date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        if res:
            return res

    m = re.search(rf"\b(20\d{{2}})\.?\s+({MONTH_PATTERN})\.?\s+(\d{{1,2}})\.?(?!\d)", lower)
    if m:
        res = valid_date(int(m.group(1)), MONTHS[m.group(2)], int(m.group(3)))
        if res:
            return res

    m = re.search(rf"\b({MONTH_PATTERN})\.?\s+(\d{{1,2}}),?\s+(20\d{{2}})\b", lower)
    if m:
        res = valid_date(int(m.group(3)), MONTHS[m.group(1)], int(m.group(2)))
        if res:
            return res

    m = re.search(rf"\b(\d{{1,2}})\.?\s+({MONTH_PATTERN})\.?\s+(20\d{{2}})\b", lower)
    if m:
        res = valid_date(int(m.group(3)), MONTHS[m.group(2)], int(m.group(1)))
        if res:
            return res

    m = re.search(r"\b(\d{1,2})\s*[.\-/]\s*(\d{1,2})\s*[.\-/]\s*(20\d{2})\b", text)
    if m:
        res = valid_date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
        if res:
            return res

    if default_year and 2010 <= default_year <= max_year:
        m = re.search(rf"\b({MONTH_PATTERN})\.?\s+(\d{{1,2}})\.?(?!\d)", lower)
        if m:
            res = valid_date(default_year, MONTHS[m.group(1)], int(m.group(2)))
            if res:
                return res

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
        timeout=30,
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
            timeout=300,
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


def normalize_match_text(text: str) -> str:
    text = text.replace("&", " and ")
    text = re.sub(r"['’\"`´]", "", text)
    text = unicodedata.normalize("NFKD", text)
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = text.lower()
    text = re.sub(r"[^a-z0-9]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def extract_adv_week_and_title(video: dict) -> tuple[int | None, str]:
    path_name = urllib.parse.unquote(Path(urllib.parse.urlsplit(video["url"]).path).name)
    if path_name.lower().endswith(".mp4"):
        raw_stem = Path(path_name).stem
    else:
        raw_stem = video["title"]

    m = re.match(r"^(?:1[5-9]|[2-9]\d)(0[1-9]|[1-4]\d|5[0-3])[_\-\s]+(.+)$", raw_stem)
    if m:
        return int(m.group(1)), re.sub(r"\s+", " ", m.group(2).replace("_", " ")).strip()
    return None, re.sub(r"\s+", " ", raw_stem.replace("_", " ")).strip()


def split_yt_week_and_title(yt_title: str) -> tuple[int | None, str]:
    m = re.match(r"^\s*(\d{1,2})\s*(?:[.\-–—:]+|\s)\s*(.+)$", yt_title)
    if m:
        return int(m.group(1)), m.group(2).strip()
    return None, yt_title.strip()


def fetch_youtube_channel_videos(
    yt_dlp_cmd: str,
    channel_url: str = YT_CHANNEL_URL,
    limit: int = YT_PLAYLIST_LIMIT,
) -> list[dict]:
    cmd = [
        yt_dlp_cmd,
        "--flat-playlist",
        "--no-warnings",
        "--playlist-end", str(limit),
        "-J",
        channel_url,
    ]
    proc = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"yt-dlp csatornalista hiba: {proc.stderr.strip()}")

    data = json.loads(proc.stdout)
    entries = []
    for item in data.get("entries") or []:
        if not isinstance(item, dict):
            continue
        title = (item.get("title") or "").strip()
        raw_url = (item.get("url") or "").strip()
        video_id = (item.get("id") or "").strip()
        if raw_url.startswith("http"):
            url = raw_url
        elif video_id:
            url = f"https://www.youtube.com/watch?v={video_id}"
        else:
            continue
        if title:
            entries.append({"title": title, "url": url})
    return entries


def match_youtube_video(video: dict, entries: list[dict]) -> tuple[dict | None, float]:
    adv_week, adv_title = extract_adv_week_and_title(video)
    norm_target = normalize_match_text(adv_title)
    if not norm_target:
        return None, 0.0

    # Kétnyelvű fájlnevekből (pl. HU-EN, HU[EN]) külön jelöltek kinyerése
    target_candidates = [norm_target]
    for raw_part in re.findall(r"\[([^\]]+)\]", adv_title) + re.split(r"[\[\]\-]+", adv_title):
        norm_part = normalize_match_text(raw_part)
        if len(norm_part) >= 4 and norm_part not in target_candidates:
            target_candidates.append(norm_part)

    full_target_tokens = set(norm_target.split())
    best_entry = None
    best_score = 0.0

    for entry in entries:
        yt_week, yt_stripped = split_yt_week_and_title(entry["title"])
        yt_candidates = (normalize_match_text(yt_stripped), normalize_match_text(entry["title"]))

        base_score = 0.0
        for norm_adv in target_candidates:
            adv_tokens = set(norm_adv.split())
            for norm_yt in yt_candidates:
                if not norm_yt:
                    continue
                seq_ratio = difflib.SequenceMatcher(None, norm_adv, norm_yt).ratio()
                yt_tokens = set(norm_yt.split())
                jaccard = (
                    len(adv_tokens & yt_tokens) / len(adv_tokens | yt_tokens)
                    if (adv_tokens and yt_tokens)
                    else 0.0
                )
                base_score = max(base_score, seq_ratio, jaccard)

        if adv_week is not None and yt_week == adv_week and full_target_tokens:
            norm_yt_main = yt_candidates[0]
            yt_tokens_main = set(norm_yt_main.split())
            if (
                len(norm_yt_main) >= 4
                and yt_tokens_main
                and yt_tokens_main <= full_target_tokens
            ):
                containment_score = 0.55 + 0.25 * (len(yt_tokens_main) / len(full_target_tokens))
                base_score = max(base_score, containment_score)

        score = base_score
        if adv_week is not None and yt_week == adv_week and base_score >= 0.45:
            score += 0.12

        # Szigorú >, hogy holtversenynél a frissebb feltöltés nyerjen
        if score > best_score:
            best_score = score
            best_entry = entry

    return best_entry, best_score


def parse_srt_time(ts: str) -> int | None:
    m = _SRT_TIME_RE.search(ts)
    if not m:
        return None
    h, mi, s, ms_raw = m.groups()
    ms = int(ms_raw.ljust(3, "0")[:3])
    return ((int(h) * 60 + int(mi)) * 60 + int(s)) * 1000 + ms


def format_srt_time(ms: int) -> str:
    ms = max(0, int(round(ms)))
    hours, rem = divmod(ms, 3_600_000)
    minutes, rem = divmod(rem, 60_000)
    seconds, millis = divmod(rem, 1000)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d},{millis:03d}"


def _normalize_cue_line(line: str) -> str:
    return re.sub(r"\s+", " ", line).strip().lower()


def _clean_cue_lines(content_lines: list[str]) -> list[str]:
    joined = "\n".join(content_lines)
    joined = re.sub(r"\[\s*[^\]]*\s*\]", "", joined)
    joined = re.sub(r"<[^>]+>", "", joined)
    joined = re.sub(r"\{\\[^}]*\}", "", joined)
    joined = html.unescape(joined)
    joined = re.sub(r"[\u200b-\u200f\ufeff]", "", joined)
    new_lines = []
    for line in joined.split("\n"):
        line = re.sub(r"[ \t]{2,}", " ", line).strip()
        if line:
            new_lines.append(line)
    return new_lines


def _wrap_single_chunk(text: str, max_lines: int, max_chars: int) -> list[str]:
    wrapped = textwrap.wrap(
        text,
        width=max_chars,
        break_long_words=False,
        break_on_hyphens=False,
    )
    if max_lines == 2 and len(wrapped) == 2:
        words = text.split()
        best = None
        for i in range(1, len(words)):
            l1 = " ".join(words[:i])
            l2 = " ".join(words[i:])
            if len(l1) <= max_chars and len(l2) <= max_chars:
                score = abs(len(l1) - len(l2))
                if l1[-1] in ".?!,;:-":
                    score -= 6
                if best is None or score < best[0]:
                    best = (score, [l1, l2])
        if best:
            return best[1]
    return wrapped


def _split_text_into_chunks(
    lines: list[str],
    max_lines: int,
    max_chars: int,
) -> list[list[str]]:
    if len(lines) <= max_lines and all(len(line) <= max_chars for line in lines):
        return [lines]

    # Párbeszéd-sorokat (- ...) lehetőleg ne vonjunk egybe
    if len(lines) >= 2 and any(line.startswith("-") for line in lines):
        chunks: list[list[str]] = []
        for line in lines:
            chunks.extend(_split_text_into_chunks([line], max_lines, max_chars))
        return chunks

    full_text = re.sub(r"\s+", " ", " ".join(lines)).strip()
    if not full_text:
        return []

    wrapped = textwrap.wrap(
        full_text,
        width=max_chars,
        break_long_words=False,
        break_on_hyphens=False,
    )
    if len(wrapped) <= max_lines:
        return [_wrap_single_chunk(full_text, max_lines, max_chars)]

    words = full_text.split()
    num_chunks = math.ceil(len(wrapped) / max_lines)
    while num_chunks <= len(words):
        chunks = []
        start_idx = 0
        ok = True
        for c_idx in range(num_chunks):
            remaining_chunks = num_chunks - c_idx
            if remaining_chunks == 1:
                end_idx = len(words)
            else:
                target_chars = len(" ".join(words[start_idx:])) / remaining_chunks
                best_end = None
                cur_len = 0
                for j in range(start_idx, len(words) - (remaining_chunks - 1)):
                    cur_len += len(words[j]) + (1 if j > start_idx else 0)
                    score = abs(cur_len - target_chars)
                    if words[j][-1] in ".?!":
                        score -= 10
                    elif words[j][-1] in ",;:":
                        score -= 5
                    if best_end is None or score < best_end[0]:
                        best_end = (score, j + 1)
                end_idx = best_end[1] if best_end else start_idx + 1

            piece = " ".join(words[start_idx:end_idx])
            piece_wrapped = _wrap_single_chunk(piece, max_lines, max_chars)
            if len(piece_wrapped) > max_lines:
                ok = False
                break
            chunks.append(piece_wrapped)
            start_idx = end_idx
        if ok:
            return chunks
        num_chunks += 1

    return [wrapped[i:i + max_lines] for i in range(0, len(wrapped), max_lines)]


def clean_srt_text(
    raw: str,
    max_lines: int = SUBTITLE_MAX_LINES,
    max_chars: int = SUBTITLE_MAX_CHARS,
) -> str:
    text = raw.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    blocks = re.split(r"\n{2,}", text.strip())
    raw_cues: list[dict] = []

    for block in blocks:
        lines = block.split("\n")
        if len(lines) >= 2 and "-->" in lines[1] and lines[0].strip().isdigit():
            time_line = lines[1].strip()
            content_lines = lines[2:]
        elif len(lines) >= 1 and "-->" in lines[0]:
            time_line = lines[0].strip()
            content_lines = lines[1:]
        else:
            continue

        parts = time_line.split("-->", 1)
        if len(parts) != 2:
            continue
        start_ms = parse_srt_time(parts[0])
        end_ms = parse_srt_time(parts[1])
        if start_ms is None or end_ms is None or end_ms <= start_ms:
            continue

        new_lines = _clean_cue_lines(content_lines)
        if not new_lines:
            continue

        raw_cues.append({"start": start_ms, "end": end_ms, "lines": new_lines})

    if not raw_cues:
        if any("-->" in ln for ln in text.splitlines()):
            return ""
        fallback = "\n".join(_clean_cue_lines(text.split("\n")))
        return (fallback + "\n") if fallback else ""

    raw_cues.sort(key=lambda c: (c["start"], c["end"]))

    # 1. Gördülő (rolling) YouTube-ismétlések és ~10 ms-os villanó blokkok kiszűrése
    deduped: list[dict] = []
    for idx, curr in enumerate(raw_cues):
        curr_dur = curr["end"] - curr["start"]
        curr_norm = [_normalize_cue_line(line) for line in curr["lines"]]

        if not deduped:
            if curr_dur <= 120 and idx + 1 < len(raw_cues):
                nxt = raw_cues[idx + 1]
                nxt_norm = [_normalize_cue_line(line) for line in nxt["lines"]]
                if (
                    nxt["start"] - curr["end"] <= 150
                    and len(curr_norm) <= len(nxt_norm)
                    and nxt_norm[:len(curr_norm)] == curr_norm
                ):
                    continue
            deduped.append({
                "start": curr["start"],
                "end": curr["end"],
                "lines": list(curr["lines"]),
                "raw_lines": list(curr["lines"]),
            })
            continue

        prev = deduped[-1]
        gap = curr["start"] - prev["end"]
        prev_raw_norm = [_normalize_cue_line(line) for line in prev["raw_lines"]]

        if curr_dur <= 120 and gap <= 150:
            max_k = min(len(prev_raw_norm), len(curr_norm))
            if any(prev_raw_norm[-k:] == curr_norm for k in range(1, max_k + 1)):
                prev["end"] = max(prev["end"], curr["end"])
                continue
            if all(line in prev_raw_norm for line in curr_norm):
                prev["end"] = max(prev["end"], curr["end"])
                continue

        if gap <= 1500:
            overlap = 0
            max_k = min(len(prev_raw_norm), len(curr_norm))
            for k in range(max_k, 0, -1):
                if prev_raw_norm[-k:] == curr_norm[:k]:
                    overlap = k
                    break

            if overlap > 0:
                new_lines = curr["lines"][overlap:]
                if not new_lines:
                    prev["end"] = max(prev["end"], curr["end"])
                    continue
                deduped.append({
                    "start": curr["start"],
                    "end": curr["end"],
                    "lines": new_lines,
                    "raw_lines": list(curr["lines"]),
                })
                continue

        if (
            gap <= 200
            and len(prev["lines"]) == 1
            and len(curr["lines"]) == 1
            and (prev["end"] - prev["start"]) <= 1500
            and prev["lines"][0][-1] not in ".?!"
        ):
            pn = _normalize_cue_line(prev["lines"][0])
            cn = curr_norm[0]
            if cn == pn or cn.startswith(pn + " "):
                prev["lines"] = list(curr["lines"])
                prev["raw_lines"] = list(curr["lines"])
                prev["end"] = max(prev["end"], curr["end"])
                continue

        deduped.append({
            "start": curr["start"],
            "end": curr["end"],
            "lines": list(curr["lines"]),
            "raw_lines": list(curr["lines"]),
        })

    # 2. Tördelés / szétbontás szigorúan legfeljebb max_lines (2) sorra
    split_cues: list[dict] = []
    for cue in deduped:
        chunks = _split_text_into_chunks(cue["lines"], max_lines, max_chars)
        if not chunks:
            continue
        if len(chunks) == 1:
            split_cues.append({
                "start": cue["start"],
                "end": cue["end"],
                "lines": chunks[0],
            })
            continue

        weights = [max(1, len(" ".join(chunk))) for chunk in chunks]
        total_weight = sum(weights)
        duration = cue["end"] - cue["start"]
        cur_start = cue["start"]

        for c_idx, chunk_lines in enumerate(chunks):
            if c_idx == len(chunks) - 1:
                cur_end = cue["end"]
            else:
                part_ms = round(duration * weights[c_idx] / total_weight)
                cur_end = cur_start + max(1, part_ms)
                remaining = len(chunks) - 1 - c_idx
                max_allowed_end = cue["end"] - remaining
                if cur_end > max_allowed_end:
                    cur_end = max(cur_start + 1, max_allowed_end)

            if cur_end > cur_start:
                split_cues.append({
                    "start": cur_start,
                    "end": cur_end,
                    "lines": chunk_lines,
                })
            cur_start = cur_end

    # 3. Átfedések megszüntetése, hogy egyszerre biztosan csak egy 2 soros blokk jelenjen meg
    non_overlapping: list[dict] = []
    for cue in split_cues:
        if cue["end"] <= cue["start"]:
            continue
        if non_overlapping and non_overlapping[-1]["end"] > cue["start"]:
            non_overlapping[-1]["end"] = cue["start"]
            if non_overlapping[-1]["end"] <= non_overlapping[-1]["start"]:
                non_overlapping.pop()
        non_overlapping.append(cue)

    cleaned_blocks = [
        f"{idx}\n{format_srt_time(cue['start'])} --> {format_srt_time(cue['end'])}\n"
        + "\n".join(cue["lines"])
        for idx, cue in enumerate(non_overlapping, start=1)
    ]
    return ("\n\n".join(cleaned_blocks) + "\n") if cleaned_blocks else ""


def pick_best_srt(directory: Path) -> Path | None:
    preferred = ("sub.en.srt", "sub.en-orig.srt", "sub.en-US.srt", "sub.en-GB.srt")
    for name in preferred:
        candidate = directory / name
        if candidate.is_file() and candidate.stat().st_size > 0:
            return candidate
    others = sorted(
        (p for p in directory.glob("*.srt") if p.is_file() and p.stat().st_size > 0),
        key=lambda p: p.name.lower(),
    )
    return others[0] if others else None


def download_and_clean_subtitle(
    yt_dlp_cmd: str,
    yt_url: str,
    output_path: Path,
) -> Path:
    ffmpeg_cmd = find_tool("ffmpeg")
    base_cmd = [
        yt_dlp_cmd,
        "--no-warnings",
        "--no-playlist",
        "--skip-download",
        "--sub-langs", "en,en-orig,en-US,en-GB",
        "--sub-format", "srt/vtt/best",
    ]
    if ffmpeg_cmd:
        base_cmd += [
            "--ffmpeg-location", str(Path(ffmpeg_cmd).parent),
            "--convert-subs", "srt",
        ]

    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp_path = Path(tmp_dir)
        out_tmpl = str(tmp_path / "sub.%(ext)s")

        # 1. Kézi angol felirat előnyben részesítése, 2. automatikus tartalék
        last_err = ""
        srt_file = None
        for mode_flag, mode_label in (
            ("--write-subs", "kézi"),
            ("--write-auto-subs", "automatikus"),
        ):
            print(f"Angol felirat keresése ({mode_label})...")
            proc = subprocess.run(
                [*base_cmd, mode_flag, "-o", out_tmpl, yt_url],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=120,
            )
            srt_file = pick_best_srt(tmp_path)
            if srt_file:
                break
            if proc.stderr.strip():
                last_err = proc.stderr.strip()

        if not srt_file:
            if not ffmpeg_cmd and any(tmp_path.glob("*.vtt")):
                raise RuntimeError(
                    "Csak VTT felirat volt elérhető, az SRT-be konvertáláshoz FFmpeg szükséges."
                )
            detail = f" ({last_err})" if last_err else ""
            raise RuntimeError(f"Nem található angol felirat ehhez a videóhoz.{detail}")

        raw_text = srt_file.read_text(encoding="utf-8-sig", errors="replace")
        cleaned = clean_srt_text(raw_text)
        if not cleaned.strip():
            raise RuntimeError("A letöltött felirat tisztítás után üres lett.")

        output_path.parent.mkdir(parents=True, exist_ok=True)
        temp_out = output_path.with_name(f"{output_path.stem}.tmp.srt")
        try:
            temp_out.write_text(cleaned, encoding="utf-8")
            temp_out.replace(output_path)
        except BaseException:
            temp_out.unlink(missing_ok=True)
            raise

    print(f"Tisztított felirat kész: {output_path}")
    return output_path


def handle_subtitle(
    selected_video: dict,
    video_path: Path,
    explicit_yt_url: str | None = None,
) -> None:
    subtitle_path = video_path.with_name(f"{video_path.stem}{SUBTITLE_SUFFIX}")
    if subtitle_path.exists() and subtitle_path.stat().st_size > 0:
        print(f"Már megvan az angol felirat: {subtitle_path}")
        return

    yt_dlp_cmd = find_tool("yt-dlp")
    if not yt_dlp_cmd:
        raise RuntimeError(
            "Nem található a yt-dlp. Telepítsd (pl. winget install yt-dlp.yt-dlp), "
            "vagy másold a yt-dlp.exe fájlt a szkript mellé."
        )

    yt_url = explicit_yt_url
    if not yt_url:
        print("YouTube csatorna videólistájának lekérése...")
        entries = fetch_youtube_channel_videos(yt_dlp_cmd)
        best_entry, best_score = match_youtube_video(selected_video, entries)

        if best_entry and best_score >= YT_MIN_MATCH_SCORE:
            yt_url = best_entry["url"]
            print(f"Párosított YouTube videó: {best_entry['title']} (egyezés: {best_score:.2f})")
            print(f"  {yt_url}")
        else:
            if best_entry:
                print(
                    f"Nincs elég biztos YouTube-egyezés "
                    f"(legközelebbi: {best_entry['title']!r}, pontszám: {best_score:.2f})."
                )
            else:
                print("Nem található megfelelő videó a YouTube csatornán.")
            try:
                manual = input("Illeszd be a YouTube linket (Enter = kihagyás): ").strip()
            except EOFError:
                print("Nem interaktív futtatás: felirat kihagyva (használd a --yt-url kapcsolót).")
                return
            if not manual:
                print("Felirat letöltése kihagyva.")
                return
            yt_url = manual

    download_and_clean_subtitle(yt_dlp_cmd, yt_url, subtitle_path)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Szombati sáfársági videó és angol YouTube felirat letöltése."
    )
    parser.add_argument(
        "--list",
        action="store_true",
        help="Csak a 10 legfrissebb videó listázása letöltés nélkül.",
    )
    parser.add_argument(
        "--latest",
        action="store_true",
        help="Ha nincs pontos találat az adott szombatra, kérdés nélkül a legfrissebbet tölti le.",
    )
    parser.add_argument(
        "--no-trim",
        action="store_true",
        help="Kihagyja az outro levágását a videó végéről.",
    )
    parser.add_argument(
        "--no-sub",
        action="store_true",
        help="Kihagyja a YouTube angol felirat letöltését.",
    )
    parser.add_argument(
        "--yt-url",
        default=None,
        help="Konkrét YouTube videó URL megadása az automatikus keresés helyett.",
    )
    parser.add_argument(
        "--clean-srt",
        default=None,
        metavar="FAJL.SRT",
        help="Egy már meglévő SRT feliratfájl megtisztítása (max. 2 sorosra, átfedések nélkül).",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")

    args = parse_args(argv)

    if args.clean_srt:
        srt_path = Path(args.clean_srt)
        if not srt_path.is_file():
            print(f"Nem található a feliratfájl: {srt_path}")
            return 1
        raw_text = srt_path.read_text(encoding="utf-8-sig", errors="replace")
        cleaned = clean_srt_text(raw_text)
        if not cleaned.strip():
            print("A felirat tisztítás után üres lett, az eredeti fájl változatlan maradt.")
            return 1
        temp_out = srt_path.with_name(f"{srt_path.stem}.tmp.srt")
        try:
            temp_out.write_text(cleaned, encoding="utf-8")
            temp_out.replace(srt_path)
        except BaseException:
            temp_out.unlink(missing_ok=True)
            raise
        print(f"Felirat megtisztítva (max. {SUBTITLE_MAX_LINES} sor): {srt_path}")
        return 0

    trim_seconds = 0.0 if args.no_trim else TRIM_END_SECONDS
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

    if args.list:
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

        if args.latest:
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
        final_video_path = download_video(selected, trim_seconds=trim_seconds)
    except Exception as e:
        print(f"Hiba: {e}")
        return 1

    if DOWNLOAD_SUBTITLE and not args.no_sub:
        try:
            handle_subtitle(selected, final_video_path, explicit_yt_url=args.yt_url)
        except Exception as e:
            print(f"Felirat hiba (a videó sikeresen megmaradt): {e}")
            return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())