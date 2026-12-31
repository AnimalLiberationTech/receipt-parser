import json
from http import HTTPStatus
from unittest import TestCase
from unittest.mock import patch

from src.adapters.google_cloud_functions import build_db_api, main


class TestGoogleCloudFunctions(TestCase):
    @patch("src.adapters.google_cloud_functions.load_doppler_secrets")
    def test_health_check(self, _load_secrets):
        response = main(_request("GET", "/health"))

        self.assertEqual(response[1], HTTPStatus.OK)
        self.assertEqual(json.loads(response[0]), {"status": "ok"})

    @patch("src.adapters.google_cloud_functions.load_doppler_secrets")
    @patch("src.adapters.google_cloud_functions.parse_from_url_handler")
    def test_parse_route_passes_request_to_shared_handler(
        self, parse_handler, _load_secrets
    ):
        parse_handler.return_value = (HTTPStatus.OK, {"data": "receipt"})

        response = main(
            _request(
                "POST",
                "/parse",
                {"url": "https://example.test", "user_id": "id"},
            )
        )

        self.assertEqual(response[1], HTTPStatus.OK)
        self.assertEqual(json.loads(response[0]), {"data": "receipt"})
        args = parse_handler.call_args.args
        self.assertEqual(args[:2], ("https://example.test", "id"))
        self.assertTrue(callable(args[3]))

    @patch("src.adapters.google_cloud_functions.load_doppler_secrets")
    def test_invalid_json_body_returns_bad_request(self, _load_secrets):
        response = main(_request("POST", "/parse", raw_body="{"))

        self.assertEqual(response[1], HTTPStatus.BAD_REQUEST)
        self.assertEqual(json.loads(response[0]), {"msg": "Invalid JSON body"})

    @patch("src.adapters.google_cloud_functions.load_doppler_secrets")
    def test_unknown_route_returns_not_found(self, _load_secrets):
        response = main(_request("GET", "/missing"))

        self.assertEqual(response[1], HTTPStatus.NOT_FOUND)
        self.assertEqual(json.loads(response[0])["path"], "/missing")

    @patch("src.adapters.google_cloud_functions.init_db_session")
    def test_db_api_reads_receipt_by_url(self, init_db_session):
        session = init_db_session.return_value
        session.read_many.return_value = [{"receipt_id": "receipt-id"}]
        session.read_one.return_value = {"id": "receipt-id"}

        result = build_db_api()(
            "/receipt/get-by-url", "POST", {"url": "https://example.test"}
        )

        self.assertEqual(result, {"id": "receipt-id"})
        session.use_table.assert_any_call("receipt_url")
        session.use_table.assert_any_call("receipt")
        session.read_many.assert_called_once_with(
            {"url": "https://example.test"}, limit=1
        )
        session.read_one.assert_called_once_with("receipt-id")

    @patch("src.adapters.google_cloud_functions.init_db_session")
    def test_db_api_persists_receipt_and_url(self, init_db_session):
        session = init_db_session.return_value
        session.create_one.return_value = "receipt-id"
        receipt = {"id": "receipt-id", "receipt_url": "https://example.test"}

        result = build_db_api()("/receipt/get-or-create", "POST", receipt)

        self.assertEqual(result, receipt)
        self.assertEqual(session.create_one.call_count, 2)
        saved_receipt_url = session.create_one.call_args.args[0]
        self.assertEqual(saved_receipt_url["url"], "https://example.test")
        self.assertEqual(saved_receipt_url["receipt_id"], "receipt-id")


def _request(method, path, body=None, raw_body=None):
    return Request(method, path, body, raw_body)


class Request:
    def __init__(self, method, path, body, raw_body):
        self.method = method
        self.path = path
        self.args = {}
        self.encoded_body = raw_body if raw_body is not None else json.dumps(body)

    def get_data(self, as_text=False):
        return self.encoded_body if as_text else self.encoded_body.encode()
