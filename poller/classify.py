"""Popularity gating, true-multicolor verification, and Color Matters vs. Any Colors classification.

Pure stdlib helpers used by the poller to:
1. Enforce a strict popularity threshold ("collect only popular").
2. Exclude monocolor prints, single-spool silk/rainbow filament traps, and printer
   utility/test accessories (poop chutes, swatches, spool holders, calibration prints).
3. Differentiate true multicolor models into:
   - "specific" ("Color Matters"): exact filament colors define the design
     (characters, Pokeballs, logos, flags, HueForge art, seasonal/iconic motifs).
   - "any" ("Any Colors"): genuinely multicolor (2+ spools), but any contrasting
     colors work (geometric planters, chess sets, desk organizers, fidgets, dice boxes).
"""

from __future__ import annotations

import re
from typing import Iterable, Sequence

# Printer utilities / calibration prints that pollute "ams" / "color change" searches
_EXCLUDED_UTILITY_RE = re.compile(
    r"\b("
    r"poop\s*(chute|bucket|bin|slide|deflector|catcher|slide)|"
    r"purge\s*(bin|bucket|chute|line|tower|test)|"
    r"filament\s*(swatch|sample|clip|clips|roller|guide|dryer|spool|rewinder|cutter|sensor|buffer)|"
    r"spool\s*(holder|adapter|ring|weight|roller|rack|winder|desiccant|insert|box)|"
    r"ams\s*(lite\s*)?(top\s*|wall\s*|side\s*)?(riser|stand|mount|stack|enclosure|feeder|saver|button|disconnect|desiccant|dry\s*box|ptfe|hub|bracket|adapter|cover|holder)|"
    r"mmu[23]?\s*(buffer|idler|selector|bracket|mount|ptfe|spool|cassette|holder)|"
    r"ptfe\s*(tube|clip|guide|bracket|tool|remover)|"
    r"desiccant\s*(pod|box|holder|container|tray)|"
    r"silica\s*gel|"
    r"bed\s*(scraper|level|calibration)|"
    r"calibration\s*(cube|test|card|swatch)|"
    r"tolerance\s*test|"
    r"temperature\s*tower|"
    r"retraction\s*test|"
    r"color\s*swatch(es)?|"
    r"swatch\s*(card|box|holder|board|display)|"
    r"nozzle\s*(wiper|brush|box|holder|case)|"
    r"build\s*plate\s*(holder|stand|rack)|"
    r"toolhead\s*(stand|cover|shroud)|"
    r"extruder\s*(visualizer|indicator)|"
    r"printer\s*(riser|stand|mod|upgrade)|"
    r"prusa\s*enclosure|"
    r"filament\s*manager|"
    r"test\s*(benchy|print)|"
    r"multicolou?r\s*torture|"
    r"wipe\s*tower|"
    r"cable\s*(chain|clip|guide)\s*for\s*(bambu|prusa|ender|voron|snapmaker)"
    r")\b",
    re.IGNORECASE,
)

# Explicit multi-spool / multicolor printing proof in title, summary, tags, or filenames
_MULTICOLOR_PROOF_RE = re.compile(
    r"\b("
    r"multi[\s\-_]?colou?r(ed|s)?|"
    r"multi[\s\-_]?material|"
    r"ams|mmu|mmu2s?|mmu3|"
    r"hueforge|filament\s*painting|"
    r"colou?r[\s\-_]?change|colou?r[\s\-_]?swap|"
    r"filament[\s\-_]?swap|filament[\s\-_]?change|"
    r"layer[\s\-_]?swap|layer[\s\-_]?change|m600|"
    r"dual[\s\-_]?colou?r|two[\s\-_]?colou?r|bi[\s\-_]?colou?r|"
    r"[2-8][\s\-_]?colou?rs?|"
    r"no[\s\-_]?ams|without\s+ams|"
    r"multi[\s\-_]?part|multipart|"
    r"snapswap|toolchanger|idex|prusa\s*xl|bambu\s*ams|ace\s*pro|cfs|"
    r"colou?red\s*3mf|painted\s*(in|for|3mf|version|edition)|"
    r"separate\s*(parts|colors|colours)\s*for\s*colou?r"
    r")\b",
    re.IGNORECASE,
)

