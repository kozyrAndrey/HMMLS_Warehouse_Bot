import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from modules.payroll.google_sheets import (
    PENALTY_HEADERS,
    PENALTY_TYPE_HEADERS,
    create_custom_penalty_type,
    delete_custom_penalty_type,
    delete_penalty,
    list_custom_penalty_types,
)
from modules.payroll.handlers import (
    delete_penalty_topic_messages,
    penalties_keyboard,
    penalty_confirm_received,
    penalty_employees_keyboard,
    penalty_type_group_keyboard,
    penalty_type_keyboard,
    payroll_main_keyboard,
    set_penalty_allocations,
    send_penalty_to_topic,
    split_penalty_amount,
)


class FakeWorksheet:
    def __init__(self, values):
        self.values = values
        self.deleted_rows = []

    def get_all_values(self):
        return self.values

    def delete_rows(self, row_index):
        self.deleted_rows.append(row_index)


class PenaltyDeletionTests(unittest.TestCase):
    def test_manager_menu_opens_penalties_module(self):
        callbacks = [
            button.callback_data
            for row in payroll_main_keyboard(manager=True).inline_keyboard
            for button in row
        ]
        self.assertIn("pay:penalties", callbacks)
        self.assertNotIn("pay:add_penalty", callbacks)
        self.assertNotIn("pay:delete_penalty", callbacks)
        penalty_callbacks = [
            button.callback_data
            for row in penalties_keyboard().inline_keyboard
            for button in row
        ]
        self.assertIn("pay:add_penalty", penalty_callbacks)
        self.assertIn("pay:delete_penalty", penalty_callbacks)
        self.assertIn("pay:add_penalty_type", penalty_callbacks)
        self.assertIn("pay:delete_penalty_type", penalty_callbacks)
        employee_callbacks = [
            button.callback_data
            for row in payroll_main_keyboard(manager=False).inline_keyboard
            for button in row
        ]
        self.assertNotIn("pay:penalties", employee_callbacks)


class MutableFakeWorksheet(FakeWorksheet):
    def get_all_records(self, numericise_ignore=None):
        headers = self.values[0]
        return [dict(zip(headers, row)) for row in self.values[1:]]

    def append_row(self, row):
        self.values.append(row)


class CustomPenaltyTypeTests(unittest.TestCase):
    def test_create_list_and_delete_custom_penalty_type(self):
        worksheet = MutableFakeWorksheet([PENALTY_TYPE_HEADERS])
        with (
            patch("modules.payroll.google_sheets.get_worksheet", return_value=worksheet),
            patch("modules.payroll.google_sheets.now_str", return_value="10.12.2026 12:00:00"),
        ):
            penalty_type_id = create_custom_penalty_type(
                "Упаковка", "Повреждённая упаковка", 750, "Руководитель"
            )
            items = list_custom_penalty_types()
            deleted = delete_custom_penalty_type(penalty_type_id)

        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["category"], "Упаковка")
        self.assertEqual(items[0]["amount"], 750)
        self.assertFalse(items[0]["manual_amount"])
        self.assertEqual(deleted["name"], "Повреждённая упаковка")
        self.assertEqual(worksheet.deleted_rows, [2])

    def test_custom_types_are_available_in_penalty_picker(self):
        item = {
            "penalty_type_id": "custom_123",
            "category": "Упаковка",
            "name": "Повреждённая упаковка",
            "amount": 750,
            "manual_amount": False,
        }
        with patch("modules.payroll.handlers.list_custom_penalty_types", return_value=[item]):
            group_callbacks = [
                button.callback_data
                for row in penalty_type_group_keyboard().inline_keyboard
                for button in row
            ]
            type_callbacks = [
                button.callback_data
                for row in penalty_type_keyboard("custom").inline_keyboard
                for button in row
            ]

        self.assertIn("pngrp:custom", group_callbacks)
        self.assertIn("pntype:custom_123", type_callbacks)

    def test_delete_penalty_uses_unique_id_and_returns_deleted_record(self):
        row = [
            "penalty-1", "11.11.2026", "emp-1", "Сотрудник", "Отчет позже срока",
            "Отчет склада позже срока", "Опоздание", "500", "Руководитель",
            "11.11.2026 20:00:00", "-100123", "77", "[301, 302]",
        ]
        worksheet = FakeWorksheet([PENALTY_HEADERS, row])
        with patch("modules.payroll.google_sheets.get_worksheet", return_value=worksheet):
            deleted = delete_penalty("penalty-1")

        self.assertEqual(worksheet.deleted_rows, [2])
        self.assertEqual(deleted["penalty_id"], "penalty-1")
        self.assertEqual(deleted["full_name"], "Сотрудник")
        self.assertEqual(deleted["amount"], 500)
        self.assertEqual(deleted["penalty_type"], "Отчет склада позже срока")
        self.assertEqual(deleted["telegram_message_ids"], [301, 302])

    def test_delete_penalty_does_not_remove_another_record(self):
        row = [
            "penalty-1", "11.11.2026", "emp-1", "Сотрудник", "Категория",
            "Тип", "Комментарий", "500", "Руководитель", "11.11.2026 20:00:00",
            "-100123", "77", "[301]",
        ]
        worksheet = FakeWorksheet([PENALTY_HEADERS, row])
        with patch("modules.payroll.google_sheets.get_worksheet", return_value=worksheet):
            deleted = delete_penalty("another-penalty")

        self.assertIsNone(deleted)
        self.assertEqual(worksheet.deleted_rows, [])


