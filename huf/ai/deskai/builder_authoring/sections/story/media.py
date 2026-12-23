"""One picture given room."""

from .._kit import Kit, S, Style, corners
from .._slots import check_section, choice, describe, image, text

KIND = "media"
ABOUT = (
	"One picture with a caption. bleed runs edge to edge; wide keeps the page margins; inset sits off centre."
)
VARIANTS = ("wide", "bleed", "inset")
RATIOS = {"panorama": "21 / 9", "wide": "16 / 9", "classic": "3 / 2", "square": "1 / 1"}
FIELDS = {"image": image(required=True), "caption": text(200), "ratio": choice(tuple(RATIOS), "crop")}
SLOTS = describe(FIELDS)


def validate(raw, ctx):
	return check_section(raw, ctx, KIND, VARIANTS, FIELDS)


def compile(sec, ctx):
	k = Kit(sec, ctx)
	variant = sec["variant"]
	ratio = RATIOS[sec.get("ratio") or ("panorama" if variant == "bleed" else "wide")]
	look = S(_mobile={"aspectRatio": "4 / 3"})
	if variant == "bleed":
		look = look | corners("0px")
	words = k.prose("caption/text", sec.get("caption"), "small")
	caption = k.box("caption", S(paddingTop="14px"), [words], element="figcaption") if words else None
	if variant == "bleed" and caption:
		# lines the caption up with the text column of the other sections
		caption["baseStyles"] |= {
			"paddingLeft": "max(48px, calc((100vw - 1240px) / 2))",
			"paddingRight": "48px",
			"paddingBottom": "14px",
		}
		caption["tabletStyles"] |= {"paddingLeft": "32px", "paddingRight": "32px"}
		caption["mobileStyles"] |= {"paddingLeft": "20px", "paddingRight": "20px"}
	inset = S(marginLeft="25%", _mobile={"marginLeft": "0px"}) if variant == "inset" else None
	figure = k.box(
		"figure",
		S(marginTop="0px", marginBottom="0px") | inset,
		[k.picture("image", sec["image"], ratio, look), caption],
		element="figure",
	)
	if variant == "bleed":
		edge = {"paddingLeft": "0px", "paddingRight": "0px", "paddingTop": "0px", "paddingBottom": "0px"}
		return k.section([figure], style=Style(edge, edge, edge), inner=S(maxWidth="none"))
	return k.section([figure])
