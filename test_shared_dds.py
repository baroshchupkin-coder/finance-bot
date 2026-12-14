import ast
import asyncio
import logging
import unittest
from datetime import date, datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

from shared_dds import (
    SHARED_DDS_CHAT_ID,
    SHARED_DDS_OFFICE_CHAT_ID,
    build_shared_paid_invoice,
    format_shared_balance_report,
    parse_shared_office_topup,
    resolve_shared_wallet,
)


class SharedDdsWalletTests(unittest.TestCase):
    def test_author_and_currency_choose_wallet_without_guessing(self):
        for username, currency, wallet in (
            ("@n0visad", "KGS", "Александр С"),
            ("roshchupkin_egor", "USD", "Александр D"),
            ("roshchupkin_egor", "USDT", "Александр U"),
            ("ba_roshchupkin", "KGS", "Константин С"),
            ("ba_roshchupkin", "USDT", "Константин U"),
            ("@ba_roshchupkin", "RUB", "Константин Р"),
            ("ba_roshchupkin", "USD", ""),
            ("n0visad", "RUB", ""),
            ("unknown", "KGS", ""),
        ):
            with self.subTest(username=username, currency=currency):
                self.assertEqual(resolve_shared_wallet(SHARED_DDS_CHAT_ID, username, currency, "Аренда"), wallet)
        self.assertEqual(resolve_shared_wallet(SHARED_DDS_OFFICE_CHAT_ID, "unknown", "KGS", "Расход"), "Офис подотчет")
        self.assertEqual(resolve_shared_wallet(SHARED_DDS_OFFICE_CHAT_ID, "ba_roshchupkin", "RUB", "Расход"), "")
        self.assertEqual(resolve_shared_wallet(-1003806940668, "n0visad", "KGS", "Расход"), "")

    def test_explicit_accounts_take_precedence_and_ambiguous_account_stays_blank(self):
        for purpose, wallet in (
            ("Аренда с р/с ОР", "р/c ОР"),
            ("Оплата с R.S. ВЛ", "р/c ВЛ"),
            ("Оплата с RS СТ", "р/c СТ"),
            ("Оплата с расчётного счёта: СКП", "р/c СКП"),
            ("Расход с р/с", ""),
            ("Расход с р/с ОР или р/с СТ", ""),
        ):
            with self.subTest(purpose=purpose):
                self.assertEqual(resolve_shared_wallet(SHARED_DDS_CHAT_ID, "n0visad", "KGS", purpose), wallet)

    def test_paid_invoice_keeps_actual_currency_and_invoice_link(self):
        candidate = build_shared_paid_invoice(
            "951", "50 U", "Оплата тарифа №4", "За ноябрь", SHARED_DDS_CHAT_ID,
            "roshchupkin_egor", "https://t.me/c/3721730980/12",
        )
        self.assertEqual((candidate.amount, candidate.currency, candidate.wallet), (-50, "USDT", "Александр U"))
        self.assertIn("Оплата тарифа №4", candidate.description)
        self.assertTrue(candidate.description.endswith("https://t.me/c/3721730980/12"))

    def test_paid_invoice_cannot_create_income(self):
        with self.assertRaises(ValueError):
            build_shared_paid_invoice(
                "951", "+50 USDT", "Оплата тарифа", "", SHARED_DDS_CHAT_ID, "n0visad", "",
            )


class SharedDdsOfficeTopupTests(unittest.TestCase):
    def test_positive_topup_with_date_and_balance(self):
        for prefix in ("13.11 - ", "13.11.2026 — ", ""):
            with self.subTest(prefix=prefix):
                text = prefix + "+ 1.500 сом - пополнение в под отчёт\nОстаток: 2.216,74 сом"
                decision = parse_shared_office_topup(text)
                self.assertTrue(decision.accepted, decision.reason)
                expense, income = decision.candidates
                self.assertEqual((expense.amount, expense.currency, expense.wallet), (-1500, "KGS", "Александр С"))
                self.assertEqual((income.amount, income.currency, income.wallet), (1500, "KGS", "Офис подотчет"))
                self.assertEqual(expense.description, text)
                self.assertEqual(income.description, text)

    def test_only_unambiguous_reported_kgs_topups_are_accepted(self):
        for text in (
            "31.11 - + 1.500 сом - пополнение в подотчёт",
            "- 1.500 сом - пополнение в подотчёт",
            "+ 1500 USD - пополнение в подотчёт",
            "+ 1500 сом и 100 сом - пополнение в подотчёт",
            "13.11 - завтра нужно пополнение в подотчёт на 1500 сом",
            "1500 сом - оплата уборки",
        ):
            with self.subTest(text=text):
                self.assertFalse(parse_shared_office_topup(text).accepted)


