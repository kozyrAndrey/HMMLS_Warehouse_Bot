import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock

from modules.payroll.config import PENALTY_TYPES, PENALTY_TYPE_GROUPS
from modules.payroll.handlers import PENALTY_AMOUNT, PENALTY_PHOTOS, penalty_amount_received


class SafetyPenaltyConfigTests(unittest.TestCase):
    def test_safety_group_contains_all_requested_penalties(self):
        group = PENALTY_TYPE_GROUPS["safety"]
        self.assertEqual(len(group["items"]), 12)
        self.assertTrue(all(PENALTY_TYPES[item]["category"] == "Техника безопасности" for item in group["items"]))
        self.assertEqual(PENALTY_TYPES["safety_tool_storage"]["amount"], 500)
        self.assertEqual(PENALTY_TYPES["safety_boxes_as_ladder"]["amount"], 1500)
        self.assertEqual(PENALTY_TYPES["safety_climbing_racks"]["amount"], 2000)
        self.assertTrue(PENALTY_TYPES["safety_climbing_racks"]["manual_amount"])
        self.assertEqual(PENALTY_TYPES["safety_climbing_racks"]["min_amount"], 2000)
        self.assertIn("компенсация", PENALTY_TYPES["safety_climbing_racks"]["note"])
        self.assertEqual(PENALTY_TYPES["safety_windows_left_open"]["min_amount"], 3000)
        self.assertEqual(PENALTY_TYPES["safety_severe_accident_risk"]["max_amount"], 5000)


class SafetyPenaltyAmountTests(unittest.IsolatedAsyncioTestCase):
    async def test_minimum_safety_penalty_is_enforced(self):
        message = SimpleNamespace(text="2999", reply_text=AsyncMock())
        update = SimpleNamespace(message=message)
        context = SimpleNamespace(user_data={"penalty_min_amount": 3000})

        state = await penalty_amount_received(update, context)

        self.assertEqual(state, PENALTY_AMOUNT)
        self.assertNotIn("penalty_amount", context.user_data)

    async def test_maximum_safety_penalty_is_enforced(self):
        message = SimpleNamespace(text="5001", reply_text=AsyncMock())
        update = SimpleNamespace(message=message)
        context = SimpleNamespace(user_data={"penalty_max_amount": 5000})

        state = await penalty_amount_received(update, context)

        self.assertEqual(state, PENALTY_AMOUNT)
        self.assertNotIn("penalty_amount", context.user_data)

    async def test_valid_bounded_amount_continues_to_photos(self):
        message = SimpleNamespace(text="3000", reply_text=AsyncMock())
        update = SimpleNamespace(message=message)
        context = SimpleNamespace(
            user_data={"penalty_min_amount": 3000, "penalty_coefficient": 1.0}
        )

        state = await penalty_amount_received(update, context)

        self.assertEqual(state, PENALTY_PHOTOS)
        self.assertEqual(context.user_data["penalty_amount"], 3000)


if __name__ == "__main__":
    unittest.main()
