import json
import logging

from src.adapters.db.postgresql_core import init_db_session
from src.adapters.doppler import load_doppler_secrets
from src.handlers.add_barcodes import add_barcodes_handler
from src.handlers.link_shop import link_shop_handler
from src.handlers.parse_from_url import parse_from_url_handler
from src.handlers.shops import shops_handler
from src.schemas.common import TableName
from src.schemas.receipt_url import ReceiptUrl

logger = logging.getLogger("receipt_parser")


def build_db_api():
    def db_api(uri: str, method: str, payload: dict) -> dict | None:
        if method != "POST":
            logger.error("Unsupported database API method: %s", method)
            return None

        session = init_db_session(logger)
        if uri == "/receipt/get-by-url":
            session.use_table(TableName.RECEIPT_URL)
            receipt_urls = session.read_many({"url": payload["url"]}, limit=1)
            if not receipt_urls:
                return None

            session.use_table(TableName.RECEIPT)
            return session.read_one(receipt_urls[0]["receipt_id"])

        if uri == "/receipt/get-or-create":
            session.use_table(TableName.RECEIPT)
            receipt_id = session.create_one(payload)
            session.use_table(TableName.RECEIPT_URL)
            session.create_one(
                ReceiptUrl(url=payload["receipt_url"], receipt_id=receipt_id).model_dump(
                    mode="json"
                )
            )
            return payload

        logger.error("Unsupported database API route: %s", uri)
        return None

    return db_api


def json_response(body: dict, status: int):
    return (
        json.dumps(body, default=str),
        status,
        {"Content-Type": "application/json"},
    )


def main(request):
    load_doppler_secrets()

    method = request.method
    path = request.path
    if path != "/" and path.endswith("/"):
        path = path.rstrip("/")

    if method == "GET" and path in ("/", "/health"):
        return json_response({"status": "ok"}, 200)

    if method == "GET" and path == "/shops":
        status, response = shops_handler(dict(request.args), logger)
        return json_response(response, status.value)

    if method == "POST" and path in (
        "/parse",
        "/parse-from-url",
        "/link-shop",
        "/add-barcodes",
    ):
        try:
            body = json.loads(request.get_data(as_text=True))
        except (json.JSONDecodeError, AttributeError, TypeError) as error:
            logger.error("Error parsing body (%s): %s", type(error).__name__, error)
            return json_response({"msg": "Invalid JSON body"}, 400)

        if not isinstance(body, dict):
            return json_response({"msg": "Invalid JSON body"}, 400)

        if path in ("/parse", "/parse-from-url"):
            status, response = parse_from_url_handler(
                body.get("url"), body.get("user_id"), logger, build_db_api()
            )
        elif path == "/link-shop":
            status, response = link_shop_handler(
                body.get("url"),
                body.get("user_id"),
                body.get("receipt_id"),
                logger,
            )
        else:
            status, response = add_barcodes_handler(
                body.get("shop_id"), body.get("items", []), logger
            )

        return json_response(response, status.value)

    logger.warning("Route not found: %s %s", method, path)
    return json_response({"error": "Not found", "path": path, "method": method}, 404)
