# Kozo

A typewriter face for prose and code. Kōzo (楮) is the Japanese paper mulberry.

```css
/* single weight (~17 KB) */
@font-face { font-family: Kozo; src: url(Kozo-Regular.woff2); font-weight: 400; }

/* all weights + slant (~66 KB) */
@font-face { font-family: Kozo; src: url(Kozo-Variable.woff2); font-weight: 100 700; font-style: oblique 0deg 10deg; }

body { font: 15px/22px Kozo, monospace; font-synthesis: none; }
```

Kozo is built in code from [Paper Mono](https://github.com/paper-design/paper-mono) and informed by [Atlas Typewriter](https://commercialtype.com/catalog/atlas/atlas_typewriter) and [Commit Mono](https://commitmono.com).

Use `line-height: 1.2` for box-drawing and block alignment, `font-variant-numeric: slashed-zero` for a slashed zero, and `font-variant-ligatures: no-contextual` to turn off contextual smart kerning. `uv run kozo` to rewrite [`fonts/`](fonts).

[OFL 1.1](OFL.txt)
