import httpx
import pytest

from assistant.tools.search import SearchError, WebSearch, _speakable
from assistant.tools.weather import WeatherTool, _deg, _pick, _split_request, weather_scene

MUMBAI = {"name": "Mumbai", "latitude": 19.07, "longitude": 72.88, "country": "India",
          "country_code": "IN", "admin1": "Maharashtra"}


def make_tool(default="", log=None):
    def handler(request: httpx.Request) -> httpx.Response:
        if log is not None:
            log.append(request.url.host)
        if "geocoding" in request.url.host:
            if request.url.params["name"] == "atlantis":
                return httpx.Response(200, json={})
            return httpx.Response(200, json={"results": [MUMBAI]})
        if request.url.params.get("current"):
            return httpx.Response(200, json={
                "current": {
                    "temperature_2m": 31.4, "apparent_temperature": 36.2, "weather_code": 2,
                    "relative_humidity_2m": 70, "wind_speed_10m": 12.0, "precipitation": 0.0,
                    "is_day": 1,
                },
                "daily": {
                    "temperature_2m_max": [33.0],
                    "temperature_2m_min": [26.0],
                },
            })
        return httpx.Response(200, json={"daily": {
            "time": ["2026-10-29", "2026-10-30"], "weather_code": [2, 61],
            "temperature_2m_max": [33.0, 31.2], "temperature_2m_min": [26.0, 25.1],
            "precipitation_sum": [0.0, 4.2]}})
    return WeatherTool(default, client=httpx.Client(transport=httpx.MockTransport(handler)))


def test_current_weather():
    result = make_tool().get_weather({"location": "in mumbai"})
    assert result.ok
    assert result.message == "In Mumbai it's 31 degrees with partly cloudy skies. It feels like 36."
    card = result.data["card"]
    assert card["kind"] == "weather"
    assert card["day"] == "today"
    assert card["location"] == "Mumbai"
    assert (card["temperature"], card["feels_like"], card["high"], card["low"]) == (31, 36, 33, 26)
    assert card["scene"] == "partly_cloudy_day"


def test_tomorrows_forecast_from_the_place_text_or_the_day_slot():
    expected = "Tomorrow in Mumbai, expect light rain, with a high of 31 and a low of 25 degrees."
    res1 = make_tool().get_weather({"location": "mumbai tomorrow"})
    assert res1.message == expected
    assert res1.data["card"]["kind"] == "weather"
    assert res1.data["card"]["day"] == "tomorrow"
    assert (res1.data["card"]["high"], res1.data["card"]["low"]) == (31, 25)
    assert res1.data["card"]["scene"] == "rain"
    assert make_tool().get_weather({"day": "tomorrow", "location": "right now in mumbai"}).message == expected


@pytest.mark.parametrize("code, is_day, expected", [
    (0, True, "clear_day"),
    (0, False, "clear_night"),
    (2, True, "partly_cloudy_day"),
    (2, False, "partly_cloudy_night"),
    (3, True, "cloudy"),
    (45, True, "fog"),
    (61, True, "rain"),
    (73, True, "snow"),
    (95, True, "thunderstorm"),
])
def test_weather_scene_mapping(code, is_day, expected):
    assert weather_scene(code, is_day=is_day) == expected


def test_default_location():
    assert make_tool("Mumbai").get_weather({}).message.startswith("In Mumbai it's 31 degrees")


def test_asks_which_city():
    result = make_tool().get_weather({})
    assert (result.ok, result.message) == (False, "Which city?")
    assert (result.follow_up.intent, result.follow_up.slot) == ("get_weather", "location")
    assert result.follow_up.slots == {"day": "today"}


def test_unknown_city_asks_again():
    result = make_tool().get_weather({"location": "atlantis"})
    assert result.message == "I couldn't find a place called atlantis. Which city?"
    assert result.follow_up.slot == "location"


def test_geocoding_is_cached():
    log = []
    tool = make_tool(log=log)
    tool.get_weather({"location": "mumbai"})
    tool.get_weather({"location": "mumbai"})
    assert sum("geocoding" in host for host in log) == 1


FAILURES = [
    lambda request: (_ for _ in ()).throw(httpx.ConnectError("boom")),    # network down
    lambda request: httpx.Response(500),                                  # server error
    lambda request: httpx.Response(200, content=b"not json"),             # garbage
]
NOT_REACHED = "I couldn't reach the weather service right now."