class SharedDdsBalanceTests(unittest.TestCase):
    def balance_rows(self):
        return [
            ["Итого", "U0,00", "Александр", "U0,00", "Константин", "U12,50",
             "р/c ОР", "279 300,00", "р/c ВЛ", "103 800,00", "Офис подотчет", "29 971,74",
             "Материальные активы", "$100,00", "Кредитные деньги", "777,00"],
            ["$1 000,00", "5 000,00", "$1 000,00", "5 000,00", "12\u00a0345,67 ₽", "0,00",
             "р/c СТ", "70 000,00", "р/c СКП", "-1 000,00", "Зарплатный фонд", "0,00",
             "Инвестиции фонда", "0,00", "", ""],
        ]
    def test_only_eleven_wallets_and_their_four_currency_totals_are_included(self):
        text = format_shared_balance_report(self.balance_rows(), date(2026, 11, 6))
        lines = text.splitlines()
        self.assertEqual(len(lines), 19)
        self.assertEqual(lines[:2], ["Остатки на 06.11.2026", ""])
        self.assertIn("Александр U: 0,00 USDT", lines)
        self.assertIn("Александр D: 1 000,00 $", lines)
        self.assertIn("р/c СКП: -1 000,00 сом", lines)
        self.assertIn("Офис подотчет: 29 971,74 сом", lines)
        self.assertIn("Константин Р: 12\u00a0345,67 ₽", lines)
        self.assertNotIn("Кредитные деньги", text)
        self.assertEqual(lines[-6:], ["", "Итого:", "487 071,74 сом", "1 000,00 $", "12,50 USDT", "12 345,67 ₽"])

    def test_total_is_unavailable_if_a_wallet_is_missing_or_has_wrong_currency(self):
        for invalid in ("", "U279 300,00", "#REF!", "12,3,4"):
            with self.subTest(invalid=invalid):
                rows = self.balance_rows()
                rows[0][7] = invalid
                lines = format_shared_balance_report(rows, date(2026, 11, 6)).splitlines()
                self.assertEqual(lines[-4:], ["сом: нет данных", "1 000,00 $", "12,50 USDT", "12 345,67 ₽"])

    def test_totals_accept_nonbreaking_group_separators_and_keep_decimal_precision(self):
        rows = self.balance_rows()
        rows[0][3], rows[0][5] = "U1\u00a0000,10", "U2\u202f000,20"
        lines = format_shared_balance_report(rows, date(2026, 11, 6)).splitlines()
        self.assertEqual(lines[-2], "3 000,30 USDT")

    def test_ruble_total_preserves_sign_and_does_not_count_other_currencies(self):
        for value, expected in (
            ("−1\u202f500,25 ₽", "-1 500,25 ₽"),
            ("0,00 ₽", "0,00 ₽"),
            ("", "₽: нет данных"),
            ("$1 500,25 ₽", "₽: нет данных"),
            ("1 500,25", "₽: нет данных"),
        ):
            with self.subTest(value=value):
                rows = self.balance_rows()
                rows[1][4] = value
                lines = format_shared_balance_report(rows, date(2026, 11, 6)).splitlines()
                self.assertEqual(lines[-1], expected)
                self.assertEqual(lines[-4], "487 071,74 сом")