# Strong multi-spool proof (overrides single-spool silk/rainbow mentions)
_STRONG_MULTISPOOL_RE = re.compile(
    r"\b("
    r"ams|mmu|mmu2s?|mmu3|hueforge|filament\s*painting|"
    r"colou?r[\s\-_]?change|colou?r[\s\-_]?swap|filament[\s\-_]?swap|m600|"
    r"no[\s\-_]?ams|multi[\s\-_]?part|multipart|toolchanger|idex|prusa\s*xl|snapswap|"
    r"painted\s+in\s+(prusaslicer|bambu|orca)"
    r")\b",
    re.IGNORECASE,
)

# Single-spool color-effect filament or hand-painted warnings (monocolor traps!)
_SINGLE_SPOOL_TRAP_RE = re.compile(
    r"\b("
    r"(rainbow|silk|tri[\s\-_]?colou?r|dual[\s\-_]?extrusion|co[\s\-_]?extrusion|gradient|chameleon|magic)\s*(pla|petg|filament)|"
    r"hand[\s\-_]?painted|acrylic\s*paint|airbrush(ed)?|resin\s*print"
    r")\b",
    re.IGNORECASE,
)

# Distinct color names inside STL/3MF filenames (e.g. "body_red.stl", "eyes_black.stl")
_FILENAME_COLOR_RE = re.compile(
    r"(?:^|[_\-\s\.])(black|white|red|blue|green|yellow|orange|purple|pink|brown|grey|gray|gold|silver|cyan|magenta|tan|beige)(?:[_\-\s\.]|$)",
    re.IGNORECASE,
)

# Subjects where specific filament colors are central to the design ("Color Matters")
_COLOR_SPECIFIC_RE = re.compile(
    r"\b("
    r"hueforge|filament\s*painting|lithophane|lightbox|light\s*box|wall\s*art|portrait|poster|framed\s*art|"
    r"flag|flags|logo|logos|emblem|crest|coat\s*of\s*arms|badge|sign|signs|plaque|qr\s*code|emoji|meme|tuxedo|first\s*aid|"
    r"pok[eé]mon|pok[eé]ball|pikachu|charizard|bulbasaur|squirtle|charmander|eevee|gengar|snorlax|mew|jigglypuff|psyduck|magikarp|"
    r"mario|luigi|yoshi|kirby|toad|bowser|peach|goomba|koopa|boo|question\s*block|warp\s*pipe|"
    r"zelda|triforce|hyrule|korok|majora|master\s*sword|"
    r"minecraft|creeper|enderman|axolotl|sonic|shadow|tails|pacman|pac[\s\-]man|among\s*us|tetris|rubik|"
    r"star\s*wars|vader|stormtrooper|r2[\s\-]?d2|grogu|yoda|mandalorian|lightsaber|millennium\s*falcon|death\s*star|"
    r"spider[\s\-]?man|batman|deadpool|iron\s*man|captain\s*america|hulk|thor|avengers|marvel|superman|joker|harley|"
    r"harry\s*potter|hogwarts|slytherin|gryffindor|hufflepuff|ravenclaw|totoro|ghibli|anime|naruto|one\s*piece|goku|dragon\s*ball|hello\s*kitty|snoopy|stitch|minion|disney|lego|fallout|nuka|halo|portal|tux|linux|"
    r"god\s*of\s*war|blades\s*of\s*chaos|clash\s*royale|monopoly|phase\s*10|mimic\s*chest|monster\s*energy|red\s*bull|coca[\s\-]?cola|starbucks|prusa\s*buddy|flexi\s*buddy|"
    r"panda|penguin|bee|bumblebee|ladybug|frog|clownfish|nemo|flamingo|fox|duck|rubber\s*duck|chicken|rooster|cow|zebra|tiger|giraffe|koala|raccoon|sloth|capybara|owl|parrot|toucan|shark|whale|orca|turtle|corgi|shiba|cat|kitten|dog|puppy|bunny|rabbit|sheep|lamb|platypus|wolf|hippo|bear|deer|butterfly|koi|crab|snail|"
    r"santa|grinch|snowman|christmas|xmas|candy\s*cane|wreath|gingerbread|reindeer|rudolph|elf|nutcracker|nativity|hanukkah|dreidel|"
    r"pumpkin|jack[\s\-]?o[\s\-]?lantern|ghost|witch|skeleton|skull|zombie|frankenstein|halloween|easter|valentine|heart|"
    r"watermelon|avocado|burger|cheeseburger|pizza|sushi|donut|doughnut|strawberry|pineapple|banana|carrot|apple|cherry|cupcake|ice\s*cream|taco|coffee|beer|"
    r"earth|globe|world\s*map|planet|moon|sun|rainbow|flower|rose|sunflower|tulip|cactus|mushroom|toadstool|bonsai|"
    r"traffic|stop\s*sign|exit\s*sign|no\s*smoking|wifi|restroom|catan|uno|playing\s*card|nfl|nba|mlb|f1|formula\s*1|ferrari|porsche|bmw|tesla|playstation|xbox|nintendo|switch|gameboy"
    r")\b",
    re.IGNORECASE,
)

