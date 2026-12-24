"""Constants of the LedFx integration."""

import logging
from typing import Final

DOMAIN: Final = "ledfx"
LOGGER: Final = logging.getLogger(__package__)

DEFAULT_PORT: Final = 8888

# The PEM text of a certificate authority of one's own.
CONF_CA_CERTIFICATE: Final = "ca_certificate"
# The slug of the app that announced this LedFx, for one that runs as an app.
CONF_APP: Final = "app"

# The first LedFx with everything that the integration needs.
MINIMUM_LEDFX: Final = "3.0.0"
