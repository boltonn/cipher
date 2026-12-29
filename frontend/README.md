# Cipher Frontend

**Cipher** allows for the core exploitation and triage of data using AI/ML.

The app builds and runs with **no internet**: fonts are committed in `app/fonts`, and the pdf.js worker and
data files are copied from `node_modules` into `public/pdfjs` by `scripts/copy-pdfjs-assets.mjs` (on install,
`dev` and `build`). Only the map's background tiles come from a server, set per network below.

## Setup

- Node 26 LTS (`.nvmrc`; at least 22.13): `nvm use`.
- `pnpm install`, then `pnpm dev` (http://localhost:3000) or `pnpm build && pnpm start`. pnpm's version is pinned in
  `packageManager`; `corepack enable pnpm` picks it up.
- `pnpm lint`, `pnpm format` (Prettier, 120 columns like the Python code).

## Settings (`.env.local`, read at build time)

| Variable | Default |
|---|---|
| `NEXT_PUBLIC_API_URL` | `/api` (browser), `http://localhost:8000/api` (server) |
| `NEXT_PUBLIC_MAP_TILES_URL` | OpenStreetMap raster tiles, `https://tile.openstreetmap.org/{z}/{x}/{y}.png` |
| `NEXT_PUBLIC_MAP_LIGHT_STYLE_URL` | CARTO Positron style JSON |
| `NEXT_PUBLIC_MAP_DARK_STYLE_URL` | CARTO Dark Matter style JSON |
| `NEXT_PUBLIC_MAP_SATELLITE_TILES_URL` | Esri World Imagery raster tiles (`{z}/{y}/{x}`) |
| `NEXT_PUBLIC_MAP_FILE_URL` | unset; the API's `/api/map/world.pmtiles` (its `MAP_FILE`) replaces the maps above, without satellite |

On a network without the internet, point the map settings at that network's tile server and rebuild.
