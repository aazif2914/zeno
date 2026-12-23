# Provenance

ZENO is an original codebase written from scratch for this project.
Application source, prompts, icons and the geometric core artwork are original
to this project. No film frames, Marvel character assets, or source from earlier
reference experiments are included. Design reference sources and the visual
decisions they informed are documented in `DESIGN.md`.

The dashboard bundles DM Sans, Chakra Petch, and IBM Plex Mono from Fontsource
(Google Fonts upstream). Each font is distributed under the SIL Open Font
License; copyright and license notices are included in `assets/fonts/`.

External runtime dependencies are listed in `requirements.txt` /
`requirements-optional.txt` and keep their own licenses. ZENO talks to
OpenCode (local server and the desktop app service) and to provider APIs over
their public HTTP interfaces; it does not redistribute their code.

Trademarks: "ZENO" here refers to this project. Product names of
providers (Claude, Gemini, OpenAI, WooCommerce, YouTube, Instagram) belong to
their owners and are used only descriptively.

## Zeno Connect gateway (2026-12-22)

`zeno/connect/` is an original, clean-room implementation built to the
Connect protocol spec documented from behavioral analysis of the reference
Brahma Connect system (source-available, TiTech Prabha Solutions — no code
from that project is included, copied, or redistributed here; only its
public message shapes, command catalog, and group-chat policy concepts were
reimplemented in original code). Pairing, registry storage, capability
policy, and transport follow this project's existing `phone_companion.py`
discipline (stdlib only, digest-only tokens, single-use codes).
