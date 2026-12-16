# kozo

a typewriter face for prose and code. kōzo (楮) is the japanese paper mulberry

```css
/* regular, 17 KB */
@font-face { font-family: Kozo; src: url(Kozo-Regular.woff2); font-weight: 400; }

/* every weight + slant, 66 KB */
@font-face { font-family: Kozo; src: url(Kozo-Variable.woff2); font-weight: 100 700; font-style: oblique 0deg 10deg; }

body { font: 15px/22px Kozo, monospace; font-synthesis: none; }
```

- box drawing and blocks line up at `line-height: 1.2`
- slashed zero: `font-variant-numeric: slashed-zero`
- smart kerning off: `font-variant-ligatures: no-contextual`

`uv run kozo` builds [`fonts/`](fonts) from [Paper Mono](https://github.com/paper-design/paper-mono). also informed by [Atlas Typewriter](https://commercialtype.com/catalog/atlas/atlas_typewriter) and [Commit Mono](https://commitmono.com)

[OFL 1.1](OFL.txt)