# Designs where ANY contrasting colors work great ("Any Colors")
_COLOR_FLEXIBLE_RE = re.compile(
    r"\b("
    r"chess|checkers|backgammon|dice\s*(tower|box|tray|vault|case|holder|cup|jail)|"
    r"board\s*game\s*(organizer|insert|tray|box|holder)|token\s*(tray|box|holder)|"
    r"gridfinity|desk\s*(organizer|tray|caddy)|pen\s*holder|pencil\s*(holder|cup)|phone\s*stand|tablet\s*stand|headphone\s*stand|controller\s*stand|watch\s*stand|"
    r"storage\s*(box|bin|drawer|case|container|tray)|tool\s*(box|tray|organizer)|cable\s*(box|organizer)|"
    r"planter|flower\s*pot|succulent\s*pot|vase|bowl|basket|tray|coaster|coasters|trivet|napkin|"
    r"lamp\s*shade|lampshade|candle\s*holder|tea\s*light|ornament|bauble|spiral|voronoi|geometric|hex(agon)?|wave|ribbed|twisted|knurled|"
    r"fidget|infinity\s*cube|gear\s*(cube|ball|sphere|fidget)|clicker|spinner|gyro|passthrough|cone\s*fidget|impossible\s*cone|"
    r"flexi\s*(dragon|snake|lizard|gecko|dino|dinosaur|rex|octo|octopus|slug|centipede|crystal|wyvern|serpent)|"
    r"articulated\s*(dragon|snake|lizard|gecko|dino|dinosaur|octopus|slug|crystal|wyvern)|"
    r"hinge|plier|pliers|clip|clamp|latch|knob|handle|grip|bumper|case|zipper|roller|scraper|spatula|boomerang|whistle|carabiner|keychain\s*tag|name\s*tag|bag\s*tag|luggage\s*tag"
    r")\b",
    re.IGNORECASE,
)


def _join_text(
    title: str,
    summary: str = "",
    tags: Sequence[str] = (),
    file_names: Sequence[str] = (),
) -> str:
    parts = [title, summary]
    if tags:
        parts.append(" ".join(tags))
    if file_names:
        parts.append(" ".join(file_names))
    return " ".join(p for p in parts if p)