def client_for(handler):
    return httpx.Client(transport=httpx.MockTransport(handler))


@pytest.mark.parametrize("failure", FAILURES)
def test_geocoding_failures_become_one_spoken_sentence(failure):
    result = WeatherTool("", client=client_for(failure)).get_weather({"location": "mumbai"})
    assert not result.ok and result.message == NOT_REACHED


@pytest.mark.parametrize("failure", [
    *FAILURES,
    lambda request: httpx.Response(200, json={"unexpected": True}),       # wrong shape
])
def test_forecast_failures_become_one_spoken_sentence(failure):
    def handler(request):
        if "geocoding" in request.url.host:
            return httpx.Response(200, json={"results": [MUMBAI]})       # the city is found...
        return failure(request)                                          # ...and the forecast fails

    result = WeatherTool("", client=client_for(handler)).get_weather({"location": "mumbai"})
    assert not result.ok and result.message == NOT_REACHED


def test_a_geocoding_reply_without_results_means_unknown_place():
    handler = lambda request: httpx.Response(200, json={"generationtime_ms": 0.4})
    result = WeatherTool("", client=client_for(handler)).get_weather({"location": "mumbai"})
    assert result.message == "I couldn't find a place called mumbai. Which city?"

@pytest.mark.parametrize("text, expected", [
    ("for tomorrow", ("", "tomorrow")), ("the weather in new york", ("new york", None)),
    ("in mumbai tomorrow", ("mumbai", "tomorrow")), ("right now in delhi", ("delhi", None)),
])
def test_split_request(text, expected):
    assert _split_request(text) == expected


@pytest.mark.parametrize("value, spoken", [(-3.4, "minus 3"), (0.4, "0"), (31.6, "32")])
def test_deg(value, spoken):
    assert _deg(value) == spoken


def test_pick_prefers_the_matching_country_or_region():
    paris_fr = {"name": "Paris", "country": "France", "country_code": "FR", "admin1": "Île-de-France"}
    paris_tx = {"name": "Paris", "country": "United States", "country_code": "US", "admin1": "Texas"}
    assert _pick([paris_fr, paris_tx], "texas") is paris_tx
    assert _pick([paris_fr, paris_tx], "") is paris_fr
    assert _pick([paris_fr, paris_tx], "narnia") is paris_fr


# ---- web search -------------------------------------------------------------

PYTHON = [{"title": "Python", "href": "https://www.python.org/about/",
           "body": "Python is a programming language. It lets you work quickly and "
                   "integrate systems more effectively. Learn more..."}]


def test_search_speaks_the_best_snippet_and_names_the_source():
    result = WebSearch(search_fn=lambda q: PYTHON).web_search({"query": "python"})
    assert result.ok
    assert result.message.startswith("According to python.org: Python is a programming language.")
    assert "Learn more" not in result.message
    assert result.data["results"][0]["url"] == "https://www.python.org/about/"


def test_search_asks_what_to_search_for():
    result = WebSearch(search_fn=lambda q: PYTHON).web_search({})
    assert result.message == "What should I search for?" and result.follow_up.slot == "query"


def test_search_with_no_results_or_no_snippets_or_a_failure():
    assert WebSearch(search_fn=lambda q: []).web_search({"query": "zzzz"}).message == \
        "I didn't find anything for zzzz."
    titles_only = [{"title": "Python", "href": "https://python.org", "body": ""}]
    assert WebSearch(search_fn=lambda q: titles_only).web_search({"query": "x"}).message == \
        "The top result is Python."

    def failing(query):
        raise SearchError("I couldn't search the web right now.")

    result = WebSearch(search_fn=failing).web_search({"query": "x"})
    assert (result.ok, result.message) == (False, "I couldn't search the web right now.")


@pytest.mark.parametrize("snippet, spoken", [
    ("🔥 Hot take!! See https://x.com/a for more... ", "Hot take!! See for more"),
    ("Python is a language that...", "Python is a language that"),
    ("", ""),
])
def test_speakable_cleans_up_text(snippet, spoken):
    assert _speakable(snippet, max_sentences=2) == spoken


def test_speakable_defaults_to_one_sentence():
    assert _speakable("One. Two. Three.") == "One."


def test_speakable_limits_sentences_and_length():
    assert _speakable("One. Two. Three.", max_sentences=2) == "One. Two."
    long = _speakable("word " * 100)
    assert len(long) <= 280 and long.endswith("word")
