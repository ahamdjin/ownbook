"""Synthetic books only. No provider calls or access to a user's Keychain."""

import tempfile
import unittest
import uuid
from datetime import date, datetime, time, timedelta
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.parse import parse_qs

import delivery as d
import operations as o


class DeliveryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        folder = Path(tmp.name)
        self.path = folder / (o.initialize(folder, "Example Studio") + ".sqlite")
        self.vault = {}

        def fake_secret(path, service, value=None):
            if value is not None:
                self.vault[service] = value
            return self.vault[service]

        self.smtp = self.enterContext(patch.object(d, "gmail"))
        self.stripe = self.enterContext(patch.object(d, "stripe"))
        self.enterContext(patch.object(d, "secret", side_effect=fake_secret))
        self.enterContext(patch.object(d, "pdf", return_value=b"%PDF-fake"))
        self.customer = self.save(
            "invoiceCustomer",
            name="Example",
            email="person@example.test",
            address="Main",
        )
        self.today = date.today()
        self.due = self.today + timedelta(days=7)
        self.at = datetime.combine(self.due, time(hour=10))
        self.accounts = {r["name"]: r["id"] for r in o.snapshot(self.path)["accounts"]}
        self.ident = self.save(
            "post",
            kind="Invoice",
            contact=self.customer,
            day=str(self.today),
            due=str(self.due),
            invoice={"number": "A-1", "email": "person@example.test", "terms": "7"},
            description="PRIVATE MEMO",
            items=[
                {
                    "qty": "2",
                    "rate": "55.15",
                    "account": self.accounts["Service revenue"],
                }
            ],
        )
        self.result = {
            "id": "plink_example",
            "active": True,
            "livemode": True,
            "url": "https://buy.stripe.com/example",
        }

    def save(self, op, **args):
        return o.mutate(
            self.path,
            dict(
                args,
                op=op,
                version=o.snapshot(self.path)["company"]["version"],
                request=uuid.uuid4().hex,
            ),
        )

    def cmd(self, op, **args):
        return d.handle(
            self.path,
            dict(
                {
                    "id": self.ident,
                    "op": op,
                    "version": o.snapshot(self.path)["company"]["version"],
                    "revision": d.state(self.path)["revision"],
                },
                **args,
            ),
            1234,
        )

    def connect(self):
        self.cmd("gmail", sender="studio@example.test", password="abcd efgh ijkl mnop")
        self.cmd("schedule", days=[0, 7], hour=10, enabled=True)
        self.smtp.reset_mock()

    def send(self, enroll=True):
        self.cmd("send", confirmed=self.cmd("preview"), enroll=enroll)

    def payment(self, amount):
        return self.save(
            "post",
            kind="Receipt",
            bank=self.accounts["Checking"],
            day=str(self.today),
            contact=self.customer,
            amount=amount,
            allocations=[{"id": self.ident, "amount": amount}],
        )

    def link(self, mode="live"):
        self.cmd("stripe", key=f"rk_{mode}_abcdefghijklmn")
        self.stripe.return_value = dict(self.result, livemode=mode == "live")
        self.cmd("createLink")

    def test_local_secrets_and_disconnect(self):
        self.connect()
        self.link()
        for raw in (d.file_for(self.path).read_bytes(), self.path.read_bytes()):
            self.assertNotIn(b"abcdefghijkl", raw)
        self.assertFalse(self.smtp.called)
        with self.assertRaises(ValueError):
            self.cmd("disconnect", provider="stripe")
        self.cmd("disconnect", provider="gmail")
        self.assertFalse(d.state(self.path)["enabled"])
        self.assertEqual(self.vault["gmail"], "")

    def test_no_normal_password_or_unrestricted_key(self):
        with self.assertRaises(ValueError):
            self.cmd("gmail", sender="studio@example.test", password="my password!")
        with self.assertRaises(ValueError):
            self.cmd("stripe", key="sk_live_abcdefghijklmn")
        self.assertFalse(self.vault or self.smtp.called or self.stripe.called)

    def test_review_required_and_stale_state(self):
        self.connect()
        with self.assertRaises(ValueError):
            self.cmd("send", confirmed=dict(self.cmd("preview"), to="bad@example.test"))
        with self.assertRaises(ValueError):
            self.cmd("preview", version=0)
        with self.assertRaises(ValueError):
            self.cmd("disconnect", provider="gmail", revision=0)
        self.assertFalse(self.smtp.called)

    def test_reminder_hour_dedup_and_current_balance(self):
        self.connect()
        self.send()
        self.payment("10.10")
        d.tick(self.path, 1234, self.at - timedelta(minutes=1))
        self.assertEqual(self.smtp.call_count, 1)
        d.tick(self.path, 1234, self.at)
        d.tick(self.path, 1234, self.at + timedelta(hours=2))
        self.assertEqual(self.smtp.call_count, 2)
        msg = self.smtp.call_args.args[-1]
        self.assertIn("Payment reminder", msg["Subject"])
        self.assertIn("USD 100.20", msg.get_body().get_content())
        self.assertNotIn("PRIVATE", msg.as_string())
        self.assertEqual(
            [p.get_content_type() for p in msg.iter_attachments()], ["application/pdf"]
        )
        self.payment("100.20")
        d.tick(self.path, 1234, self.at + timedelta(days=7))
        self.assertEqual(self.smtp.call_count, 2)
        o.check(self.path)

    def test_only_explicitly_enrolled(self):
        self.connect()
        self.send(False)
        d.tick(self.path, 1234, self.at)
        self.assertEqual(self.smtp.call_count, 1)

    def test_reenroll_and_skip_missed_day(self):
        self.connect()
        self.send(False)
        self.cmd("enroll")
        d.tick(self.path, 1234, self.at + timedelta(days=1))
        self.assertEqual(self.smtp.call_count, 1)
        d.tick(self.path, 1234, self.at + timedelta(days=7))
        self.assertEqual(self.smtp.call_count, 2)

    def test_void_and_pause(self):
        self.connect()
        self.send()
        self.cmd("pause")
        d.tick(self.path, 1234, self.at)
        self.save("correct", id=self.ident, mode="Void", reason="Duplicate")
        with self.assertRaises(ValueError):
            self.cmd("preview")
        self.assertEqual(self.smtp.call_count, 1)

    def test_ambiguous_smtp_is_not_retried(self):
        self.connect()
        self.smtp.side_effect = TimeoutError("sensitive error")
        with self.assertRaisesRegex(ValueError, "unconfirmed"):
            self.send()
        with self.assertRaisesRegex(ValueError, "Gmail Sent"):
            self.send()
        self.assertEqual(self.smtp.call_count, 1)
        self.cmd("resolve", accepted=True)
        with self.assertRaisesRegex(ValueError, "Already emailed"):
            self.send()

    def test_active_link_guards_balance_and_correction(self):
        payment = self.payment("10")
        self.link()
        fields = self.stripe.call_args.args[2]
        self.assertEqual(fields["line_items[0][price_data][unit_amount]"], "10030")
        self.assertEqual(fields["restrictions[completed_sessions][limit]"], "1")
        for p in [
            {"op": "correct", "id": payment},
            {"op": "editDocument", "id": self.ident},
            {"op": "post", "allocations": [{"id": str(self.ident)}]},
        ]:
            with self.assertRaises(ValueError):
                d.guard(self.path, p)
        self.stripe.return_value = {"active": False}
        self.cmd("deactivate")
        d.guard(self.path, p)
        self.assertNotIn("https://", self.cmd("preview")["body"])

    def test_no_test_links_in_email(self):
        self.connect()
        self.link("test")
        with self.assertRaisesRegex(ValueError, "test link"):
            self.send()
        self.assertFalse(self.smtp.called)

    def test_inactive_link_stops_reminders(self):
        self.connect()
        self.link()
        self.send()
        self.assertIn(
            self.result["url"], self.smtp.call_args.args[-1].get_body().get_content()
        )
        self.stripe.return_value = {"active": False}
        d.tick(self.path, 1234, self.at)
        self.assertEqual(self.smtp.call_count, 1)
        self.assertFalse(d.state(self.path)["records"][str(self.ident)]["enrolled"])

    def test_link_retry_reuses_request(self):
        self.cmd("stripe", key="rk_live_abcdefghijklmn")
        self.stripe.side_effect = [ValueError("Timeout"), self.result]
        with self.assertRaises(ValueError):
            self.cmd("createLink")
        self.cmd("createLink")
        self.assertEqual(
            self.stripe.call_args_list[-1].args[-1],
            self.stripe.call_args_list[-2].args[-1],
        )
        with self.assertRaises(ValueError):
            self.cmd("createLink")

    def test_gmail_grouped_code_verified_before_persisting(self):
        self.smtp.side_effect = ValueError("Declined")
        with self.assertRaises(ValueError):
            self.cmd(
                "gmail", sender="studio@example.test", password="abc1 def2 ghi3 jkl4"
            )
        self.smtp.assert_called_once_with("studio@example.test", "abc1def2ghi3jkl4")
        self.assertFalse(self.vault)
        self.assertFalse(d.state(self.path)["sender"])

    def test_background_worker_scans_persisted_books_once_per_reminder(self):
        self.connect()
        self.send()
        self.smtp.reset_mock()
        stop = Mock()
        stop.wait.side_effect = [False, False, True]
        with patch.object(d, "datetime") as clock:
            clock.now.return_value = self.at
            d.worker(self.path.parent, 1234, stop)
        self.smtp.assert_called_once()
        self.assertIn("Payment reminder", self.smtp.call_args.args[-1]["Subject"])
        self.assertEqual(
            len(d.state(self.path)["records"][str(self.ident)]["history"]), 2
        )