def is_excluded_utility(
    title: str,
    summary: str = "",
    tags: Sequence[str] = (),
) -> bool:
    """Return True if the model is a printer accessory/swatch/calibration utility."""
    text = f"{title} {summary}"
    if _EXCLUDED_UTILITY_RE.search(text):
        return True
    tag_text = " ".join(tags)
    if re.search(r"\b(poopchute|filamentswatch|swatch|calibration|amsriser|spoolholder)\b", tag_text, re.IGNORECASE):
        return True
    return False


def has_multicolor_metadata(
    title: str,
    summary: str = "",
    tags: Sequence[str] = (),
    file_names: Sequence[str] = (),
    mmu: bool = False,
) -> bool:
    """Verify from model metadata that the design is genuinely multicolor (not monocolor)."""
    if is_excluded_utility(title, summary, tags):
        return False

    combined = _join_text(title, summary, tags, file_names)

    # Reject single-spool rainbow/silk/hand-painted models unless strong multi-spool proof exists
    if _SINGLE_SPOOL_TRAP_RE.search(combined) and not (mmu or _STRONG_MULTISPOOL_RE.search(combined)):
        return False

    if mmu:
        return True

    if _MULTICOLOR_PROOF_RE.search(combined):
        return True

    # Multiple distinct color-named mesh/3mf files (e.g., red.stl + white.stl + black.stl)
    found_colors = set()
    for fname in file_names:
        for match in _FILENAME_COLOR_RE.finditer(fname):
            col = match.group(1).lower()
            if col == "gray":
                col = "grey"
            found_colors.add(col)
    if len(found_colors) >= 2:
        return True

    return False


def is_popular_model(
    likes: int,
    downloads: int,
    makes: int = 0,
    *,
    min_likes: int = 50,
    min_downloads: int = 150,
    min_makes_alt: int = 3,
) -> bool:
    """Enforce popularity floor so only proven, popular multicolor models are collected."""
    safe_likes = max(0, int(likes or 0))
    safe_dl = max(0, int(downloads or 0))
    safe_makes = max(0, int(makes or 0))

    if min_likes <= 0 and min_downloads <= 0:
        return True
    if safe_likes >= min_likes and safe_dl >= min_downloads:
        return True
    # Allow moderately liked models that have verified community prints (makes)
    alt_likes = max(25, int(min_likes * 0.7))
    if safe_likes >= alt_likes and safe_makes >= min_makes_alt and safe_dl >= max(60, int(min_downloads * 0.5)):
        return True
    return False


def classify_color_mode(
    title: str,
    category: str,
    summary: str = "",
    tags: Iterable[str] = (),
) -> str:
    """Classify a true multicolor model into 'specific' (Color Matters) or 'any' (Any Colors).

    - 'specific': Specific filament hues are integral to the design (characters,
      HueForge art, logos, flags, recognizable animals/food/holiday motifs).
    - 'any': Genuinely multicolor (needs 2+ contrasting spools), but the maker can
      pick any contrasting colors they have loaded (geometric planters, chess sets,
      desk organizers, fidgets, generic flexi dragons, multi-material tools).
    """
    tag_list = list(tags)
    title_and_summary = f"{title} {summary}"
    combined = f"{title_and_summary} {' '.join(tag_list)}"

    # Strong color-specific identity signals in title/summary always win
    if _COLOR_SPECIFIC_RE.search(title_and_summary):
        return "specific"

    # HueForge & Art is almost always color-specific unless explicitly an abstract geometric container
    if category == "HueForge & Art":
        return "specific"

    # Strong color-agnostic geometric/functional/fidget/tabletop utility signals
    if _COLOR_FLEXIBLE_RE.search(title_and_summary):
        return "any"

    # Check tags for color-specific subjects (characters, logos, flags, seasonal)
    if _COLOR_SPECIFIC_RE.search(combined):
        return "specific"

    # Category defaults when neither explicit keyword matched
    if category == "Gaming & Pop Culture":
        return "specific"
    if category in ("Functional & Desk", "Home & Planters", "Tabletop & Minis", "Multi-Material"):
        return "any"

    # Flexi & Articulated / Keychains & Quick without a specific motif default to Any Colors
    return "any"
