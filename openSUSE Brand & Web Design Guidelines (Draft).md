# openSUSE Brand & Web Design Guidelines

AI summary of various openSUSE repos & wiki pages

## Logo

The official logo is the Geeko chameleon plus the openSUSE logotype, in openSUSE green on white only. Its rules are strict, but the round Geeko-head button is free to adapt. Source: [Artwork brand](https://en.opensuse.org/openSUSE:Artwork_brand).

**Official logo (Geeko + logotype)**

- Color: openSUSE green #73ba25 (RGB 115, 186, 37). Print: Pantone Uncoated 368.
- Use green only on white. On photos, textures or colored backgrounds, use the monochrome version. Grayscale is allowed.
- Both the logotype and the Geeko carry a ® mark; the Geeko's sits small beside its front foot.
- Leave enough whitespace around it, and keep it away from photos and running text. No numeric clear space or minimum size is defined.

**Don't**

- Set the logotype in any font other than the standard one.
- Use any color other than openSUSE green or shades of gray.
- Move the logotype relative to the chameleon.
- Combine the full logo with other emblems to make a project logo.
- Stretch, skew or change the aspect ratio.

**Geeko button (secondary identity)**

The round Geeko-head button may be recolored and combined with other graphics, for example as a spinner or a sub-project logo. It is the element meant for openSUSE-related projects.

**Distribution logos**

Tumbleweed, Leap, Leap Micro, MicroOS, Aeon, Kalpa, Slowroll and Kubic each have a logo in [distribution-logos](https://github.com/openSUSE/distribution-logos). Each comes as a light inline logo (44 px tall), a dual-branding logo (180×80 px), a 128 px square icon, a 16 px symbolic icon and a favicon. Tumbleweed got a new logo in October 2024 to match the other flavors ([news](https://news.opensuse.org/2024/10/26/leap-tw-get-makeovers/)).

The 2023–24 logo contest also picked a new project logo, but the project still uses the classic green Geeko: get.opensuse.org sets #73ba25 as its theme color. Redistribution of the marks is covered by the [Trademark guidelines](https://en.opensuse.org/openSUSE:Trademark_guidelines).

## Colors

The web palette is six brand colors on Bootstrap neutrals, with green as the identity color and dark blue as the main dark. None of the bright brand colors reach WCAG AA (4.5:1) as text on white, so use them for fills, icons and large type only. Values come from [Help:Theme](https://en.opensuse.org/Help:Theme) and [Chameleon Elements](https://static.opensuse.org/chameleon/elements.html); contrast ratios are computed for this draft.

**Brand colors (official)**

| Name | Hex | RGB | Chameleon variable | Role | Contrast on white |
| --- | --- | --- | --- | --- | --- |
| Green | #73ba25 | 115, 186, 37 | `--green` | Logo color, success | 2.39 |
| Cyan | #35b9ab | 53, 185, 171 | `--turquoise` | Primary (buttons, highlights) | 2.42 |
| Dark Blue | #173f4f | 23, 63, 79 | `--teal` | Inverse: headers, footers, dark sections | 11.29 |
| Blue | #21a4df | 33, 164, 223 | `--blue` | Info | 2.82 |
| Dark Cyan | #00a489 | 0, 164, 137 | — | Links | 3.15 |
| Dark Green | #6da741 | 109, 167, 65 | — | No role given | 2.89 |
| Orange | #fe7f2d | 254, 127, 45 | `--orange` | Chameleon only, no role given | 2.53 |

Note the naming trap: Chameleon's `--teal` is the dark blue #173f4f, and the cyan is `--turquoise`.

**UI and neutral colors**

| Name | Hex | Role |
| --- | --- | --- |
| White | #ffffff | Page background |
| Gray 100 | #f8f9fa | Light surfaces |
| Gray 200–400 | #e9ecef, #dee2e6, #ced4da | Borders, dividers |
| Gray 600 | #6c757d | Secondary text (4.69:1) |
| Gray 800 | #343a40 | Dark text and surfaces |
| Gray 900 | #212529 | Body text |
| Red | #dc3545 | Danger |
| Yellow | #ffc107 | Warning (use dark text on it) |

Help:Theme lists #868e96 as "Gray"; Chameleon's current gray-600 is #6c757d. Use #6c757d, since #868e96 fails AA for text (3.32:1).

**Proposed text variants (new in this draft)**

The official palette has no text-safe version of its brand colors. These keep each hue and darken it to about 4.6:1 on white:

| For | Text-safe hex | Contrast on white |
| --- | --- | --- |
| Green #73ba25 | #4f811a | 4.68 |
| Dark Cyan #00a489 (links) | #00836d | 4.70 |
| Cyan #35b9ab | #258178 | 4.68 |
| Blue #21a4df | #197daa | 4.61 |

On Dark Blue #173f4f, Green (4.72:1) and Cyan (4.67:1) already pass as text.

**Print**

The [branding guidelines](https://opensuse.github.io/branding-guidelines) say to use RGB/HEX on screen, Pantone for print (coated or uncoated to suit the paper), CMYK only when Pantone is impossible, and percent-of-black for grayscale. Each color comes in 4 tints. For this older palette, the only Pantone value published as text is green: Uncoated 368. The new brand-o-o palette below has Pantone and CMYK for all ten colors.

**New brand palette ([brand-o-o](https://github.com/openSUSE/brand-o-o), 2025)**

The brand.opensuse.org source defines ten colors, each with print values and four tints. They are bright fill colors: on white, only Maple Maroon passes AA as text, so use the darker tints for text.

| Name | Hex | RGB | Pantone | CMYK | Gray | Lighter (33%, 67%) | Darker (133%, 167%) |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Geeko Green | #42cd42 | 66, 205, 66 | 802 C | 68, 0, 79, 16 | 40% | #c1eec1, #80dd80 | #2c892c, #164516 |
| Yarrow Yellow | #d4cb1b | 212, 203, 27 | 611 C | 0, 7, 82, 16 | 20% | #f1eeb3, #e2dc66 | #8e8812, #464309 |
| Orange | #f68946 | 246, 137, 70 | 1575 C | 0, 50, 80, 0 | 45% | #fcd8c1, #f9b083 | #a55c2f, #522e17 |
| Radish Red | #ff5b45 | 255, 91, 69 | 171 C | 0, 64, 78, 0 | 55% | #ffc7bf, #ff9182 | #a93c2e, #531e16 |
| Plum Purple | #a498ff | 164, 152, 255 | 271 C | 29, 29, 0, 18 | 35% | #e1ddff, #c2baff | #6e66ac, #373356 |
| Butterfly Blue | #00c8ff | 0, 200, 255 | 2985 C | 61, 16, 0, 9 | 25% | #a9ecff, #54daff | #0086aa, #004355 |
| Turquoise Teal | #20caa3 | 32, 202, 163 | 3385 C | 67, 0, 20, 16 | 30% | #b5ede0, #6adcc2 | #15876d, #0b4336 |
| Bagel Beige | #fff8ee | 255, 248, 238 | 7527 C | 0, 2, 8, 16 | 10% | #fffdf9, #fffaf4 | #e7dfd7, #d0c7c2 |
| Gabbro Gray | #b8aeab | 184, 174, 171 | 407 C | 0, 6, 9, 30 | 50% | #e7dfd7, #d0c7c2 | #8b7d79, #5c4a45 |
| Maple Maroon | #301a14 | 48, 26, 20 | 4975 C | 0, 49, 48, 75 | 100% | #8b7d79, #5d4b46 | #20110d, #100907 |

Contrast on white, computed for this draft:

- Every 167% tint passes easily (8.3–13.4:1), except Bagel Beige's.
- The 133% tints of Orange (5.03), Radish Red (6.23) and Plum Purple (5.05) pass AA.
- The 133% tints of Geeko Green and Turquoise Teal (both 4.45) just miss AA, so use them for large text only. Butterfly Blue (4.21), Gabbro Gray (3.96) and Yarrow Yellow (3.70) fail.
- On Maple Maroon, every bright color passes as text (5.3–9.6:1), which makes it the natural dark background for this palette.

Data quirk worth confirming: Bagel Beige's darker tints equal Gabbro Gray's lighter ones, and Gabbro's 133% equals Maple Maroon's 33%. The three neutrals seem to form one ramp.

**Per-project colors (Adaptive Branding page only)**

brand-o-o does not assign colors to projects. The [Adaptive Branding page](https://ddemaio.github.io/branding-guidelines/) does:

| Project | Color | Hex |
| --- | --- | --- |
| openSUSE | Geeko Green | #42cd42 |
| Tumbleweed | Turquoise Teal | #20caa3 |
| Leap | Yarrow Yellow | #d4cb1b |
| Kalpa | Jade Teal | #25ac95 |
| Slowroll | Radish Red | #ff5b45 |

That page also adds web colors not in brand-o-o: Pine #173f4f (same as the old Dark Blue), Deep Geeko #1b7f36 for text and links, Jade Depth #0e7c6b, Deep Plum #5b4fc4, Deep Butterfly #0077b6, Ink #0f2a35, Slate #516f7b, Fog #c5cfd3 and Mist #eef3f4. Gradients should use neighboring hues, never opposite pairs like Geeko and Plum.

## Typography

openSUSE web pages use Source Sans Pro for text and headings and Source Code Pro for code. The print-oriented brand guide adds Open Sans and Open Sans Condensed.

| Use | Font | Weight | Source |
| --- | --- | --- | --- |
| Web body text | Source Sans Pro | Regular | [Chameleon](https://static.opensuse.org/chameleon/elements.html) |
| Web headings, strong text | Source Sans Pro | Bold | Chameleon |
| Code | Source Code Pro | Regular | Chameleon |
| Titles (print, artwork) | Source Sans Pro | Semibold | [Brand guide](https://opensuse.github.io/branding-guidelines) |
| Taglines | Open Sans Condensed | Light, Bold | Brand guide |
| Other text | Open Sans Regular; Source Sans Pro Regular or Light | — | Brand guide |
| Logotype | Fixed artwork, never retyped | — | [Artwork brand](https://en.opensuse.org/openSUSE:Artwork_brand) |

Chameleon loads no web fonts, because the fonts come preinstalled on openSUSE desktops. Visitors on other systems get a fallback. For a new site, this draft suggests self-hosting the fonts with a full stack: `"Source Sans 3", "Source Sans Pro", system-ui, sans-serif`. (Source Sans Pro is now published as Source Sans 3.)

No type scale, sizes or line heights are defined. Until one is, use Bootstrap 4's defaults, which Chameleon inherits.

**New fonts (brand-o-o, 2025)**

| Use | Font | Weights |
| --- | --- | --- |
| Titles and taglines | [Play](https://fonts.google.com/specimen/Play) | Regular, Bold |
| All other text | [Lato](https://fonts.google.com/specimen/Lato) | Regular, Bold |
| Code and preformatted text | [Victor Mono](https://fonts.google.com/specimen/Victor+Mono) | Regular, Bold |

All three are on Google Fonts. The Adaptive Branding page names a different set again, the SUSE family: SUSE Light 300 for display, SemiBold 600 for headings, Regular 400 for body and SUSE Mono for code.

## Web pages

openSUSE sites build on Chameleon, the openSUSE design system for the web: Bootstrap 4 plus openSUSE colors, Remix Icon and artwork. New pages should load it rather than restyle Bootstrap by hand. Source: [Chameleon](https://static.opensuse.org/chameleon/) and its [repo](https://github.com/openSUSE/chameleon).

**Setup**

- Recommended: load `chameleon.css`, jQuery Slim, `bootstrap.bundle.js` and `chameleon.js` from the static.opensuse.org CDN (current build: chameleon-3.0).
- Need Sass variables and mixins: install `@opensuse/chameleon` from npm.
- Bootstrap 3 sites: use `chameleon-bs3.css` and `chameleon-bs3.js`.
- Reference implementations: news.opensuse.org, en.opensuse.org, software.opensuse.org.

**Components ([documented](https://static.opensuse.org/chameleon/components.html))**

Alerts (success, danger, warning, info), breadcrumbs, buttons, cards, dropdowns, footer, inputs, list groups, modals and tables. Chameleon's own guidance:

- Buttons: prefer filled Primary, Secondary, Danger and Link, and use as few variants as possible.
- Inputs: text, search, email and password share one look; selects, checkboxes, radios and file inputs use custom controls.
- List groups: avoid contextual (colored) classes.
- Footer: a container with a two-column row of inline links.

**Icons**

Use Remix Icon with a `-fill` or `-line` suffix. Brand icons (`opensuse`, `opensuse-button`, `leap`, `tumbleweed`) come as an inline SVG sprite: `<svg class="icon"><use xlink:href="#leap"/></svg>`.

**Draft color rules for pages (proposed, not yet official)**

| Element | Background | Text / accent | Contrast |
| --- | --- | --- | --- |
| Page | White #ffffff | Gray 900 #212529 | 15.4 |
| Header, footer, hero | Dark Blue #173f4f | White, with Green #73ba25 accents | 11.29 / 4.72 |
| Links | White | #00836d (text-safe Dark Cyan) | 4.70 |
| Primary button | Cyan #35b9ab | Dark Blue #173f4f | 4.67 |
| Success state | Green #73ba25 fill or icon | Text #4f811a | 4.68 |
| Secondary text | White | Gray 600 #6c757d | 4.69 |

General rules for this draft:

- Green marks openSUSE itself. Keep it to the logo, key accents and success states rather than large fills.
- Distribution pages may take that distro's logo color as a single accent, but keep the shared header, footer and neutrals.
- Never put white text on Green, Cyan, Blue or Orange; all fall below 3:1.
- Leave generous whitespace, especially around the logo. The [artwork guidelines](https://en.opensuse.org/openSUSE:Artwork_guidelines) suggest golden-ratio proportions for layouts.
- Dark mode is not defined in Chameleon. A sensible start: Dark Blue #173f4f or Ink #0f2a35 surfaces, white text, and Green or Cyan for accents (both pass on Dark Blue).

## Graphics, imagery and tone

The brand's look is friendly and community-made, built around the chameleon. The audience is Linux developers, enthusiasts and people who want up-to-date software ([artwork guidelines](https://en.opensuse.org/openSUSE:Artwork_guidelines)).

**Graphic elements** ([brand guide](https://opensuse.github.io/branding-guidelines)):

- A cartoon chameleon in mixed colors, for the community's playful side and its diversity.
- A stylized light bulb paired with the word "connect", inviting people to join.
- Text set as the faces of a cube, showing the project's core values depend on each other.
- The motto "Get it! Discover it! Create it!"

**Wallpapers and imagery** ([2024 news](https://news.opensuse.org/2024/10/26/leap-tw-get-makeovers/)): Leap 16 wallpapers use nature scenes (desert, jungle) with stylized chameleons, in day and night versions. Night versions use a clean blue sky with purple-to-blue gradients and the Leap logo as a constellation. Work in progress lives in [openSUSE/branding](https://github.com/openSUSE/branding). The Adaptive Branding proposal adds low-poly gradients in each distro's color pair, at least 3840×2160.
