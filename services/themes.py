"""App themes the admin can switch for every phone at once.

The choice is one setting ("app_theme"). It travels inside the public config bundle as "theme", so every phone gets it
the same way it gets tweaks and notifications: live while connected, within minutes while the app is closed, and at
once when Google push is configured (see routes/admin.py theme_set).

The Android app owns the actual look (colours, snow, fireworks, launcher icon); this list only names the themes and
gives the admin a small preview. Keep the ids in step with ThemeManager.kt in the app.
"""
import time
from datetime import datetime, timedelta, timezone

from models import get_setting, set_setting

DEFAULT = "normal"

# The moment every phone turns into the New Year look by itself: midnight at the start of 1 January 2027 in Kenya (EAT, UTC+3;
# Kenya has no daylight saving). It is one instant in time, so every phone flips at the same second wherever it is.
NEW_YEAR_AT_MS = int(datetime(2027, 1, 1, 0, 0, 0, tzinfo=timezone(timedelta(hours=3))).timestamp() * 1000)
NEW_YEAR_LABEL = "00:00 on 1 January 2027 (Nairobi time, EAT)"

THEMES = (
    {"id": "normal", "name": "GenzOne", "badge": "Normal",
     "blurb": "The everyday GenzVPN look. Follows the phone's light / dark choice. Standard launcher icon.",
     "colors": ["#FFFFFF", "#F6F6F6", "#6A4CFF", "#111111"], "bg": "#FFFFFF", "ink": "#111111", "accent": "#6A4CFF",
     "line": "genz", "tail": "vpn"},
    {"id": "christmas", "name": "Christmas", "badge": "Festive",
     "blurb": "Snowy winter-sky look with falling snowflakes, swinging baubles and twinkling lights on pine garlands, a "
              "Christmas tree, frosted cards with snow caps and holly, a Santa hat on the title, and a Santa-and-gifts "
              "footer. Santa hat on the launcher icon too.",
     "colors": ["#CFE6F8", "#FFFFFF", "#D62839", "#2E9E5B"], "bg": "#CFE6F8", "ink": "#13293D", "accent": "#D62839",
     "line": "genz", "tail": "vpn"},
    {"id": "newyear", "name": "New Year", "badge": "Festive",
     "blurb": "Midnight-purple sky with a 10-second firework and balloon show on open and connect, twinkling stars, a glowing city skyline, confetti, "
              "candy-cane animated card borders and a Happy New Year 2027 banner. Standard launcher icon.",
     "colors": ["#0B0A33", "#2C1B8C", "#F5C542", "#FF5FA2"], "bg": "#0B0A33", "ink": "#FFFFFF", "accent": "#F5C542",
     "line": "genz", "tail": "vpn"},
)
IDS = tuple(t["id"] for t in THEMES)


def now_ms():
    """The clock the theme schedule uses (one place, so tests can set it)."""
    return int(time.time() * 1000)


def chosen():
    """The theme the admin picked last, whatever the clock says."""
    value = get_setting("app_theme", DEFAULT)
    return value if value in IDS else DEFAULT


def choose(theme_id):
    """Records the admin's pick and when it was made (the New Year auto-switch only overrides picks made before it)."""
    set_setting("app_theme", theme_id)
    set_setting("app_theme_at", str(now_ms()))


def chosen_at_ms():
    try:
        return int(get_setting("app_theme_at", "0") or 0)
    except ValueError:
        return 0


def auto_newyear():
    """Whether every phone moves to the New Year look at NEW_YEAR_AT_MS by itself (on unless the admin turned it off)."""
    return get_setting("newyear_auto", "1") != "0"


def _auto_applies():
    return auto_newyear() and chosen() != "newyear" and chosen_at_ms() < NEW_YEAR_AT_MS


def current():
    """The theme phones should be wearing now; anything unknown falls back to the normal look."""
    if _auto_applies() and now_ms() >= NEW_YEAR_AT_MS:
        return "newyear"
    return chosen()


def upcoming():
    """What the phones are told to switch to later, as {"id", "at"} (epoch milliseconds), or None. The phones switch on
    their own clock at that instant, even offline or with the app closed."""
    if _auto_applies() and now_ms() < NEW_YEAR_AT_MS:
        return {"id": "newyear", "at": NEW_YEAR_AT_MS}
    return None


def name_of(theme_id):
    return next((t["name"] for t in THEMES if t["id"] == theme_id), theme_id)
