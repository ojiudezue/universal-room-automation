# ura-v9 image prompt kit (ChatGPT image generation)

Purpose: one consistent set of room and house images for the v9 wall dashboard. Each image is a stylised
stand-in for the real space. It is not a photograph, and it does not need to be exact.

## How to use

1. Start a new ChatGPT chat. Paste the **Style block** once, and say "use this style for every image in this chat".
2. For each room, attach your photo (or the house-model view of that room), then paste the room prompt from the list below.
3. Ask for each image three times: **Day**, **Evening (lamps on)** and **Night (one low light)**. Use the variant lines below.
4. Download the PNGs and name them `<room-slug>_<day|evening|night>.png`, e.g. `master_bedroom_evening.png`. Drop them in one folder
   and tell me where. I resize them to 960x540 (≤120 KB each) and wire them in.

Privacy: the photos you attach go to OpenAI. Leave people, screens, documents, house numbers and the street out of shot.

## Style block (paste once per chat)

> Create a photoreal 3D interior render in a consistent series. Camera: eye level, slightly elevated three-quarter
> view (about 15° down), 35 mm lens, whole room readable, nothing cut off at the edges. Landscape 16:9.
> Palette: deep charcoal walls and shadows (#1b1d1f to #2b2e31), warm off-white fabrics, natural oak, matte black
> metal, a few green plants. Lighting: ONE warm practical light source (pendant, floor lamp or window) as the focal
> point, soft falloff, the rest of the room in gentle shadow. Minimalist, uncluttered, calm, premium; no text, no
> logos, no people, no screens showing content. Keep the furniture layout and window positions from the attached
> photo, but simplify and tidy: remove clutter, cables and personal items. Leave the left 40% of the frame
> darker and quieter, because text will sit over it.

Variant lines (append to each room prompt):
- **Day:** "Daylight through the windows, soft and cool; lamps off."
- **Evening:** "Dusk outside; the main lamp is on and warm; windows deep blue."
- **Night:** "Night; only one low warm light on; windows dark; overall very dim but readable."

## Rooms, in priority order (panel rooms first)

| # | Room (slug) | Prompt (after the style block) |
|---|---|---|
| 1 | Master Bedroom (`master_bedroom`) | "Master bedroom from the attached photo: bed centred, bedside lamps, window shades." |
| 2 | Study A (`study_a`) | "Home office from the attached photo: desk, chair, shelving, the desk lamp is the light source." |
| 3 | Study B (`study_b`) | "Second study from the attached photo: desk and reading chair." |
| 4 | Kitchen (`kitchen`) | "Kitchen from the attached photo: island with pendant lights as the light source, cabinets simplified." |
| 5 | Media Room (`media_room`) | "Media room from the attached photo: sofa facing a dark screen wall, low ambient light." |
| 6 | Upstairs Hallway (`upstairs_hallway`) | "Upstairs hallway from the attached photo, a wall sconce as the light." |
| 7 | Entry / Foyer (`foyer`) | "Entry foyer from the attached photo: front door, console, pendant." |
| 8 | Living Room (`living_room`) | "Living room from the attached photo: sofa, coffee table, floor lamp." |
| 9 | Game Room (`game_room`) | "Game room from the attached photo." |
| 10 | Jaya Bedroom (`jaya_bedroom`) | "Teen bedroom from the attached photo, tidy, neutral bedding." |
| 11 | Ziri Bedroom (`ziri_bedroom`) | "Teen bedroom from the attached photo, tidy, neutral bedding." |
| 12 | Guest Bedroom 1 (`guest_bedroom_1`) | "Guest bedroom from the attached photo, hotel-like." |
| 13 | Garage A (`garage_a`) | "Garage from the attached photo: workbench, one hanging industrial light, a dark SUV parked." |
| 14 | Patio (`patio`) | "Covered patio from the attached photo, outdoor furniture, string or sconce light." |

## The house, for the Home hero

Prompt: "A stylised photoreal render of the house from the attached photo or model, three-quarter view from
the front garden, same style block, landscape 16:9. The house sits in the lower-right two-thirds; the upper-left is
sky. Simplify landscaping and remove cars, people and street numbers." Ask for: **Golden hour**, **Blue hour (windows
lit)**, **Night (stars)**, **Rain**. Optional: the same house placed into the evening river photo you like, as an
isometric miniature on the far bank.

## Optional extras
- Car renders: the BMW X5 in the same side-profile style as the CX-90 render (transparent background, 520 px wide).
- People: a square, softly lit avatar per family member (shown only on Oji's account).
