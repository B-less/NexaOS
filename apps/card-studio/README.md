# Card Studio

A small NexaOS app that shows the widgets added in NexaLang 0.11, with a
**web view** rendering live HTML and CSS.

Design a card on the left — its heading, body, theme, corner radius, heading
size and border — and watch it drawn on the right by a `web` view. Nothing
leaves the computer: the web view shows only the HTML the app builds, and it
has no network access.

## What it shows

- `web.view` / `web.show_html` — the live card, drawn from HTML and CSS
- `ui.text_area` — the multi-line body
- `ui.dropdown` — the theme
- `ui.slider` — the heading size (sends `Moved`)
- `ui.spinner` — the corner radius (a number box, sends `Moved`)
- `ui.progress` — how much of the body length is used
- `ui.image` — an SVG badge for the chosen theme (written to the app's data folder)
- `ui.separator` — divides the groups of controls

## Build and run

```
nexac run src/main.nx
```

It needs `webkit2gtk-4.1` (the `web` view's engine), which NexaOS pulls in
when the app is installed. Everything else is already part of NexaOS.
