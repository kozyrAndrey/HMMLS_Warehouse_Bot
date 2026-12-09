import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from telegram.ext import ConversationHandler

from modules.payroll.handlers import (
    EDIT_FIELD,
    edit_field_keyboard,
    edit_field_keyboard_for_context,
    edit_date_selected,
    edit_report_date_selected,
    edit_report_delete_confirmed,
    finish_edit_report,
)


class DailyReportManagementTests(unittest.IsolatedAsyncioTestCase):
    def test_edit_menu_contains_date_and_delete(self):
        callbacks = {
            button.callback_data
            for row in edit_field_keyboard().inline_keyboard
            for button in row
        }
        self.assertIn("editfield:date", callbacks)
        self.assertIn("editfield:delete", callbacks)

    def test_employee_edit_menu_does_not_allow_deletion(self):
        context = SimpleNamespace(
            user_data={"edit_period": {}, "edit_is_employee_self_service": True}
        )
        callbacks = {
            button.callback_data
            for row in edit_field_keyboard_for_context(context).inline_keyboard
            for button in row
        }
        self.assertNotIn("editfield:delete", callbacks)

    async def test_employee_cannot_reopen_report_after_own_edit_was_used(self):
        query = SimpleNamespace(
            data="eddate:07.09.2026",
            answer=AsyncMock(),
            edit_message_text=AsyncMock(),
        )
        employee = {"employee_id": "employee", "role": "warehouse_employee"}
        update = SimpleNamespace(callback_query=query, effective_user=SimpleNamespace())
        context = SimpleNamespace(user_data={"employee_id": "employee"})
        report = {
            "report_id": "report_1",
            "employee_id": "employee",
            "Дата": "07.09.2026",
            "Правка сотрудника использована": "TRUE",
        }
        with (
            patch("modules.payroll.handlers.find_report_row", return_value=(2, report)),
            patch("modules.payroll.handlers.current_employee_or_none", return_value=employee),
            patch("modules.payroll.handlers.report_data_to_model", return_value={"employee_edit_used": True}),
        ):
            state = await edit_date_selected(update, context)

        self.assertEqual(state, ConversationHandler.END)
        self.assertIn("единственную правку", query.edit_message_text.await_args.args[0])

    async def test_successful_employee_edit_marks_the_only_edit_as_used(self):
        query = SimpleNamespace(edit_message_text=AsyncMock())
        telegram_user = SimpleNamespace(id=123, username="employee")
        employee = {
            "employee_id": "employee",
            "full_name": "Сотрудник",
            "telegram_user_id": "123",
            "role": "warehouse_employee",
        }
        saved = {
            "report_id": "report_1",
            "employee_id": "employee",
            "Правка сотрудника использована": "FALSE",
        }
        edited = {
            "report_id": "report_1",
            "employee_id": "employee",
            "Дата": "07.09.2026",
            "ФИО": "Сотрудник",
            "KPI данные": "[]",
        }
        model = {
            "date": "07.09.2026",
            "employee": employee,
            "interval": "10:00-19:00",
            "hours": 8,
            "lunch_hours": 1,
            "tasks": "Задачи",
            "kpi_items": [],
            "kpi_sum": 0,
            "payment_mode": "hourly",
        }

        def to_model(data):
            if data is saved:
                return {"employee_edit_used": False}
            return dict(model)

        context = SimpleNamespace(
            user_data={
                "edit_row_index": 2,
                "edit_report_data": edited,
                "edit_original_date": "07.09.2026",
            },
            bot=SimpleNamespace(),
        )
        with (
            patch("modules.payroll.handlers.find_employee_for_telegram_user", return_value=employee),
            patch("modules.payroll.handlers.find_report_by_row", return_value=(2, saved)),
            patch("modules.payroll.handlers.report_data_to_model", side_effect=to_model),
            patch("modules.payroll.handlers.delete_old_report_message", new=AsyncMock()),
            patch("modules.payroll.handlers.send_daily_report_to_topic", new=AsyncMock(return_value={})),
            patch("modules.payroll.handlers.update_daily_report") as update_report,
            patch("modules.payroll.handlers.refresh_daily_summary", new=AsyncMock()),
            patch("modules.payroll.handlers.format_daily_report_text", return_value="Отчет"),
        ):
            state = await finish_edit_report(query, context, telegram_user)

        self.assertEqual(state, ConversationHandler.END)
        saved_data = update_report.call_args.args[1]
        self.assertEqual(saved_data["Правка сотрудника использована"], "TRUE")

    async def test_manager_can_change_report_date_when_target_has_no_duplicate(self):
        query = SimpleNamespace(
            data="editnewdate:08.09.2026",
            answer=AsyncMock(),
            edit_message_text=AsyncMock(),
        )
        update = SimpleNamespace(callback_query=query)
        report = {"employee_id": "employee", "Дата": "07.09.2026"}
        context = SimpleNamespace(user_data={"edit_report_data": report})
        with (
            patch("modules.payroll.handlers.find_report_row", return_value=(None, None)),
            patch("modules.payroll.handlers.get_period_for_date", return_value={"payment_mode": "hourly"}),
        ):
            state = await edit_report_date_selected(update, context)

        self.assertEqual(state, EDIT_FIELD)
        self.assertEqual(report["Дата"], "08.09.2026")

    async def test_delete_removes_saved_report_message_and_refreshes_summary(self):
        query = SimpleNamespace(
            answer=AsyncMock(),
            edit_message_text=AsyncMock(),
        )
        update = SimpleNamespace(callback_query=query)
        context = SimpleNamespace(
            user_data={
                "edit_row_index": 2,
                "edit_report_data": {"Дата": "07.09.2026", "employee_id": "employee"},
            },
            bot=SimpleNamespace(),
        )
        deleted = {"date": "07.09.2026"}
        with (
            patch("modules.payroll.handlers.report_data_to_model", return_value=deleted),
            patch("modules.payroll.handlers.delete_old_report_message", new=AsyncMock(return_value=True)) as delete_message,
            patch("modules.payroll.handlers.delete_daily_report", return_value=deleted) as delete_report,
            patch("modules.payroll.handlers.refresh_daily_summary", new=AsyncMock()) as refresh,
            patch("modules.payroll.handlers.current_employee_or_none", return_value={"role": "warehouse_manager"}),
        ):
            state = await edit_report_delete_confirmed(update, context)

        self.assertEqual(state, ConversationHandler.END)
        delete_message.assert_awaited_once()
        delete_report.assert_called_once_with(2)
        refresh.assert_awaited_once_with(context, "07.09.2026")
