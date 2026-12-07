# DonutAtlas

An interactive Galactic-coordinate FITS atlas of Volcano v6 detection results.

## Current release

The 2026-12-07 dataset contains 1,186 accepted `result` records from 167 FITS products in eight families:

| Family | Accepted records |
| --- | ---: |
| CGPS | 22 |
| CONT | 22 |
| G_Mosaic | 413 |
| GLOSTAR | 375 |
| LMC | 233 |
| MeerKAT | 54 |
| MOS | 17 |
| SMC | 50 |

There are 15 independently selectable layers. CGPS, G_Mosaic, and MOS each combine adjacent fields from the same product batch. The three GLOSTAR products and six LMC products are separately selectable to avoid mixing overlapping products. A layer switch updates the FITS background, detection markers, source-region filter, gallery, and overview together. No cross-product deduplication is applied. `unconfirmed_result` and rejected candidates are excluded.

## Use

Visit the GitHub Pages site, or serve the repository over HTTP:

```sh
python -m http.server 8765
```

Open http://localhost:8765. Direct `file://` opening is not supported for compressed binary tiles.

- Drag to pan; scroll or use the zoom buttons to zoom.
- Longitude wraps continuously through 0/360 degrees.
- Select a product layer; use the source-region, search, and minimum-SNR filters.
- Click a detection to inspect its full Volcano result, FITS cutout, or direction diagnostic.
- Ordinary outlines are cyan, hovered outlines brighten, and selected outlines are red-orange.
- Outlines use fitted angular radii on the sphere projected into Galactic CAR coordinates; they can appear elliptical at high latitude. Small targets have a minimum click target without changing their reported radius.

## Data and visualization

Raw FITS input: `G:\FitsArchive`. Volcano result input: `F:\Volcano_v6\outputs\FitsArchive`.

Only the spatial plane selected by each manifest is read. Leading singleton axes absent from archived FITS headers are removed only when their selected index is zero. Celestial coordinates use the FITS WCS frame, including FK5 where specified. A private two-dimensional header excludes irrelevant spectral/Stokes units and canonicalizes spatial degree aliases; the original FITS headers remain unchanged. Nonzero coupling between celestial and nonspatial axes is rejected. Every accepted record is checked by transforming its Galactic coordinates back to the fitted source pixel centre.

Backgrounds and target cutouts are inverse-reprojected into Galactic CAR with bilinear interpolation. Invalid pixels remain transparent. Within a batch, valid pixels from later filename-ordered fields replace earlier coverage; intensities are never summed across fields or products.

Browsing tiles store asinh-encoded, 16-bit quantized intensities in gzip-compressed little-endian uint16 binary payloads. JavaScript decompresses these and applies ZScale plus Asinh/Linear/Log display controls. Source backgrounds use source-wide statistics; target detail cutouts use per-target statistics. Actual angular pixel resolution depends on the product extent and is reported in the viewer. Tiles are for visualization; use original FITS for quantitative measurements.

Diagnostic PNGs are converted to lossless RGB WebP without resizing. All result-image RGB pixels and catalog coordinates/radii/SNR are checked against their original files before publication.

## Repository layout

- `index.html`, `atlas.css`: interactive viewer.
- `data/v6/catalog.js`: viewer data, source and layer definitions.
- `data/v6/catalog.json`, `data/v6/sources.json`, `data/v6/layers.json`: machine-readable metadata.
- `data/v6/sky/`: compressed browsing tiles and their metadata.
- `data/v6/images/`: lossless diagnostic figures.
- `catalog.json`, `sky_manifest.json`: top-level exports.
- `数据核验.json`, `WCS位置核验.json`: release checks and per-source WCS validation.

## Rebuilding

Install `tools/requirements.txt` in a dedicated environment on a drive with sufficient space. The builder accepts explicit input and workspace paths:

```sh
python tools/build_v6.py --workspace E:/CodexWork/DonutAtlas-task --results F:/Volcano_v6/outputs/FitsArchive --fits G:/FitsArchive
```

Then verify and finalize the release:

```sh
python tools/finalize_v6.py --workspace E:/CodexWork/DonutAtlas-task --results F:/Volcano_v6/outputs/FitsArchive
```

The builder uses per-product checkpoints under the workspace `work/` directory. Use a fresh workspace or clear those checkpoints when changing inputs. The release finalizer converts transport payloads to binary, checks decoded lengths, validates catalog fields and lossless image pixels, and writes validation exports. Original inputs are never modified. The original FITS files are not uploaded to GitHub.

Viewer logic checks (Node.js 18+): `node tools/test_viewer.cjs`. These cover product isolation, record counts, detail selection, marker colors, high-latitude angular radii, and cyclic-longitude hit positions.
