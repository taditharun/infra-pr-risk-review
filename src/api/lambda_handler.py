"""API Gateway HTTP API / Lambda adapter; import does not initialize AWS clients."""

from mangum import Mangum
from .app import app

handler = Mangum(app, lifespan="off")
