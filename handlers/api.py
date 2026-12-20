"""Lambda: API Gateway HTTP API -> FastAPI (Mangum)."""
from mangum import Mangum

from mindmap.api.lambda_app import app

handler = Mangum(app, lifespan="off")