class PenaltyTopicMessageTests(unittest.IsolatedAsyncioTestCase):
    async def test_sent_penalty_returns_message_location(self):
        bot = SimpleNamespace(send_message=AsyncMock(return_value=SimpleNamespace(message_id=501)))
        context = SimpleNamespace(bot=bot)
        employee = {"full_name": "Сотрудник"}

        with (
            patch("modules.payroll.handlers.GROUP_CHAT_ID", "-100123"),
            patch("modules.payroll.handlers.PAYROLL_PENALTIES_TOPIC_ID", "77"),
        ):
            delivery = await send_penalty_to_topic(
                context, employee, "11.11.2026", "Категория", "Тип", "Комментарий",
                500, "Руководитель",
            )

        self.assertEqual(delivery["chat_id"], -100123)
        self.assertEqual(delivery["thread_id"], 77)
        self.assertEqual(delivery["message_ids"], [501])

    async def test_delete_penalty_removes_all_topic_messages(self):
        bot = SimpleNamespace(delete_message=AsyncMock())
        context = SimpleNamespace(bot=bot)

        status = await delete_penalty_topic_messages(context, {
            "telegram_chat_id": "-100123",
            "telegram_message_ids": [301, 302],
        })

        self.assertEqual(bot.delete_message.await_count, 2)
        bot.delete_message.assert_any_await(chat_id=-100123, message_id=301)
        bot.delete_message.assert_any_await(chat_id=-100123, message_id=302)
        self.assertIn("удалено", status)


class SharedPenaltyTests(unittest.IsolatedAsyncioTestCase):
    def test_employee_picker_marks_every_selected_employee(self):
        employees = [
            {"employee_id": "emp-1", "full_name": "Первый"},
            {"employee_id": "emp-2", "full_name": "Второй"},
        ]
        with patch("modules.payroll.handlers.get_employees", return_value=employees):
            keyboard = penalty_employees_keyboard(["emp-2"])

        self.assertEqual(keyboard.inline_keyboard[0][0].text, "▫️ Первый")
        self.assertEqual(keyboard.inline_keyboard[1][0].text, "✅ Второй")
        self.assertEqual(keyboard.inline_keyboard[2][0].callback_data, "pnemp:done")
        self.assertIn("(1)", keyboard.inline_keyboard[2][0].text)

    def test_total_is_split_in_kopecks_without_loss(self):
        self.assertEqual(split_penalty_amount(1000, 2), [500, 500])
        self.assertEqual(split_penalty_amount(1000, 3), [333.34, 333.33, 333.33])

    def test_allocations_use_each_employees_coefficient(self):
        context = SimpleNamespace(user_data={
            "employee_ids": ["emp-1", "emp-2"],
            "penalty_coefficients": {"emp-1": 1.0, "emp-2": 1.35},
        })

        allocations = set_penalty_allocations(context, 1000)

        self.assertEqual([item["base_share"] for item in allocations], [500, 500])
        self.assertEqual([item["amount"] for item in allocations], [500, 675])

    async def test_confirmation_creates_a_separate_share_for_each_employee(self):
        employees = {
            "emp-1": {"employee_id": "emp-1", "full_name": "Первый"},
            "emp-2": {"employee_id": "emp-2", "full_name": "Второй"},
        }
        callback_query = SimpleNamespace(answer=AsyncMock(), edit_message_text=AsyncMock())
        update = SimpleNamespace(
            callback_query=callback_query,
            effective_user=SimpleNamespace(id=123),
        )
        context = SimpleNamespace(user_data={
            "employee_ids": ["emp-1", "emp-2"],
            "employee_id": "emp-1",
            "penalty_date": "11.12.2026",
            "penalty_category": "Отправка",
            "penalty_type_id": "wrong_shipping",
            "penalty_type_name": "Неверная отправка",
            "penalty_comment": "Перепутали заказ",
            "penalty_base_amount": 1000,
            "penalty_coefficients": {"emp-1": 1.0, "emp-2": 1.0},
            "penalty_photo_file_ids": [],
        })
        set_penalty_allocations(context, 1000)

        with (
            patch("modules.payroll.handlers.current_employee_or_none", return_value={"full_name": "Руководитель"}),
            patch("modules.payroll.handlers.get_employee_by_id", side_effect=employees.get),
            patch("modules.payroll.handlers.append_penalty", side_effect=["penalty-1", "penalty-2"]) as append,
            patch("modules.payroll.handlers.send_penalty_to_topic", new=AsyncMock(return_value={"status": "Отправлено", "message_ids": []})),
        ):
            await penalty_confirm_received(update, context)

        self.assertEqual(append.call_count, 2)
        self.assertEqual([call.args[5] for call in append.call_args_list], [500, 500])
        result_text = callback_query.edit_message_text.await_args.args[0]
        self.assertIn("Первый: 500 ₽", result_text)
        self.assertIn("Второй: 500 ₽", result_text)


if __name__ == "__main__":
    unittest.main()
