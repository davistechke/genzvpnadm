"""App themes the admin can switch for every phone at once.

The choice is one setting ("app_theme"). It travels inside the public config bundle as "theme", so every phone gets it
the same way it gets tweaks and notifications: live while connected, within minutes while the app is closed, and at
once when Google push is configured (see routes/admin.py theme_set).

The Android app owns the actual look (colours, snow, fireworks, launcher icon); this list only names the themes and
gives the admin a small preview. Keep the ids in step with ThemeManager.kt in the app.
"""
from models import get_setting

DEFAULT = "normal"

THEMES = (
    {"id": "normal", "name": "GenzOne", "badge": "Normal",
     "blurb": "The everyday GenzVPN look. Follows the phone's light / dark choice. Standard launcher icon.",
     "colors": ["#FFFFFF", "#F6F6F6", "#6A4CFF", "#111111"], "bg": "#FFFFFF", "ink": "#111111", "accent": "#6A4CFF",
     "line": "genz", "tail": "vpn"},
    {"id": "christmas", "name": "Christmas", "badge": "Festive",
     "blurb": "Pine-green night with Christmas red and gold, falling snow, a festive banner, and a small Santa hat on "
              "top of the GenzVPN launcher icon.",
     "colors": ["#0B1F17", "#143524", "#E5383B", "#F4C95D"], "bg": "#0B1F17", "ink": "#FFF8F0", "accent": "#E5383B",
     "line": "genz", "tail": "vpn"},
    {"id": "newyear", "name": "New Year", "badge": "Festive",
     "blurb": "Midnight navy with champagne gold, drifting confetti and firework sparkles, and a Happy New Year "
              "banner. Standard launcher icon.",
     "colors": ["#0A0B1E", "#14163A", "#F5C542", "#FF5FA2"], "bg": "#0A0B1E", "ink": "#FFF6DC", "accent": "#F5C542",
     "line": "genz", "tail": "vpn"},
)
IDS = tuple(t["id"] for t in THEMES)


def current():
    """The theme phones should be wearing now; anything unknown falls back to the normal look."""
    value = get_setting("app_theme", DEFAULT)
    return value if value in IDS else DEFAULT


def name_of(theme_id):
    return next((t["name"] for t in THEMES if t["id"] == theme_id), theme_id)