class SharedDdsReportJobTests(unittest.IsolatedAsyncioTestCase):
    def load_job(self, writer, clock):
        source = ast.parse(Path(__file__).with_name("bot.py").read_text(encoding="utf-8"))
        functions = {
            "send_scheduled_shared_dds_balances", "shared_balance_report_message_id",
            "replace_shared_dds_balance_report",
        }
        nodes = [
            node for node in source.body if (
                isinstance(node, ast.AsyncFunctionDef) and node.name in functions
            ) or (
                isinstance(node, ast.Assign) and any(
                    isinstance(t, ast.Name) and t.id == "SHARED_DDS_BALANCE_REPLACEMENT" for t in node.targets
                )
            )
        ]
        namespace = {
            "shared_dds_writer": writer, "datetime": clock, "SHARED_DDS_REPORT_TZ": timezone.utc,
            "asyncio": asyncio, "logging": logging, "SHARED_DDS_CHAT_ID": SHARED_DDS_CHAT_ID,
            "format_shared_balance_report": format_shared_balance_report,
            "ContextTypes": SimpleNamespace(DEFAULT_TYPE=object), "parse_int": int,
            "BadRequest": type("BadRequest", (Exception,), {}),
        }
        exec(compile(ast.Module(body=nodes, type_ignores=[]), "bot.py", "exec"), namespace)
        return namespace["send_scheduled_shared_dds_balances"]

    async def test_report_waits_until_evening_and_does_not_send_twice(self):
        writer = SimpleNamespace(log_entries={}, dds_sheet=SimpleNamespace(get=Mock(return_value=[])),
                                 record_diagnostic=Mock())
        clock = Mock()
        context = SimpleNamespace(application=SimpleNamespace(bot_data={}),
                                  bot=SimpleNamespace(send_message=AsyncMock(return_value=SimpleNamespace(message_id=42))))
        send = self.load_job(writer, clock)
        clock.now.return_value = datetime(2026, 11, 7, 19, 59, tzinfo=timezone.utc)
        await send(context)
        context.bot.send_message.assert_not_awaited()
        clock.now.return_value = datetime(2026, 11, 7, 20, 0, tzinfo=timezone.utc)
        await send(context)
        await send(context)
        context.bot.send_message.assert_awaited_once()
        self.assertEqual(context.bot.send_message.await_args.kwargs["chat_id"], SHARED_DDS_CHAT_ID)
        self.assertEqual(writer.record_diagnostic.call_args.args[0], "balance_report:2026-11-07")
        context.application.bot_data.clear()
        writer.log_entries["balance_report:2026-11-07"] = {"status": "sent"}
        await send(context)
        context.bot.send_message.assert_awaited_once()

    def replacement_setup(self, old_id=360):
        key = "balance_report:2026-11-20"
        log = {1: [key, "", "sent", "shared_dds_balance_report", str(SHARED_DDS_CHAT_ID), str(old_id)]}
        writer = SimpleNamespace(
            log_entries={key: {"log_row": 1, "status": "sent"}},
            log_sheet=SimpleNamespace(row_values=log.__getitem__),
            dds_sheet=SimpleNamespace(get=Mock(return_value=SharedDdsBalanceTests().balance_rows())),
        )

        def record(event, now, status, kind, chat, message, *_):
            number = len(log) + 1
            log[number] = [event, now.isoformat(), status, kind, str(chat), str(message)]
            writer.log_entries[event] = {"log_row": number, "status": status}

        writer.record_diagnostic = Mock(side_effect=record)
        bot = Mock()
        bot.send_message = AsyncMock(return_value=SimpleNamespace(chat_id=SHARED_DDS_CHAT_ID, message_id=400))
        bot.delete_message = AsyncMock(return_value=True)
        context = SimpleNamespace(application=SimpleNamespace(bot_data={}), bot=bot)
        now = datetime(2026, 11, 20, 20, 10, tzinfo=timezone.utc)
        clock = Mock()
        clock.now.return_value = now
        return self.load_job(writer, clock), writer, context, key

    async def test_replaces_only_the_verified_report_and_only_after_sending(self):
        send, writer, context, key = self.replacement_setup()
        await send(context)
        context.application.bot_data.clear()
        await send(context)
        self.assertEqual([call[0] for call in context.bot.mock_calls], ["send_message", "delete_message"])
        self.assertEqual(context.bot.delete_message.await_args.kwargs,
                         {"chat_id": SHARED_DDS_CHAT_ID, "message_id": 360})
        self.assertEqual(writer.log_entries[key + ":replace:360"]["status"], "sent")
        self.assertEqual(writer.log_entries[key + ":replace:360:deleted"]["status"], "deleted")
        self.assertIn("Остатки на 20.11.2026", context.bot.send_message.await_args.kwargs["text"])

    async def test_never_deletes_or_resends_after_an_uncertain_send(self):
        send, writer, context, key = self.replacement_setup()
        context.bot.send_message.side_effect = TimeoutError
        with self.assertLogs(level="WARNING"):
            await send(context)
        context.application.bot_data.clear()
        await send(context)
        context.bot.send_message.assert_awaited_once()
        context.bot.delete_message.assert_not_awaited()
        self.assertEqual(writer.log_entries[key + ":replace:360:claim"]["status"], "claimed")

    async def test_retries_removal_without_resending_a_verified_replacement(self):
        send, _, context, _ = self.replacement_setup()
        context.bot.delete_message.side_effect = [TimeoutError, True]
        with self.assertLogs(level="WARNING"):
            await send(context)
        await send(context)
        context.bot.send_message.assert_awaited_once()
        self.assertEqual(context.bot.delete_message.await_count, 2)

    async def test_leaves_a_different_message_alone(self):
        send, writer, context, _ = self.replacement_setup(old_id=359)
        await send(context)
        context.bot.send_message.assert_not_awaited()
        context.bot.delete_message.assert_not_awaited()
        writer.record_diagnostic.assert_not_called()
