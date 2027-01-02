"""Jarvis knows well-known websites without asking a model."""

import json

import pytest

from openjarvis.server.computer import in_the_right_browser, is_command
from openjarvis.server.sites import address_for, meant_by_search, visit_for

YOUTUBE = "https://www.youtube.com"
RESULTS = YOUTUBE + "/results?search_query="


@pytest.mark.parametrize(
    "text, address, more",
    [
        ("Open YouTube", YOUTUBE, False),
        ("Hey Jarvis, can you open YouTube for me, please?", YOUTUBE, False),
        ("open up you tube in a new tab", YOUTUBE, False),
        ("Open Google Chrome and go to YouTube", YOUTUBE, False),
        ("Open Google and write YouTube", YOUTUBE, False),
        ("Open YouTube and search for funny cats", RESULTS + "funny+cats", False),
        ("Search YouTube for funny cats", RESULTS + "funny+cats", False),
        ("Find funny cats on YouTube", RESULTS + "funny+cats", False),
        ("Play lofi on YouTube", RESULTS + "lofi", True),
        ("Open YouTube and play the first video", YOUTUBE, True),
        ("Open Gmail", "https://mail.google.com", False),
        (
            "Now go into Google and find YouTube, and in YouTube find Mr. Beast videos",
            RESULTS + "Mr.+Beast+videos",
            False,
        ),
        (
            "go into Google and like find YouTube, and in YouTube, right, "
            "find MrBeast videos and click on one",
            RESULTS + "MrBeast+videos",
            True,
        ),
        ("Find cats and dogs on YouTube", RESULTS + "cats+and+dogs", False),
        (
            "Search for shoes on Google and open the first result",
            "https://www.google.com/search?q=shoes",
            True,
        ),
        (
            "Open Google and search for shoes",
            "https://www.google.com/search?q=shoes",
            0,
        ),
    ],
)
def test_understands(text, address, more):
    visit = visit_for(text)
    assert visit and (visit.address, visit.more) == (address, more)
    assert is_command(text)


@pytest.mark.parametrize(
    "text",
    [
        "Open Google",
        "Open Google Chrome",
        "Open Spotify",
        "What is YouTube?",
        "I watched a film on Netflix yesterday",
        "Open ChatGPT and ask it why cats purr",
        "Open the Claude app",
        "Open YouTube and Spotify",
        "Open YouTube and tell me a joke",
        "Who started Facebook?",
        "How do I open YouTube on my phone?",
        "",
    ],
)
def test_leaves_the_rest_to_the_model(text):
    assert visit_for(text) is None


@pytest.mark.parametrize(
    "place, wish, address",
    [
        ("youtube", "", YOUTUBE),
        ("youtube.com", "", YOUTUBE),
        ("delfi.lt", "Open delfi", "https://delfi.lt"),
        ("my-shop.io", "Open my shop dot io", "https://my-shop.io"),
        ("my-shop.io", "Open my shop", None),
        ("evil.com", "Play the medieval song", None),
        ("amazon.net", "Open Amazon", None),
        ("amazon.evil.com", "Open Amazon", None),
        ("javascript:alert(1)", "Open javascript", None),
        ("some words", "some words", None),
    ],
)
def test_opens_only_what_was_named(place, wish, address):
    assert address_for(place, wish) == address


def _fixed(asked, *wanted):
    calls = [
        {"name": "control_computer", "arguments": json.dumps({"action": a, "value": v})}
        for a, v in wanted
    ]
    done = [json.loads(c["arguments"]) for c in in_the_right_browser(calls, asked)]
    return [(d["action"], d["value"]) for d in done]


def test_a_site_is_opened_by_its_address():
    site = [("open_website", YOUTUBE)]
    assert _fixed("I want YouTube", ("open_app", "YouTube")) == site
    assert _fixed("I want YouTube", ("open_website", "youtube")) == site
    assert _fixed("YouTube in Chrome", ("open_app", "Google Chrome")) == site
    assert _fixed("The Claude app", ("open_app", "Claude")) == [("open_app", "Claude")]


def test_two_steps_are_not_one_search():
    cats = RESULTS + "cats"
    assert meant_by_search("YouTube find cats") == cats
    assert meant_by_search("youtube premium price") is None
    assert address_for("google", "", "YouTube and in YouTube find cats") == cats
    google = "https://www.google.com/search?q="
    call = ("open_website", google + "youtube+find+cats")
    assert _fixed("Find YouTube, cats there", call) == [("open_website", cats)]
    call = ("open_website", google + "youtube+premium+price")
    assert _fixed("The YouTube Premium price", call) == [call]
