"""Well-known websites, and sentences that only ask to open or search one.

Those are understood here, without a model: it is quicker, costs nothing of the
free limit, and always opens the page in a new tab.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import quote_plus, urlsplit


@dataclass(frozen=True)
class Site:
    """A website and, when it has one, the address of its search results."""

    name: str
    home: str
    search: str = ""

    def address(self, search: str = "") -> str:
        """Its home page, or the results for *search*."""
        if search and self.search:
            return self.search + quote_plus(search)
        return self.home


_GOOGLE = Site("Google", "https://www.google.com", "https://www.google.com/search?q=")
_SITES = {
    r"you ?tube": Site(
        "YouTube",
        "https://www.youtube.com",
        "https://www.youtube.com/results?search_query=",
    ),
    r"google maps": Site(
        "Google Maps", "https://maps.google.com", "https://www.google.com/maps/search/"
    ),
    r"google images": Site(
        "Google Images", "https://images.google.com", "https://www.google.com/images?q="
    ),
    r"google translate": Site("Google Translate", "https://translate.google.com"),
    r"google (?:docs|documents)": Site("Google Docs", "https://docs.google.com"),
    r"google drive": Site("Google Drive", "https://drive.google.com"),
    r"google calendar": Site("Google Calendar", "https://calendar.google.com"),
    r"(?:gmail|google mail)": Site("Gmail", "https://mail.google.com"),
    r"google(?: chrome)?": _GOOGLE,
    r"wikipedia": Site(
        "Wikipedia",
        "https://en.wikipedia.org",
        "https://en.wikipedia.org/w/index.php?search=",
    ),
    r"amazon": Site("Amazon", "https://www.amazon.com", "https://www.amazon.com/s?k="),
    r"ebay": Site(
        "eBay", "https://www.ebay.com", "https://www.ebay.com/sch/i.html?_nkw="
    ),
    r"reddit": Site(
        "Reddit", "https://www.reddit.com", "https://www.reddit.com/search/?q="
    ),
    r"twitch": Site(
        "Twitch", "https://www.twitch.tv", "https://www.twitch.tv/search?term="
    ),
    r"git ?hub": Site("GitHub", "https://github.com", "https://github.com/search?q="),
    r"netflix": Site(
        "Netflix", "https://www.netflix.com", "https://www.netflix.com/search?q="
    ),
    r"tik ?tok": Site(
        "TikTok", "https://www.tiktok.com", "https://www.tiktok.com/search?q="
    ),
    r"instagram": Site("Instagram", "https://www.instagram.com"),
    r"facebook": Site("Facebook", "https://www.facebook.com"),
    r"garmin connect": Site("Garmin Connect", "https://connect.garmin.com"),
    r"chat ?gpt": Site("ChatGPT", "https://chatgpt.com"),
    r"claude": Site("Claude", "https://claude.ai"),
    r"gemini": Site("Gemini", "https://gemini.google.com"),
}
_ANY = "|".join(_SITES)


def site_called(name: str) -> Site | None:
    """The website with this *name*, or None."""
    text = " ".join(name.lower().split())
    return next((s for p, s in _SITES.items() if re.fullmatch(p, text)), None)


def sites_in(text: str) -> list[Site]:
    """The websites that *text* names, but not Google as the browser."""
    found = []
    for name in re.findall(rf"\b(?:{_ANY})\b", text.lower()):
        site = site_called(name)
        if site and site is not _GOOGLE and site not in found:
            found.append(site)
    return found


_USUAL = {"com", "org", "net", "lt"}  # Endings that nobody says aloud.
_DOMAIN = re.compile(r"(?:https?://)?(?:[\w-]+\.)+[a-z]{2,}(?:[/?#]\S*)?", re.I)


def address_for(place: str, wish: str, search: str = "") -> str | None:
    """The address of *place*, if it may be opened for the user's *wish*.

    The one who asks may have read a stranger's page. So it is a well-known
    site, or one that the user named.
    """
    place = place.strip()
    site = site_called(place)
    if site:
        return site.address(search)
    if not _DOMAIN.fullmatch(place):
        return None
    address = place if "://" in place else f"https://{place}"
    host = (urlsplit(address).hostname or "").removeprefix("www.")
    for site in _SITES.values():
        if (urlsplit(site.home).hostname or "").removeprefix("www.") == host:
            return site.address(search)
    stem, _, end = host.rpartition(".")
    if site_called(stem):
        return None  # Not the real one, such as amazon.example.
    spoken = re.findall(r"[a-z0-9]+", wish.lower().replace(" dot ", "."))
    runs = {
        "".join(spoken[i:j])
        for i in range(len(spoken))
        for j in range(i + 1, min(i + 5, len(spoken) + 1))
    }
    plain = re.sub(r"[^a-z0-9]", "", stem)
    if plain + end in runs or (end in _USUAL and len(plain) > 2 and plain in runs):
        return address
    return None


@dataclass(frozen=True)
class Visit:
    """A page to open, and whether the user wants more done on it then."""

    site: Site
    search: str = ""
    more: bool = False

    @property
    def address(self) -> str:
        """Where it is."""
        return self.site.address(self.search)

    @property
    def words(self) -> str:
        """What he says about it."""
        if self.search and self.site.search:
            return f"Searching {self.site.name} for {self.search}."
        return f"Opening {self.site.name}."


_NAME = r"(?:d?j|ch)[ae]r?v[ie]s"
_START = re.compile(
    rf"\W*(?:(?:hey|ok|okay|so|and|now|then|please|just|yes|well|uh|um|{_NAME}|"
    r"can you|could you|would you|will you|i want you to|i need you to)\W+)*",
    re.I,
)
_END = re.compile(
    rf"(?:\W+(?:please|for me|now|{_NAME}|thanks|thank you|"
    r"in (?:a |the )?(?:new )?(?:tab|window)|"
    r"(?:in|on|with|using) (?:the )?(?:(?:google )?chrome|google|(?:microsoft )?edge)))"
    r"*\W*$",
    re.I,
)
_OPEN = r"(?:open(?:ed)?(?: up| me| to me| for me)?|go to|launch|start|show me|visit)"
_FIND = (
    r"(?:search(?: up)?(?: for)?|look(?: up| for)|find(?: me)?|type(?: in)?|"
    r"write(?: in)?|google)"
)
# "Open Google and write YouTube" is only a long way to YouTube.
_BY_GOOGLE = re.compile(
    rf"{_OPEN} (?:the )?google(?: chrome)?\W+(?:(?:and|then)\W+)*"
    rf"(?:(?:{_OPEN}|{_FIND})\W+)(?=(?:the )?(?:{_ANY})\b)",
    re.I,
)
_A_SITE = rf"(?:the |my )?(?P<site>{_ANY})(?: website| page| site)?"
_JUST_OPEN = re.compile(rf"{_OPEN} {_A_SITE}", re.I)
_OPEN_AND_FIND = re.compile(
    rf"(?:{_OPEN}|on|in) {_A_SITE}\W+(?:(?:and|then)\W+)*{_FIND}\W+(?P<what>.+)", re.I
)
_FIND_ON = re.compile(rf"{_FIND}\W+(?P<what>.+?) (?:on|in) {_A_SITE}", re.I)
_SEARCH_SITE = re.compile(rf"search {_A_SITE} for (?P<what>.+)", re.I)
_PLAY_ON = re.compile(
    rf"(?:play|watch|put on)(?: me)? (?P<what>.+?) (?:on|in) {_A_SITE}", re.I
)
_AND_MORE = re.compile(
    r"\W+(?:(?:and|then)\W+)+(?=(?:play|open|click|press|choose|select|pick|watch|"
    r"start|put|like|send|read|show|buy|add|scroll|go)\b).*$",
    re.I,
)
_IT = re.compile(r"(?:it|this|that|them|something|stuff|things?)", re.I)


def visit_for(text: str) -> Visit | None:
    """The page that *text* plainly asks for; None when it needs a model."""
    text = text.replace("\u2019", "'").strip()
    text = text[_START.match(text).end() :]
    text = _END.sub("", text)
    text = _BY_GOOGLE.sub("open ", text, count=1)
    whole = _AND_MORE.sub("", text)
    more = whole != text
    whole = _END.sub("", whole)
    for pattern in (_JUST_OPEN, _PLAY_ON, _SEARCH_SITE, _OPEN_AND_FIND, _FIND_ON):
        found = pattern.fullmatch(whole)
        if not found:
            continue
        site = site_called(found["site"])
        what = found.groupdict().get("what") or ""
        what = " ".join(what.strip(" \t.,!?\"'").split())
        if site is None or (site is _GOOGLE and not what):
            return None  # Google alone is the browser.
        if what and (_IT.fullmatch(what) or not site.search):
            return None
        return Visit(site, what, more or pattern is _PLAY_ON)
    return None
