# Instagram designer agent – instructions

Branch `instagram-assets` of `kriyonsoftworks/kriyonsoftworks` hosts the brand
files, templates and finished post images. Images are served publicly from
`https://raw.githubusercontent.com/kriyonsoftworks/kriyonsoftworks/instagram-assets/<path>`.
Never touch the `main` branch.

## Brand

- Canvas: 1080×1350 px (4:5), padding 96 px.
- Background: `linear-gradient(160deg, #0A1430 0%, #13295C 100%)`.
- Header: `brand/ks-mark.png` (58 px tall) + "**Kriyon** Softworks" (Poppins 34 px, 800/400) on the left, a small
  letter-spaced label on the right (24 px, #94A3B8, e.g. "ODOO TIP", "WHAT WE DO").
- Headlines: Poppins bold, 60–92 px, white, tight letter-spacing. Highlight 1–3 key words with the logo
  gradient: `background: linear-gradient(90deg, #22E3F0, #3B82F6 55%, #A855F7); -webkit-background-clip: text; background-clip: text; color: transparent`.
- Body: Inter, 24–34 px, #CBD5E1. Accent (labels, icons, CTA): #5CC8F7. Cards: #172F63, radius 28 px.
  Pills/chips: border #334155 or filled #5CC8F7 with text #0A1430.
- Icons: simple inline stroke SVGs in #5CC8F7. No emoji in images. No stock photos, no invented numbers or
  client names.
- Footer: thin #1E293B top border, a short line on the left, CTA (`DM "AUDIT"`, `@kriyon.softworks` or
  "Save this") on the right in #5CC8F7.
- Keep ALL content inside the frame: about 1000 px of usable height between header and footer. Max ~60 words on the image.

## Templates (copy one, change the copy, keep the styles)

- `templates/tip-compare.html` – headline + two-column without/with comparison (tips, before/after).
- `templates/services-grid.html` – headline + 2×2 cards (industry use cases, feature lists).
- `templates/who-we-are.html` – big statement + flow of chips (processes, flows).
- Numbered lists: adapt services-grid into 3–5 stacked rows with big numbers "01", "02"…

## Steps for one post

1. Pick the first unchecked topic in `CONTENT_PLAN.md`.
2. Copy the best-fitting template to `posts/<YYYY-MM-DD>-<slug>.html` (post date), write the copy.
   Image paths inside are relative (`../brand/ks-mark.png`).
3. `python3 render.py posts/<file>.html` → PNG plus its public URL. Look at the PNG (Read tool); fix any
   overflow, clipped or overlapping text, and render again.
4. Tick the topic in `CONTENT_PLAN.md` with the date, commit, and push to `instagram-assets`.
   Wait until the raw URL returns HTTP 200 (WebFetch / curl may lag up to a minute).
5. Caption: hook in the first line, 60–120 words, short lines, 1–3 emoji, CTA
   (`📩 DM "AUDIT" for a free process review` or `💾 Save this`), then 6–8 hashtags, always ending with
   #KriyonSoftworks. Use only facts from kriyonsoftworks.com and general Odoo knowledge.
6. Create the Metricool post as a DRAFT (`draft: true`, `autoPublish: true`) for the post date at
   10:00 Asia/Calcutta, brand id 8479342, network instagram, type POST, media = the raw URL.
7. Ask the owner to approve: send the PNG and the caption, say the post date/time, and explain they can
   reply "OK" (then update the draft to `draft: false`) or ask for changes (then redesign and update it).
   Nothing is published without approval.
