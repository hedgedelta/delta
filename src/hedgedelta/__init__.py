"""India Market Collector: NSE + BSE research data pipeline."""
__version__ = "1.0"

import os as _os

for _k in ("CURL_CA_BUNDLE", "REQUESTS_CA_BUNDLE", "SSL_CERT_FILE"):  # left behind by another program and pointing nowhere, it stops every download
    if _os.environ.get(_k) and not _os.path.exists(_os.environ[_k]):
        del _os.environ[_k]