class ProviderTransportTests(unittest.TestCase):
    @patch("delivery.smtplib.SMTP_SSL")
    def test_gmail_verify_does_not_send(self, connect):
        d.gmail("sender@example.test", "synthetic")
        smtp = connect.return_value.__enter__.return_value
        self.assertEqual(connect.call_args.args, ("smtp.gmail.com", 465))
        self.assertTrue(connect.call_args.kwargs["context"].check_hostname)
        smtp.login.assert_called_once_with("sender@example.test", "synthetic")
        smtp.send_message.assert_not_called()

    @patch("delivery.http.client.HTTPSConnection")
    def test_stripe_wire_format_and_failure(self, connect):
        client = connect.return_value
        response = client.getresponse.return_value
        response.status = 200
        response.read.return_value = b'{"active": true}'
        self.assertTrue(
            d.stripe("synthetic", "", {"line_items[0][quantity]": "1"}, "retry-id")[
                "active"
            ]
        )
        self.assertEqual(connect.call_args.args, ("api.stripe.com",))
        method, path, body, headers = client.request.call_args.args
        self.assertEqual((method, path), ("POST", "/v1/payment_links"))
        self.assertEqual(parse_qs(body), {"line_items[0][quantity]": ["1"]})
        self.assertEqual(headers["Authorization"], "Bearer synthetic")
        self.assertEqual(headers["Idempotency-Key"], "retry-id")
        response.status = 403
        with self.assertRaises(d.Declined):
            d.stripe("synthetic", "?limit=1")
        self.assertEqual(
            client.request.call_args.args[:3],
            ("GET", "/v1/payment_links?limit=1", None),
        )
