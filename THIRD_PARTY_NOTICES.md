# Third-party notices

The HedgeDelta Proprietary Licence (LICENSE) covers HedgeDelta's own work. The parts below are other
people's, keep their own licences, and are not covered by it. Nothing in LICENSE limits what their
licences allow you to do with them.

## Built into the Research page (src/hedgedelta/research/page.html)

| Part | Version | Licence |
|---|---|---|
| React, React DOM | 19.3.1 | MIT |
| sigma, @sigma/edge-curve | 3.0.3, 3.1.0 | MIT |
| graphology, graphology-communities-louvain, graphology-layout-forceatlas2 | 0.26.0, 2.0.2, 0.10.1 | MIT |
| CodeMirror 6 (codemirror, @codemirror/*, @lezer/highlight) | 6.x | MIT |
| Motion | 15.0.3 | MIT |
| Tailwind CSS | 4.3.5 | MIT |
| Lucide icons (lucide-react) | 1.95.0 | ISC |
| TradingView Lightweight Charts | 5.4.0 | Apache License 2.0; charts show the TradingView attribution its licence asks for |
| Archivo and JetBrains Mono fonts | | SIL Open Font License 1.1 (src/hedgedelta/research/ui/src/fonts/LICENSE.txt) |

The full texts of the MIT, ISC and Apache 2.0 licences are at https://opensource.org/license/mit,
https://opensource.org/license/isc-license-txt and https://www.apache.org/licenses/LICENSE-2.0, and
each package's copyright notice is in its own package on npm.

## Installed alongside (not part of this repository)

pip installs these from PyPI under their own licences: nse, bse, pandas, pyarrow, numpy, scipy,
scikit-learn, requests, feedparser, tqdm, duckdb, rich, openpyxl, yfinance, pypdf, psycopg,
prompt_toolkit, pyreadline3, and with `[all]` torch, optuna, jupyter_client, ipykernel, matplotlib.

## Data the software downloads

The data is not HedgeDelta's and is not licensed by LICENSE. Each source's own terms apply:

- NSE and BSE: personal use of their data; passing it on is not allowed.
- News publishers' RSS feeds: headlines and links only; each article belongs to its publisher.
- Open Waters AIS (ship positions): ODbL, non-commercial use only; data of AISHub contributors,
  Fintraffic/digitraffic (CC BY 4.0) and Kystverket/BarentsWatch (NLOD).
- Open-Meteo (climate models and ERA5-Land): CC BY 4.0, free API for non-commercial use.
- NASA POWER and NASA EONET: public.
- World Bank projects and contracts: CC BY 4.0.
- MoSPI (Ministry of Statistics and Programme Implementation) project reports: Government of India.
- SEBI filings: public filings.
- IMF PortWatch, National Geospatial-Intelligence Agency World Port Index, Copernicus Sentinel-2:
  their own terms, as listed in the transport program's README.
