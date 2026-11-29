"""Radar editorial RSS/Atom para EvelonGames."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from html import unescape
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import re
import time
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener, urlopen
from xml.etree import ElementTree as ET


UA = "EvelonGames-Radar/1.0 (+https://evelongames.com/)"
RULES = (
    ("rumores", "Rumores y filtraciones", "Alta", r"\b(rumou?rs?|leak\w*|reportedly|unconfirmed|according to sources)\b"),
    ("gratis", "Juegos gratis", "Alta", r"\b(free to keep|free weekend|free trial|free (?:pc )?games?|free on epic|free-to-play|giveaway)\b"),
    ("lanzamientos", "Lanzamientos", "Alta", r"\b(release date|launch date|launches?|releases? (?:on|in)|out now|coming to)\b"),
    ("trailers", "Tráilers", "Media", r"\b(trailers?|teasers?|gameplay reveal)\b"),
    ("actualizaciones", "Actualizaciones", "Media", r"\b(patch\w*|hotfix|update\w*|maintenance|balance changes)\b"),
    ("anuncios", "Anuncios", "Alta", r"\b(announc\w*|unveil\w*|reveal\w*|showcase|capcom spotlight|ubisoft forward|direct presentation|state of play|game pass|playstation plus|expansion|dlc)\b"),
    ("guias", "Oportunidades editoriales", "Media", r"\b(roadmap|beta|demo|early access|preload|pre-load|twitch drops|crossplay|server downtime)\b"),
    ("prensa", "Prensa internacional", "Media", r"\b(delay\w*|cancel\w*|shutdown|shut down|layoffs?|acqui\w*|sales milestone|record players|lawsuit)\b"),
)
EXCLUDE = re.compile(r"\b(review|buying guide|best deals|deal of the day|merchandise|gaming (?:monitor|mouse|keyboard|headset|chair)|sponsored|gift guide|disney\+|hulu|netflix)\b", re.I)
ROUTINE = re.compile(r"\b(hotfix\w*|maintenance|weekly recap|community (?:spotlight|roundup)|known issues)\b", re.I)
MAJOR_UPDATE = re.compile(r"\b(?:(?:major|content|anniversary|seasonal) update|update \d+\.0\b|version \d+\.0\b|season \d+|new (?:chapter|season|class|campaign)|expansion|dlc|title update)\b", re.I)
FORTNITE_MAJOR = re.compile(r"\b(?:new (?:chapter|season|game mode)|chapter \d+|season \d+|major update|launch(?:es|ed)? (?:on|for)|permanent(?:ly)? (?:free|removed)|shut(?:s|ting)? down)\b", re.I)
LEAGUE_MAJOR = re.compile(r"\b(?:new champion|champion (?:reveal|rework|spotlight)|ranked reset|worlds (?:finals?|champion\w*|schedule)|world championship (?:finals?|schedule))\b", re.I)
PROMO_VIDEO = re.compile(r"\b(?:music video|soundtrack|skin showcase|podcast|highlights reel)\b", re.I)
ROUTES = {
    "rumores": "RUMORES", "gratis": "GRATIS", "trailers": "TRAILERS",
    "actualizaciones": "ACTUALIZACIONES", "prensa": "PRENSA",
}
STOP = set("a an the is are of to and for in on at with from will now official new its by".split())
COLORS = {"Alta": 0xE74C3C, "Media": 0xF1C40F, "Baja": 0x5865F2}


def clean(value):
    return " ".join(unescape(re.sub(r"<[^>]*>", "", value)).split())


def web_url(value):
    try:
        parsed = urlsplit(value)
        if parsed.scheme in {"http", "https"} and parsed.hostname and not parsed.username:
            return value
    except ValueError:
        pass
    return ""


def canonical(url):
    parts = urlsplit(url)
    query = [(k, v) for k, v in parse_qsl(parts.query) if not k.lower().startswith("utm_")
             and k.lower() not in {"fbclid", "gclid", "ref"}]
    host = parts.netloc.lower().removeprefix("www.")
    return urlunsplit(("https", host, parts.path.rstrip("/"), urlencode(sorted(query)), ""))


def epoch(value):
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value)
    except ValueError:
        try:
            dt = parsedate_to_datetime(value)
        except (ValueError, TypeError, OverflowError):
            return None
    return int((dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)).timestamp())


def read_feed(data, source):
    root = ET.fromstring(data)
    for element in root.iter():
        element.tag = element.tag.rsplit("}", 1)[-1]
    if root.tag not in {"rss", "feed", "RDF"}:
        raise ValueError("La respuesta no es un feed RSS/Atom")
    for entry in root.findall(".//item") + root.findall("./entry"):
        title = clean(entry.findtext("title", ""))
        url = next((value for link in entry.findall("link")
                    if link.get("rel", "alternate") == "alternate"
                    and (value := web_url(link.get("href") or (link.text or "").strip()))), "")
        if not title or not url:
            continue
        summary = next((entry.findtext(key) for key in ("description", "summary", "encoded")
                        if entry.findtext(key)), "")
        image = next((value for tag in entry.iter()
                      if (tag.tag == "thumbnail" or
                          (tag.tag in {"content", "enclosure"} and
                           (tag.get("type", "").startswith("image/") or tag.get("medium") == "image")))
                      and (value := web_url(tag.get("url", "")))), "")
        published = next((stamp for key in ("published", "pubDate", "date", "updated")
                          if (stamp := epoch(entry.findtext(key))) is not None), None)
        yield dict(source=source, title=title, url=url, image=image,
                   published=published, summary=clean(summary)[:350])


class SteamTrending(HTMLParser):
    def __init__(self, source):
        super().__init__()
        self.source = source
        self.items = {}
        self.app = None
        self.title_parts = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        classes = attrs.get("class", "").split()
        if tag == "a" and "search_result_row" in classes:
            self.app = re.match(r"https://store\.steampowered\.com/app/(\d+)(?:/|$)",
                                attrs.get("href", ""))
        elif tag == "span" and "title" in classes and self.app:
            self.title_parts = []

    def handle_data(self, data):
        if self.title_parts is not None:
            self.title_parts.append(data)

    def handle_endtag(self, tag):
        if tag == "span" and self.title_parts is not None and self.app:
            title = " ".join("".join(self.title_parts).split())
            app_id = self.app[1]
            if title and len(self.items) < 15:
                self.items.setdefault(app_id, dict(
                    source=self.source, title=title,
                    url=f"https://store.steampowered.com/app/{app_id}/",
                    image="", published=None, summary="", trending_id=app_id,
                ))
            self.title_parts = None
        elif tag == "a":
            self.app = None
            self.title_parts = None


def fetch(source, cache):
    headers = {"User-Agent": UA, "Accept": "application/rss+xml, application/atom+xml, application/xml, text/xml, */*"}
    trending = source.get("kind") == "steam_trending"
    if trending:
        headers["Accept"] = "text/html"
    for key, value in cache.items():
        headers[key] = value
    try:
        with urlopen(Request(source["url"], headers=headers), timeout=12) as response:
            body = response.read(4_000_001)
            if len(body) > 4_000_000:
                raise ValueError("Feed superior a 4 MB")
            if trending:
                page = SteamTrending(source)
                page.feed(body.decode("utf-8", errors="replace"))
                if not page.items:
                    raise ValueError("La lista de Steam no contiene juegos utilizables")
                return list(page.items.values()), {}
            validators = {}
            for header, key in (("ETag", "If-None-Match"), ("Last-Modified", "If-Modified-Since")):
                if response.headers.get(header):
                    validators[key] = response.headers[header]
            return list(read_feed(body, source)), validators
    except HTTPError as exc:
        if exc.code == 304:
            return [], cache
        raise


def classify(item):
    if item.get("trending_id"):
        return "steam", "Novedades y tendencias de Steam", "Alta"
    title = item["title"]
    if EXCLUDE.search(title):
        return "baja", "Otros", "Baja"
    if re.search(r"\bfortnite\b", title, re.I):
        if not FORTNITE_MAJOR.search(title) or re.search(r"\b(?:skins?|shop|cosmetics?|emotes?|teasers?)\b", title, re.I):
            return "baja", "Otros", "Baja"
        return "actualizaciones", "Actualizaciones importantes", "Alta"
    if item["source"]["name"] == "FromSoftware · YouTube":
        if "発売日" in title or "発売決定" in title:
            return "lanzamientos", "Lanzamientos", "Alta"
        if re.search(r"トレーラー|トレイラー|ゲームプレイ", title):
            return "trailers", "Tráilers", "Media"
    if item["source"].get("highlights_only"):
        if ROUTINE.search(title) or PROMO_VIDEO.search(title):
            return "baja", "Otros", "Baja"
        if item["source"]["name"] == "League of Legends · YouTube" and LEAGUE_MAJOR.search(title):
            return "anuncios", "Anuncios", "Alta"
        for key, label, priority, pattern in RULES[:4]:
            if re.search(pattern, title, re.I):
                return key, label, priority
        if MAJOR_UPDATE.search(title):
            return "actualizaciones", "Actualizaciones importantes", "Alta"
        for key, label, priority, pattern in RULES[5:7]:
            if re.search(pattern, title, re.I):
                return key, label, priority
        return "baja", "Otros", "Baja"
    for text in (title, item["summary"]):
        for key, label, priority, pattern in RULES:
            if re.search(pattern, text, re.I):
                return key, label, priority
    if item["source"].get("trailer"):
        return "trailers", "Tráilers", "Media"
    return "baja", "Otros", "Baja"


def tokens(title):
    return sorted(set(re.findall(r"\w+", title.casefold())) - STOP)


def duplicate(item, history, now):
    current = set(tokens(item["title"]))
    for previous in history.values():
        if now - previous["seen"] > 72 * 3600:
            continue
        old = set(previous["words"])
        if current and (old == current or
                        (len(current & old) >= 4 and len(current & old) / len(current | old) >= .7)):
            return True
    return False


def embed(item, category, priority):
    source = item["source"]
    date = item["published"]
    payload = {
        "title": item["title"][:256], "url": item["url"], "color": COLORS[priority],
        "fields": [
            {"name": "Fuente", "value": source["name"], "inline": True},
            {"name": "Categoría", "value": category, "inline": True},
            {"name": "Prioridad", "value": priority, "inline": True},
            {"name": "Origen", "value": "Oficial" if source["official"] else "Prensa", "inline": True},
            {"name": "Publicación", "value": f"<t:{date}:f> · <t:{date}:R>" if date is not None else "Sin fecha", "inline": True},
        ],
    }
    if item.get("trending_id"):
        detected = int(time.time())
        payload["fields"][-1] = {"name": "Detectado", "value": f"<t:{detected}:f> · <t:{detected}:R>", "inline": True}
        payload["description"] = "El juego ha entrado entre los primeros puestos de Novedades y tendencias de Steam en España."
    if item["image"]:
        payload["image"] = {"url": item["image"]}
    return payload


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def post(webhook, message):
    if not re.fullmatch(r"https://(?:discord\.com|discordapp\.com)/api(?:/v\d+)?/webhooks/\d+/[\w-]+", webhook):
        raise RuntimeError("Formato de webhook de Discord inválido")
    payload = {"username": "EvelonGames Radar", "allowed_mentions": {"parse": []}, "embeds": [message]}
    request = Request(webhook + "?wait=true", data=json.dumps(payload).encode(),
                      headers={"Content-Type": "application/json", "User-Agent": UA})
    for attempt in range(3):
        try:
            with build_opener(NoRedirect).open(request, timeout=12):
                return
        except HTTPError as exc:
            if exc.code == 429 and attempt < 2:
                try:
                    delay = float(exc.headers.get("Retry-After") or json.load(exc)["retry_after"])
                except (ValueError, KeyError, TypeError, OSError):
                    delay = 2
                if 0 <= delay <= 30:
                    time.sleep(delay)
                    continue
            raise RuntimeError(f"Discord devolvió HTTP {exc.code}") from None
        except (OSError, URLError, ValueError):
            raise RuntimeError("Error de conexión con Discord") from None


def route(item, key, priority, default):
    names = [ROUTES[key]] if key in ROUTES else []
    if item["source"]["official"] and key in {"anuncios", "lanzamientos"}:
        names.append("OFICIALES")
    if priority == "Alta":
        names.append("ULTIMA_HORA")
    if not item["source"]["official"] and key != "rumores":
        names.append("PRENSA")
    return next((url for name in names if (url := os.getenv("DISCORD_WEBHOOK_" + name))), default)


def save(path, state):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(state, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8")
    temp.replace(path)


def item_key(item):
    return "steam-trending:" + item["trending_id"] if item.get("trending_id") else canonical(item["url"])


def run(args, sources, state, webhook, *, sample=False):
    now = int(time.time())
    history = state["history"]
    candidates = []
    validators = {}
    successful = 0
    failed = 0
    with ThreadPoolExecutor(max_workers=8) as pool:
        tasks = [(source, pool.submit(fetch, source, state["sources"].get(source["url"], {}).get("cache", {})))
                 for source in sources]
        for source, task in tasks:
            name, url = source["name"], source["url"]
            try:
                items, cache = task.result()
            except HTTPError as exc:
                print(f"{name}: HTTP {exc.code}")
                failed += 1
                continue
            except (OSError, ET.ParseError, ValueError) as exc:
                print(f"{name}: {type(exc).__name__}")
                failed += 1
                continue
            if url not in state["sources"] and not items:
                print(f"{name}: feed sin publicaciones utilizables")
                failed += 1
                continue
            successful += 1
            print(f"{name}: {len(items)} publicaciones")
            warm = url not in state["sources"] and not (args.dry_run or sample)
            for item in items:
                if warm:
                    history.setdefault(item_key(item), {"seen": now, "words": []})
                else:
                    candidates.append(item)
            if warm:
                state["sources"][url] = {"cache": cache}
            else:
                validators[url] = cache
                # Until delivery succeeds, the next run must see the full feed.
                if items:
                    state["sources"][url] = {"cache": {}}
    if not successful:
        return 1
    state["history"] = history = {k: v for k, v in history.items() if now - v["seen"] <= 30 * 86400}
    classified = [(item, classify(item)) for item in candidates]
    classified.sort(key=lambda row: (
        not row[0]["source"]["official"], ("Alta", "Media", "Baja").index(row[1][2]),
        -(row[0]["published"] or 0)
    ))
    delivery_errors = 0
    delivered = 0
    pending = set()
    sample_counts = {}
    for item, (code, category, priority) in classified:
        key = item_key(item)
        if key in history:
            if item.get("trending_id") and now - history[key]["seen"] >= 86400:
                history[key]["seen"] = now
            continue
        published = item["published"]
        recent = published is None or now - 48 * 3600 <= published <= now + 3600
        eligible = priority == "Alta" or ((args.dry_run or sample) and priority == "Media")
        if recent and eligible and (item.get("trending_id") or not duplicate(item, history, now)):
            if sample and (delivered >= 6 or sample_counts.get(priority, 0) >= 3):
                continue
            if delivered >= 15:
                pending.add(item["source"]["url"])
                continue
            if args.dry_run:
                print(f"[Simulación · {priority} · {category}] {item['title']}")
            else:
                try:
                    message = embed(item, category, priority)
                    if sample:
                        message["footer"] = {"text": "Muestra editorial · noticia real"}
                    destination = webhook if sample else route(item, code, priority, webhook)
                    post(destination, message)
                except RuntimeError as exc:
                    print(str(exc))
                    delivery_errors += 1
                    pending.add(item["source"]["url"])
                    continue
                time.sleep(.5)
            delivered += 1
            if sample:
                sample_counts[priority] = sample_counts.get(priority, 0) + 1
        compare_title = recent and eligible and not item.get("trending_id")
        history[key] = {"seen": now, "words": tokens(item["title"]) if compare_title else []}
        if not (args.dry_run or sample):
            save(args.state, state)
    for url, cache in validators.items():
        if url not in pending:
            state["sources"][url] = {"cache": cache}
    if not (args.dry_run or sample):
        save(args.state, state)
    print(f"Fuentes disponibles: {successful}; fallos de fuente: {failed}; alertas: {delivered}")
    return int(bool(delivery_errors) or (sample and not delivered))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--dry-run", action="store_true")
    modes.add_argument("--discord-test", action="store_true")
    modes.add_argument("--discord-sample", action="store_true")
    parser.add_argument("--state", type=Path, default=Path(".state/state.json"))
    parser.add_argument("--sources", type=Path, default=Path("sources.json"))
    args = parser.parse_args()
    webhook = os.getenv("DISCORD_WEBHOOK", "").strip()
    if not args.dry_run and not webhook:
        print("Configura el secreto DISCORD_WEBHOOK para activar la entrega.")
        return int(args.discord_test or args.discord_sample)
    if args.discord_test:
        try:
            post(webhook, {"title": "EvelonGames Radar · Prueba de conexión",
                           "description": "GitHub Actions puede enviar alertas a este canal.",
                           "color": COLORS["Media"]})
        except RuntimeError as exc:
            print(str(exc))
            return 1
        print("Discord confirmó la entrega de la prueba.")
        return 0
    sources = json.loads(args.sources.read_text(encoding="utf-8"))
    state = (json.loads(args.state.read_text(encoding="utf-8")) if not args.discord_sample and args.state.exists()
             else {"sources": {}, "history": {}})
    return run(args, sources, state, webhook, sample=args.discord_sample)


if __name__ == "__main__":
    raise SystemExit(main())
